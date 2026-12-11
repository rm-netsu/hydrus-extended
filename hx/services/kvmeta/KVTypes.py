# Hydrus Extended — WTFPL

"""The KVMeta value type system.

KVMeta keys map one file (by sha256 hash) to one typed value. Supported
types in service version 0.1.0:

    integer    signed 64-bit integer
    string     utf-8 string (byte-capped)
    float      double-precision float (IEEE 754; NaN is rejected)
    timestamp  unix timestamp, whole seconds, signed 64-bit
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

    """An immutable typed value."""

    __slots__ = ( 'value_type', 'value' )

    def __init__( self, value_type: KVValueType, value ):

        self.value_type = KVValueType( value_type )
        self.value = _ValidateValue( self.value_type, value )

    def __eq__( self, other ):

        return isinstance( other, KVValue ) and self.value_type == other.value_type and self.value == other.value

    def __hash__( self ):

        return hash( ( int( self.value_type ), self.value ) )

    def __repr__( self ):

        return f'KVValue({TYPE_NAME_LOOKUP[ self.value_type ]}, {self.value!r})'

    def GetTypeString( self ) -> str:

        return TYPE_NAME_LOOKUP[ self.value_type ]

    def ToDisplayString( self ) -> str:

        return ValueToDisplayString( self.value_type, self.value )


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

        if re.fullmatch( r'[+-]?[0-9]{1,19}', text ):

            return _ValidateValue( value_type, int( text, 10 ) )

        parsed = _ParseISO8601( text )

        if parsed is None:

            raise KVValueTypeError(
                f'Could not parse {text!r} as a unix timestamp (integer seconds) or ISO 8601 date/datetime (UTC assumed when no offset).'
            )

        return _ValidateValue( value_type, int( parsed ) )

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


def _ParseISO8601( text: str ):

    candidates = [
        text,
        text.replace( ' ', 'T', 1 ),
    ]

    for candidate in candidates:

        try:

            return datetime.datetime.fromisoformat( candidate ).timestamp()

        except ValueError:

            continue

    # date-only

    try:

        return datetime.datetime.strptime( text, '%Y-%m-%d' ).replace( tzinfo = datetime.timezone.utc ).timestamp()

    except ValueError:

        pass

    return None


# --- display ---

def ValueToDisplayString( value_type: KVValueType, value ) -> str:

    if value_type == KVValueType.TIMESTAMP:

        try:

            return datetime.datetime.fromtimestamp( value, tz = datetime.timezone.utc ).strftime( '%Y-%m-%d %H:%M:%S UTC' )

        except ( OverflowError, OSError, ValueError ):

            return str( value )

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

    elif value_type == KVValueType.UUID:

        value = uuid_module.UUID( bytes = bytes( value_blob ) )

    elif value_type == KVValueType.BOOLEAN:

        value = bool( value_int )

    else:

        raise KVValueTypeError( f'Unknown value type int: {value_type_int}' )

    return KVValue( value_type, value )


# --- json (export/import) ---

def ValueToJSONValue( kv_value: KVValue ):

    value_type = kv_value.value_type

    if value_type == KVValueType.UUID:

        return str( kv_value.value )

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

    elif value_type == KVValueType.INTEGER or value_type == KVValueType.TIMESTAMP:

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
