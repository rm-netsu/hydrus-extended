# Hydrus Extended — WTFPL

"""Time-zone handling for KVMeta timestamps (service 0.2.0).

A timestamp value is an absolute instant (unix seconds + an optional
microsecond fraction). Everything zone-shaped around it is presentation:

* a **display zone** -- one global ui setting ('utc' by default, the
  system local zone, or a fixed zone) that says how every timestamp
  without its own zone is rendered and what zone the editor picks;
* an **explicit stored zone** -- optional per-value metadata (entered
  explicitly or kept from a parsed '+03:00' / 'Z' / 'EST' suffix); it
  wins over the display zone for that value and round-trips through
  storage, JSON and the clipboard.

Zone strings come in three shapes, all case-insensitive on input:

    'UTC'                    (aliases: 'z', 'gmt', '+00:00')
    'GMT+n' / 'GMT-n'        fixed offsets, '-12:00' .. '+14:00';
                             non-zero minutes keep their colon
                             ('GMT+5:30'); aliases: '+03:00', 'gmt+3'
    a named abbreviation     'EST', 'MSK', 'JST', ... (see the table)

Named abbreviations are the fixed-offset reading of the abbreviation
(no DST rules -- 'EST' is always UTC-5, 'EDT' always UTC-4); 'CST'
follows the US Central Standard Time convention (UTC-6). For anything
else use an explicit GMT+n.

Pure stdlib, no Qt, no db: fully unit-testable headless.
"""

import datetime

# the special display-zone setting value: 'whatever this system is on
# right now' (resolved at render time, so it follows travel / DST)

SYSTEM_LOCAL_ZONE = 'system local'

# named abbreviations -> fixed utc offsets in seconds. Deliberately a
# small, unambiguous-ish set; the explicit GMT+n form always works.

NAMED_ZONE_OFFSETS = {
    'EST' : -5 * 3600,           # US Eastern Standard
    'EDT' : -4 * 3600,           # US Eastern Daylight
    'CST' : -6 * 3600,           # US Central Standard
    'CDT' : -5 * 3600,           # US Central Daylight
    'MST' : -7 * 3600,           # US Mountain Standard
    'MDT' : -6 * 3600,           # US Mountain Daylight
    'PST' : -8 * 3600,           # US Pacific Standard
    'PDT' : -7 * 3600,           # US Pacific Daylight
    'AKST' : -9 * 3600,          # Alaska Standard
    'AKDT' : -8 * 3600,          # Alaska Daylight
    'HST' : -10 * 3600,          # Hawaii Standard
    'BRT' : -3 * 3600,           # Brasilia Time
    'UTC' : 0,
    'WET' : 0,                   # Western European
    'WEST' : 1 * 3600,           # Western European Summer
    'BST' : 1 * 3600,            # British Summer
    'CET' : 1 * 3600,            # Central European
    'CEST' : 2 * 3600,           # Central European Summer
    'EET' : 2 * 3600,            # Eastern European
    'EEST' : 3 * 3600,           # Eastern European Summer
    'MSK' : 3 * 3600,            # Moscow
    'GST' : 4 * 3600,            # Gulf Standard
    'IST' : 5 * 3600 + 30 * 60,  # India Standard
    'NPT' : 5 * 3600 + 45 * 60,  # Nepal
    'JST' : 9 * 3600,            # Japan
    'KST' : 9 * 3600,            # Korea
    'ACST' : 9 * 3600 + 30 * 60, # Australian Central Standard
    'AEST' : 10 * 3600,          # Australian Eastern Standard
    'AEDT' : 11 * 3600,          # Australian Eastern Daylight
    'NZST' : 12 * 3600,          # New Zealand Standard
    'NZDT' : 13 * 3600,          # New Zealand Daylight
}

# offset bounds: everything real is inside -12:00 .. +14:00

_MIN_OFFSET_SECONDS = -12 * 3600
_MAX_OFFSET_SECONDS = 14 * 3600

# the module-level display zone (set by the ui from the setting; None
# means 'UTC' -- the headless / CLI / test default)

_display_zone: str | None = None


def SetDisplayZone( zone: str | None ) -> None:
    """The global display zone for timestamps ('utc' default).

    Only the ui sets this (options page / dialogs on open); anything
    invalid silently falls back to utc -- a display preference must
    never raise.
    """

    global _display_zone

    if zone is None:

        _display_zone = None

        return

    canonical = ParseTimeZone( zone )

    if canonical is not None or zone == SYSTEM_LOCAL_ZONE:

        _display_zone = zone


def GetDisplayZone() -> str:
    """The global display zone ('utc' when never set)."""

    return _display_zone if _display_zone else 'utc'


def ResetDisplayZoneForTests() -> None:
    """Back to the headless default (tests use this)."""

    global _display_zone

    _display_zone = None


# --- parsing / canonicalisation ---

def _OffsetToGMTString( offset_seconds: int ) -> str:
    """'GMT+3' / 'GMT+5:30' / 'GMT-8' for a fixed offset."""

    sign = '+' if offset_seconds >= 0 else '-'

    offset_seconds = abs( offset_seconds )

    hours = offset_seconds // 3600
    minutes = ( offset_seconds % 3600 ) // 60

    if minutes:

        return f'GMT{sign}{hours}:{minutes:02d}'

    return f'GMT{sign}{hours}'


def GetZoneOffsetSeconds( zone: str ):
    """The fixed utc offset of a canonical zone string, or None.

    Understands every shape ``ParseTimeZone`` produces (plus aliases);
    'system local' is NOT a fixed zone and answers None here -- use
    ``GetEffectiveZone`` / ``GetZoneOffsetSecondsAt`` for rendering.
    """

    if not isinstance( zone, str ):

        return None

    zone = zone.strip()

    if zone == SYSTEM_LOCAL_ZONE:

        return None

    upper = zone.upper()

    if upper in ( 'UTC', 'Z', 'GMT' ):

        return 0

    if upper in NAMED_ZONE_OFFSETS:

        return NAMED_ZONE_OFFSETS[ upper ]

    # GMT+n / GMT-n / +03:00 / +0300 / +03 forms

    text = upper

    if text.startswith( 'GMT' ):

        text = text[ 3 : ]

    if not text or text[ 0 ] not in '+-':

        return None

    body = text[ 1 : ].replace( ':', '' )

    if not body.isdigit():

        return None

    if len( body ) not in ( 1, 2, 3, 4 ):

        return None

    if len( body ) in ( 1, 2 ):

        hours = int( body )
        minutes = 0

    else:

        hours = int( body[ : -2 ] )
        minutes = int( body[ -2 : ] )

    if minutes > 59:

        return None

    offset = hours * 3600 + minutes * 60

    if text[ 0 ] == '-':

        offset = -offset

    if offset < _MIN_OFFSET_SECONDS or offset > _MAX_OFFSET_SECONDS:

        return None

    return offset


def ParseTimeZone( text ):
    """Any accepted zone spelling -> the canonical string, or None.

    Canonical shapes: 'UTC', 'GMT+n'[':mm'], or an uppercase named
    abbreviation ('EST', 'MSK', ...). Never raises.
    """

    if not isinstance( text, str ):

        return None

    text = text.strip()

    if not text:

        return None

    upper = text.upper()

    if upper in ( 'UTC', 'Z', 'GMT' ):

        return 'UTC'

    if upper in NAMED_ZONE_OFFSETS:

        return upper

    offset = GetZoneOffsetSeconds( text )

    if offset is None:

        return None

    if offset == 0:

        return 'UTC'

    return _OffsetToGMTString( offset )


def GetNamedZones() -> list:
    """The named abbreviations, sorted for a choice control."""

    return sorted( NAMED_ZONE_OFFSETS.keys() )


def GetGMTOffsetChoices() -> list:
    """'GMT-12' .. 'GMT+14' (whole hours), for a choice control."""

    return [ _OffsetToGMTString( h * 3600 ) for h in range( -12, 15 ) ]


# --- rendering ---

def GetSystemLocalOffsetSeconds() -> int:
    """The local system's utc offset right now (DST-aware)."""

    return int( datetime.datetime.now().astimezone().utcoffset().total_seconds() )


def GetSystemLocalGMTString() -> str:
    """'GMT+3' for the local system right now."""

    return _OffsetToGMTString( GetSystemLocalOffsetSeconds() )


def GetEffectiveZone( stored_zone, display_zone = None ) -> str:
    """Which zone a value renders in: its own stored zone, else the
    display zone (the module global when not given), else 'utc'."""

    if isinstance( stored_zone, str ) and stored_zone.strip():

        canonical = ParseTimeZone( stored_zone )

        if canonical is not None:

            return canonical

    if display_zone is None:

        display_zone = GetDisplayZone()

    if isinstance( display_zone, str ) and display_zone.strip():

        if display_zone == SYSTEM_LOCAL_ZONE:

            return SYSTEM_LOCAL_ZONE

        canonical = ParseTimeZone( display_zone )

        if canonical is not None:

            return canonical

    return 'UTC'


def _ZoneSuffix( zone: str ) -> str:
    """The suffix drawn after a rendered timestamp."""

    if zone == SYSTEM_LOCAL_ZONE:

        return GetSystemLocalGMTString()

    return zone


def FormatFraction( micros ) -> str:
    """'.123' / '.1' / '.123456' for a microsecond count (0/None -> '')."""

    if micros is None:

        return ''

    micros = int( micros )

    if micros <= 0:

        return ''

    if micros > 999999:

        micros = 999999

    return f'.{micros:06d}'.rstrip( '0' )


def FormatTimestamp( seconds: int, micros = None, stored_zone = None, display_zone = None ) -> str:
    """'2026-12-11 13:00:00.123 GMT+3' -- never raises.

    The instant is rendered in the value's stored zone when it has one,
    else the display zone (the module global when not given), else utc.
    """

    try:

        zone = GetEffectiveZone( stored_zone, display_zone )

        if zone == SYSTEM_LOCAL_ZONE:

            offset = GetSystemLocalOffsetSeconds()

        else:

            offset = GetZoneOffsetSeconds( zone )

            if offset is None:

                zone = 'UTC'
                offset = 0

        dt = datetime.datetime.fromtimestamp( int( seconds ), tz = datetime.timezone( datetime.timedelta( seconds = offset ) ) )

        return f'{dt.strftime( "%Y-%m-%d %H:%M:%S" )}{FormatFraction( micros )} {_ZoneSuffix( zone )}'

    except ( OverflowError, OSError, ValueError ):

        return str( seconds )
