# Hydrus Extended — WTFPL

"""The KVMeta value type system.

KVMeta keys map one file (by sha256 hash) to one typed value. Supported
types in service version 0.2.0:

    integer    signed 64-bit integer
    string     utf-8 string (byte-capped)
    float      double-precision float (IEEE 754; NaN is rejected)
    timestamp  a point in time: unix seconds (int64) plus an optional
               microsecond fraction and an optional explicitly stored
               time zone ('UTC', 'GMT+3', 'EST', ... -- display metadata,
               the instant itself is absolute; see KVTimeZones)
    uuid       RFC 4122 uuid, stored as 16 canonical bytes
    boolean    true/false, stored as 0/1

Keys are conventionally hierarchical, dotted: 'domain.sub-domain.property.specific'.
Storage is case-insensitive (keys are normalised to lowercase ascii).
"""

import datetime
import enum
import math
import re
import uuid as uuid_module

from hx import HXConstants as HXC
from hx.services.kvmeta import KVTimeZones


class KVValueTypeError( ValueError ):

    pass


class KVKeyError( ValueError ):

    pass


class KVValueType( enum.IntEnum ):

    INTEGER = 1
    STRING = 2
    FLOAT = 3
    TIMESTAMP = 4
    UUID = 5
    BOOLEAN = 6


TYPE_NAME_LOOKUP = {
    KVValueType.INTEGER : 'integer',
    KVValueType.STRING : 'string',
    KVValueType.FLOAT : 'float',
    KVValueType.TIMESTAMP : 'timestamp',
    KVValueType.UUID : 'uuid',
    KVValueType.BOOLEAN : 'boolean',
}

NAME_TYPE_LOOKUP = { name: value_type for ( value_type, name ) in TYPE_NAME_LOOKUP.items() }

# the integer enum value is what goes in the `value_type` column
INT_TO_TYPE_LOOKUP = { int( value_type ): value_type for value_type in KVValueType }


def GetTypeNames() -> list[ str ]:

    return [ TYPE_NAME_LOOKUP[ value_type ] for value_type in sorted( KVValueType, key = int ) ]


class KVValue:

    """An immutable typed value.

    Timestamps carry two optional extras (0.2.0): an explicit stored
    time zone (``timestamp_tz`` -- a canonical zone string like 'UTC',
    'GMT+3', 'EST'; presentation metadata, the instant stays absolute)
    and a microsecond fraction (``timestamp_micros``, 1..999999; a zero
    fraction is normalised away). Equality of two timestamps compares
    the instant (seconds + fraction) only -- '10:00 UTC' equals
    '13:00 GMT+3'.
    """

    __slots__ = ( 'value_type', 'value', 'timestamp_tz', 'timestamp_micros' )

    def __init__( self, value_type: KVValueType, value, timestamp_tz: str | None = None, timestamp_micros: int | None = None ):

        self.value_type = KVValueType( value_type )
        self.value = _ValidateValue( self.value_type, value )

        if self.value_type == KVValueType.TIMESTAMP:

            ( self.timestamp_tz, self.timestamp_micros ) = _ValidateTimestampExtras( timestamp_tz, timestamp_micros )

        else:

            if timestamp_tz is not None or timestamp_micros is not None:

                raise KVValueTypeError( 'Only timestamp values can carry a time zone or a fraction.' )

            self.timestamp_tz = None
            self.timestamp_micros = None

    def __eq__( self, other ):

        if not isinstance( other, KVValue ) or self.value_type != other.value_type:

            return False

        if self.value != other.value:

            return False

        if self.value_type == KVValueType.TIMESTAMP:

            return self.timestamp_micros == other.timestamp_micros

        return True

    def __hash__( self ):

        if self.value_type == KVValueType.TIMESTAMP:

            return hash( ( int( self.value_type ), self.value, self.timestamp_micros ) )

        return hash( ( int( self.value_type ), self.value ) )

    def __repr__( self ):

        if self.value_type == KVValueType.TIMESTAMP and ( self.timestamp_tz is not None or self.timestamp_micros is not None ):

            return f'KVValue(timestamp, {self.value!r}, tz={self.timestamp_tz!r}, micros={self.timestamp_micros!r})'

        return f'KVValue({TYPE_NAME_LOOKUP[ self.value_type ]}, {self.value!r})'

    def GetTypeString( self ) -> str:

        return TYPE_NAME_LOOKUP[ self.value_type ]

    def ToDisplayString( self ) -> str:

        return ValueToDisplayString( self.value_type, self.value, timestamp_tz = self.timestamp_tz, timestamp_micros = self.timestamp_micros )


# --- key handling ---

_KEY_SEGMENT_RE = re.compile( r'^[a-z0-9][a-z0-9_-]{0,127}$' )


def ValidateAndNormaliseKey( key: str ) -> str:

    """Normalise (lowercase, strip) and validate a hierarchical key.

    Raises KVKeyError on any problem.
    """

    if not isinstance( key, str ):

        raise KVKeyError( 'A key must be a string.' )

    key = key.strip().lower()

    if not key:

        raise KVKeyError( 'The key is empty.' )

    if len( key ) > HXC.KEY_TOTAL_LENGTH_LIMIT:

        raise KVKeyError( f'The key is longer than {HXC.KEY_TOTAL_LENGTH_LIMIT} characters.' )

    segments = key.split( '.' )

    if len( segments ) > HXC.KEY_SEGMENT_LIMIT:

        raise KVKeyError( f'The key has more than {HXC.KEY_SEGMENT_LIMIT} segments.' )

    for segment in segments:

        if not _KEY_SEGMENT_RE.match( segment ):

            raise KVKeyError(
                f'Key segment {segment!r} is invalid. '
                f'Segments are 1-128 characters of a-z, 0-9, "_" and "-", starting with a letter or digit.'
            )

    for reserved_prefix in HXC.RESERVED_KEY_PREFIXES:

        if key.startswith( reserved_prefix ):

            raise KVKeyError( f'Keys under {reserved_prefix!r} are reserved for the framework itself.' )

    return key


def KeyStartsWithAnyPrefix( key: str, prefixes ) -> bool:

    return any( key.startswith( prefix ) for prefix in prefixes )


def _ValidateTimestampExtras( timestamp_tz, timestamp_micros ) -> tuple:
    """Normalise + validate the optional timestamp extras.

    A bad zone raises; a fraction outside 1..999999 raises; a zero
    fraction is normalised to 'no fraction'.
    """

    if timestamp_tz is not None:

        canonical = KVTimeZones.ParseTimeZone( timestamp_tz )

        if canonical is None:

            raise KVValueTypeError(
                f'{timestamp_tz!r} is not a valid time zone. '
                f"Use 'UTC', 'GMT+n' / 'GMT-n' (-12:00..+14:00, ':30' minutes allowed) "
                f"or a known abbreviation like 'EST', 'MSK', 'JST'."
            )

        timestamp_tz = canonical

    if timestamp_micros is not None:

        if isinstance( timestamp_micros, bool ) or not isinstance( timestamp_micros, int ):

            raise KVValueTypeError( 'The timestamp fraction must be microseconds (an int).' )

        if timestamp_micros < 0 or timestamp_micros > 999999:

            raise KVValueTypeError( 'The timestamp fraction must be 0..999999 microseconds.' )

        if timestamp_micros == 0:

            timestamp_micros = None # a zero fraction is no fraction

    return ( timestamp_tz, timestamp_micros )


# --- value validation ---

def _ValidateValue( value_type: KVValueType, value ):

    if value_type == KVValueType.INTEGER:

        if isinstance( value, bool ) or not isinstance( value, int ):

            raise KVValueTypeError( 'Integer values must be Python ints.' )

        if value < HXC.INT64_MIN or value > HXC.INT64_MAX:

            raise KVValueTypeError( 'Integer value does not fit in a signed 64-bit integer.' )

        return value

    elif value_type == KVValueType.STRING:

        if not isinstance( value, str ):

            raise KVValueTypeError( 'String values must be Python strings.' )

        num_bytes = len( value.encode( 'utf-8', errors = 'strict' ) )

        if num_bytes > HXC.KV_STRING_MAX_BYTES:

            raise KVValueTypeError( f'String value is {num_bytes} bytes; the cap is {HXC.KV_STRING_MAX_BYTES}.' )

        return value

    elif value_type == KVValueType.FLOAT:

        if isinstance( value, bool ) or not isinstance( value, ( float, int ) ):

            raise KVValueTypeError( 'Float values must be Python floats/ints.' )

        value = float( value )

        if math.isnan( value ):

            raise KVValueTypeError( 'NaN floats are not supported.' )

        return value

    elif value_type == KVValueType.TIMESTAMP:

        if isinstance( value, bool ) or not isinstance( value, int ):

            raise KVValueTypeError( 'Timestamps must be whole seconds since unix epoch (ints).' )

        if value < HXC.INT64_MIN or value > HXC.INT64_MAX:

            raise KVValueTypeError( 'Timestamp does not fit in a signed 64-bit integer.' )

        return value

    elif value_type == KVValueType.UUID:

        if not isinstance( value, uuid_module.UUID ):

            raise KVValueTypeError( 'Uuid values must be uuid.UUID objects.' )

        return value

    elif value_type == KVValueType.BOOLEAN:

        if not isinstance( value, bool ):

            raise KVValueTypeError( 'Boolean values must be Python bools.' )

        return value

    raise KVValueTypeError( f'Unknown value type: {value_type!r}' )


# --- text parsing (ui / cli / json import) ---

_TRUE_STRINGS = { 'true', 'yes', 'on', '1' }
_FALSE_STRINGS = { 'false', 'no', 'off', '0' }


def ParseValueFromText( value_type: KVValueType, text: str ):

    """Parse user-entered text into a validated raw value.

    Raises KVValueTypeError with a human-readable message on failure.
    """

    if not isinstance( text, str ):

        raise KVValueTypeError( 'Please enter some text.' )

    text = text.strip()

    if value_type == KVValueType.STRING:

        return _ValidateValue( value_type, text )

    elif value_type == KVValueType.INTEGER:

        try:

            return _ValidateValue( value_type, int( text, 10 ) )

        except ValueError:

            raise KVValueTypeError( f'Could not parse {text!r} as a base-10 integer.' )

    elif value_type == KVValueType.FLOAT:

        try:

            return _ValidateValue( value_type, float( text ) )

        except ValueError:

            raise KVValueTypeError( f'Could not parse {text!r} as a float.' )

    elif value_type == KVValueType.TIMESTAMP:

        # the full parse (fraction + explicit zone) lives in
        # ParseTimestampValueFromText; this legacy entry point answers
        # whole unix seconds so every older caller keeps working

        return ParseTimestampValueFromText( text ).value

    elif value_type == KVValueType.UUID:

        try:

            return _ValidateValue( value_type, uuid_module.UUID( text ) )

        except ( ValueError, AttributeError ):

            raise KVValueTypeError( f'Could not parse {text!r} as a uuid.' )

    elif value_type == KVValueType.BOOLEAN:

        lowered = text.lower()

        if lowered in _TRUE_STRINGS:

            return True

        elif lowered in _FALSE_STRINGS:

            return False

        raise KVValueTypeError( f'Could not parse {text!r} as a boolean (true/false/yes/no/on/off/1/0).' )

    raise KVValueTypeError( f'Unknown value type: {value_type!r}' )


_UNIX_SECONDS_RE = re.compile( r'[+-]?[0-9]{1,19}' )
_UNIX_FRACTION_RE = re.compile( r'([+-]?[0-9]{1,19})\.([0-9]{1,9})' )

# ISO 8601 date, optional time (minutes or minutes+seconds), optional
# fraction ('.' or ','), optional zone ('Z', '+03:00', 'GMT+3', 'EST',
# ... after a space)

_ISO_TIMESTAMP_RE = re.compile(
    r'^(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})'
    r'(?:[ T](?P<time>[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:[.,][0-9]{1,9})?)?)?)?'
    r'(?:\s*(?P<zone>[A-Za-z][A-Za-z0-9:+\-]*|[+-][0-9]{2}:?[0-9]{2}))?$'
)


def ParseTimestampValueFromText( text: str ) -> KVValue:
    """Full timestamp parse -> KVValue (seconds + optional fraction and
    explicit zone).

    Accepted shapes:

        1796947200                     whole unix seconds (no zone)
        1796947200.5                   unix seconds with a fraction
        2026-12-11                     midnight UTC (no zone)
        2026-12-11 10:00               naive datetime, utc assumed
        2026-12-11 10:00:00.123        fraction kept
        2026-12-11T10:00:00Z           zone kept ('UTC')
        2026-12-11 10:00:00+03:00      zone kept ('GMT+3')
        2026-12-11 10:00:00 EST        named zone kept

    A zone given with an ISO datetime is *stored with the value* (the
    instant is still absolute); a naive datetime is utc and carries no
    stored zone. Raises KVValueTypeError with a helpful message
    otherwise.
    """

    if not isinstance( text, str ):

        raise KVValueTypeError( 'Please enter a timestamp.' )

    text = text.strip()

    if not text:

        raise KVValueTypeError( 'Please enter a timestamp (unix seconds or ISO 8601).' )

    # whole unix seconds

    if _UNIX_SECONDS_RE.fullmatch( text ):

        return KVValue( KVValueType.TIMESTAMP, int( text, 10 ) )

    # unix seconds with a fraction

    fraction_match = _UNIX_FRACTION_RE.fullmatch( text )

    if fraction_match is not None:

        seconds = int( fraction_match.group( 1 ), 10 )

        digits = fraction_match.group( 2 )

        micros = int( ( digits + '000000' )[ : 6 ] )

        return KVValue( KVValueType.TIMESTAMP, seconds, timestamp_micros = micros )

    # ISO 8601

    iso_match = _ISO_TIMESTAMP_RE.match( text )

    if iso_match is not None:

        try:

            ( year, month, day ) = ( int( piece ) for piece in iso_match.group( 'date' ).split( '-' ) )

            time_text = iso_match.group( 'time' )

            hour = 0
            minute = 0
            second = 0
            fraction_text = ''

            if time_text:

                if '.' in time_text or ',' in time_text:

                    ( time_text, fraction_text ) = re.split( '[.,]', time_text, maxsplit = 1 )

                parts = time_text.split( ':' )

                hour = int( parts[ 0 ] )
                minute = int( parts[ 1 ] ) if len( parts ) > 1 else 0
                second = int( parts[ 2 ] ) if len( parts ) > 2 else 0

            micros = int( ( fraction_text + '000000' )[ : 6 ] ) if fraction_text else None

            zone_text = iso_match.group( 'zone' )

            stored_zone = None
            offset_seconds = 0

            if zone_text:

                stored_zone = KVTimeZones.ParseTimeZone( zone_text )

                if stored_zone is None:

                    raise KVValueTypeError(
                        f'{zone_text!r} is not a valid time zone. '
                        f"Use 'UTC', 'GMT+n' / 'GMT-n', an ISO offset like '+03:00', or an abbreviation like 'EST'."
                    )

                offset_seconds = KVTimeZones.GetZoneOffsetSeconds( stored_zone )

            naive = datetime.datetime( year, month, day, hour, minute, second ) # raises ValueError on a bad date

            seconds = int( naive.replace( tzinfo = datetime.timezone( datetime.timedelta( seconds = offset_seconds ) ) ).timestamp() )

            return KVValue( KVValueType.TIMESTAMP, seconds, timestamp_tz = stored_zone, timestamp_micros = micros )

        except KVValueTypeError:

            raise

        except ( ValueError, OverflowError ):

            raise KVValueTypeError(
                f'Could not parse {text!r} as a timestamp. ISO 8601 dates run 0001-01-01..9999-12-31; for anything outside use raw unix seconds.'
            )

    raise KVValueTypeError(
        f'Could not parse {text!r} as a unix timestamp (integer seconds, optional fraction) '
        f"or ISO 8601 date/datetime (UTC assumed when no offset; a zone suffix like 'Z', 'GMT+3' or 'EST' is kept with the value)."
    )

# --- display ---

def ValueToDisplayString( value_type: KVValueType, value, timestamp_tz: str | None = None, timestamp_micros: int | None = None ) -> str:

    if value_type == KVValueType.TIMESTAMP:

        # the value's own zone wins, else the global display zone (set
        # by the ui from the kvmeta options setting; 'utc' headless)

        return KVTimeZones.FormatTimestamp( value, timestamp_micros, timestamp_tz )

    elif value_type == KVValueType.BOOLEAN:

        return 'true' if value else 'false'

    elif value_type == KVValueType.UUID:

        return str( value )

    elif value_type == KVValueType.FLOAT:

        return repr( value )

    elif value_type == KVValueType.STRING:

        return value

    elif value_type == KVValueType.INTEGER:

        return str( value )

    return str( value )


# --- sqlite packing ---

class PackedValue:

    __slots__ = ( 'value_type', 'value_int', 'value_real', 'value_text', 'value_blob' )

    def __init__( self, value_type, value_int, value_real, value_text, value_blob ):

        self.value_type = value_type
        self.value_int = value_int
        self.value_real = value_real
        self.value_text = value_text
        self.value_blob = value_blob


def PackValue( kv_value: KVValue ) -> PackedValue:

    value_type = kv_value.value_type
    value = kv_value.value

    packed = PackedValue( int( value_type ), None, None, None, None )

    if value_type == KVValueType.INTEGER:

        packed.value_int = value

    elif value_type == KVValueType.STRING:

        packed.value_text = value

    elif value_type == KVValueType.FLOAT:

        packed.value_real = value

    elif value_type == KVValueType.TIMESTAMP:

        packed.value_int = value

        if kv_value.timestamp_micros is not None:

            packed.value_real = float( kv_value.timestamp_micros )

        if kv_value.timestamp_tz is not None:

            packed.value_text = kv_value.timestamp_tz

    elif value_type == KVValueType.UUID:

        packed.value_blob = value.bytes

    elif value_type == KVValueType.BOOLEAN:

        packed.value_int = 1 if value else 0

    return packed


def UnpackValue( value_type_int: int, value_int, value_real, value_text, value_blob ) -> KVValue:

    value_type = INT_TO_TYPE_LOOKUP[ int( value_type_int ) ]

    if value_type == KVValueType.INTEGER:

        value = value_int

    elif value_type == KVValueType.STRING:

        value = value_text

    elif value_type == KVValueType.FLOAT:

        value = value_real

    elif value_type == KVValueType.TIMESTAMP:

        value = value_int

        timestamp_tz = value_text if isinstance( value_text, str ) and value_text else None
        timestamp_micros = int( value_real ) if value_real is not None else None

        return KVValue( value_type, value, timestamp_tz = timestamp_tz, timestamp_micros = timestamp_micros )

    elif value_type == KVValueType.UUID:

        value = uuid_module.UUID( bytes = bytes( value_blob ) )

    elif value_type == KVValueType.BOOLEAN:

        value = bool( value_int )

    else:

        raise KVValueTypeError( f'Unknown value type int: {value_type_int}' )

    return KVValue( value_type, value )


# --- json (export/import) ---

def _TimestampToISOJSON( kv_value: KVValue ) -> str:
    """The JSON form of a timestamp that has a fraction or a zone:
    '2026-12-11T10:00:00.123000+03:00' (a plain int stays an int)."""

    offset_seconds = KVTimeZones.GetZoneOffsetSeconds( kv_value.timestamp_tz ) if kv_value.timestamp_tz is not None else 0

    dt = datetime.datetime.fromtimestamp(
        int( kv_value.value ),
        tz = datetime.timezone( datetime.timedelta( seconds = offset_seconds or 0 ) )
    )

    base = dt.strftime( '%Y-%m-%dT%H:%M:%S' )

    if kv_value.timestamp_micros is not None:

        base += f'.{kv_value.timestamp_micros:06d}'

    if kv_value.timestamp_tz == 'UTC':

        base += 'Z'

    elif kv_value.timestamp_tz is not None:

        sign = '+' if offset_seconds >= 0 else '-'

        offset = abs( offset_seconds )

        base += f'{sign}{offset // 3600:02d}:{( offset % 3600 ) // 60:02d}'

    return base


def ValueToJSONValue( kv_value: KVValue ):

    value_type = kv_value.value_type

    if value_type == KVValueType.UUID:

        return str( kv_value.value )

    elif value_type == KVValueType.TIMESTAMP:

        # a whole-second, zone-less timestamp stays a plain int (the
        # 0.1.0 json shape); anything richer travels as ISO 8601

        if kv_value.timestamp_tz is None and kv_value.timestamp_micros is None:

            return kv_value.value

        try:

            return _TimestampToISOJSON( kv_value )

        except ( OverflowError, OSError, ValueError ):

            return kv_value.value
    elif value_type == KVValueType.FLOAT:

        if math.isinf( kv_value.value ):

            return repr( kv_value.value )

        return kv_value.value

    elif value_type == KVValueType.BOOLEAN:

        return kv_value.value

    return kv_value.value


def JSONValueToValue( value_type: KVValueType, json_value ) -> KVValue:

    if value_type == KVValueType.STRING:

        return KVValue( value_type, json_value )

    elif value_type == KVValueType.TIMESTAMP:

        # int (the 0.1.0 shape), float (seconds.fraction) or a full
        # ISO 8601 string (fraction / zone kept)

        if isinstance( json_value, bool ):

            raise KVValueTypeError( 'Expected a timestamp, got a boolean.' )

        if isinstance( json_value, int ):

            return KVValue( value_type, json_value )

        if isinstance( json_value, float ):

            return ParseTimestampValueFromText( repr( json_value ) )

        if isinstance( json_value, str ):

            return ParseTimestampValueFromText( json_value )

        raise KVValueTypeError( f'Expected a timestamp (int, float or ISO 8601 string), got {json_value!r}.' )

    elif value_type == KVValueType.INTEGER:
        if isinstance( json_value, bool ):

            raise KVValueTypeError( f'Expected an integer, got a boolean.' )

        return KVValue( value_type, int( json_value ) )

    elif value_type == KVValueType.FLOAT:

        if isinstance( json_value, str ):

            if json_value in ( 'inf', '-inf' ):

                return KVValue( value_type, float( json_value ) )

            raise KVValueTypeError( f'Expected a float, got {json_value!r}.' )

        return KVValue( value_type, float( json_value ) )

    elif value_type == KVValueType.UUID:

        return KVValue( value_type, uuid_module.UUID( json_value ) )

    elif value_type == KVValueType.BOOLEAN:

        if not isinstance( json_value, bool ):

            raise KVValueTypeError( f'Expected a boolean, got {json_value!r}.' )

        return KVValue( value_type, json_value )

    raise KVValueTypeError( f'Unknown value type: {value_type!r}' )
