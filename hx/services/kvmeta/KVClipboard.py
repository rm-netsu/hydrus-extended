# Hydrus Extended — WTFPL

"""The kvmeta clipboard codec (0.7.0): keys and values in and out.

Two formats travel over the clipboard, and both are accepted on paste:

* **the copy format** -- a JSON object, one entry per key, types exact:

      {
        "art.source": { "type": "string", "value": "xyz" },
        "art.rating": { "type": "integer", "value": 4 }
      }

  This is what every 'copy' button produces; pasting it back is a
  lossless round trip (uuid / timestamp / float included).

* **plain text lines** -- for hand-writing values in any editor:

      art.source: xyz
      art.rating = 4

  The separator is the first ':', '=' or tab of the line (keys are
  lowercase dotted [a-z0-9_-] segments and cannot contain any of
  them, so a value like 'https://...' is safe). The value's type is
  INFERRED, in this order: integer, float, boolean, timestamp (ISO
  8601), uuid, string (always works). When the exact type matters,
  use the JSON format.

Paste funnels everything through ``TextToEntries``, which never
raises: bad keys, unknown types and unparseable values come back in
the problems list instead, so the dialogs can show them and apply the
rest.

Pure stdlib (+ KVTypes): fully unit-testable without Qt or a db.
"""

import json

from hx.services.kvmeta.KVTypes import KVValue
from hx.services.kvmeta.KVTypes import KVValueType
from hx.services.kvmeta.KVTypes import JSONValueToValue
from hx.services.kvmeta.KVTypes import NAME_TYPE_LOOKUP
from hx.services.kvmeta.KVTypes import ParseTimestampValueFromText
from hx.services.kvmeta.KVTypes import ParseValueFromText
from hx.services.kvmeta.KVTypes import ValidateAndNormaliseKey
from hx.services.kvmeta.KVTypes import ValueToJSONValue

# the order text-line values are inferred in: the earlier the type, the
# stricter its parse; 'string' always succeeds, so it is last

INFERENCE_ORDER = (
    KVValueType.INTEGER,
    KVValueType.FLOAT,
    KVValueType.BOOLEAN,
    KVValueType.TIMESTAMP,
    KVValueType.UUID,
    KVValueType.STRING,
)

# the line separators of the plain-text format; a key can never contain
# any of them, so splitting at the FIRST hit is unambiguous

_LINE_SEPARATORS = ( ':', '=', '\t' )


def EntriesToText( entries ) -> str:
    """Serialise ``[( key, KVValue ), ...]`` into the JSON copy format.

    Duplicate keys: the last one wins. The output is sorted by key and
    indented, so it stays readable and diff-stable.
    """

    payload = {}

    for ( key, kv_value ) in entries:

        if kv_value is None:

            continue

        payload[ ValidateAndNormaliseKey( key ) ] = {
            'type': kv_value.GetTypeString(),
            'value': ValueToJSONValue( kv_value ),
        }

    return json.dumps( payload, ensure_ascii = False, indent = 2, sort_keys = True )


def TextToEntries( text ) -> tuple:
    """Parse clipboard text into ``[( key, KVValue ), ...]``.

    Returns ``( entries, problems )``. Never raises: every bad key /
    unknown type / unparseable value lands in ``problems`` as a short
    human-readable string, and the good entries still come back. The
    JSON copy format is tried first (the text starting with '{');
    otherwise the text is read as plain ``key: value`` lines.
    """

    entries = []
    problems = []

    if not isinstance( text, str ) or not text.strip():

        return ( entries, problems )

    stripped = text.strip()

    if stripped.startswith( '{' ):

        try:

            payload = json.loads( stripped )

        except ValueError as e:

            problems.append( f'this does not look like kvmeta json: {e}' )

            return ( entries, problems )

        if not isinstance( payload, dict ):

            problems.append( 'the kvmeta json must be an object of key -> { type, value }' )

            return ( entries, problems )

        for ( raw_key, raw_entry ) in payload.items():

            ( kv_value, problem ) = _EntryFromJSONValue( raw_entry )

            ( key, key_problem ) = _NormaliseKey( raw_key )

            if key_problem is not None:

                problems.append( key_problem )

            elif problem is not None:

                problems.append( f'{raw_key}: {problem}' )

            else:

                entries.append( ( key, kv_value ) )

    else:

        for line in text.splitlines():

            if not line.strip():

                continue

            ( key_text, value_text, split_index ) = _SplitKeyValueLine( line )

            if split_index is None or not value_text:

                problems.append( f'cannot read a "key: value" pair from: {line.strip()[:64]!r}' )

                continue

            ( key, key_problem ) = _NormaliseKey( key_text )

            if key_problem is not None:

                problems.append( key_problem )

                continue

            try:

                kv_value = InferValueFromText( value_text )

            except Exception as e:

                problems.append( f'{key}: {e}' )

                continue

            entries.append( ( key, kv_value ) )

    # last write wins, but keep the first-appearance order of the keys

    deduped = {}

    for ( key, kv_value ) in entries:

        deduped[ key ] = kv_value

    ordered = []

    seen = set()

    for ( key, kv_value ) in entries:

        if key in seen:

            continue

        seen.add( key )

        ordered.append( ( key, deduped[ key ] ) )

    return ( ordered, problems )


def InferValueFromText( text: str ) -> KVValue:
    """One text value -> the first KVValue whose type parses it.

    Raises KVTypes.KVValueTypeError only when even 'string' fails
    (which cannot happen for str input, but keeps the contract honest).
    """

    last_error = None

    for value_type in INFERENCE_ORDER:

        try:

            if value_type is KVValueType.TIMESTAMP:

                # the full parse: a fraction and/or an explicit zone
                # ('2026-12-11 10:00:00.5 EST') survives inference

                return ParseTimestampValueFromText( text )

            return KVValue( value_type, ParseValueFromText( value_type, text ) )

        except Exception as e:

            last_error = e

    raise last_error


def _EntryFromJSONValue( raw_entry ) -> tuple:
    """One JSON entry -> ( KVValue | None, problem | None ).

    Accepts the copy format (``{"type": ..., "value": ...}``) and, for
    hand-written payloads, a bare scalar (``4``, ``"xyz"``, ``true`` --
    a JSON string is inferred like a text-line value).
    """

    try:

        if isinstance( raw_entry, dict ):

            type_name = raw_entry.get( 'type' )

            if not isinstance( type_name, str ) or type_name not in NAME_TYPE_LOOKUP:

                return ( None, f'unknown value type {type_name!r}' )

            if 'value' not in raw_entry:

                return ( None, 'the entry has no "value"' )

            return ( JSONValueToValue( NAME_TYPE_LOOKUP[ type_name ], raw_entry[ 'value' ] ), None )

        if isinstance( raw_entry, bool ):

            return ( KVValue( KVValueType.BOOLEAN, raw_entry ), None )

        if isinstance( raw_entry, ( int, float ) ):

            return ( InferValueFromText( repr( raw_entry ) ), None )

        if isinstance( raw_entry, str ):

            return ( InferValueFromText( raw_entry ), None )

        return ( None, f'cannot read the value from {raw_entry!r}' )

    except Exception as e:

        return ( None, str( e ) )


def _NormaliseKey( raw_key ) -> tuple:
    """( normalised key | None, problem | None )."""

    try:

        return ( ValidateAndNormaliseKey( raw_key ), None )

    except Exception as e:

        return ( None, f'bad key {str( raw_key )[:64]!r}: {e}' )


def _SplitKeyValueLine( line: str ) -> tuple:
    """'art.source: xyz' -> ( 'art.source', 'xyz', split index ).

    The separator is the FIRST ':', '=' or tab; everything before it is
    the key, everything after (stripped) the value. No separator (or no
    value after it) -> index None.
    """

    for index, char in enumerate( line ):

        if char in _LINE_SEPARATORS:

            return ( line[ : index ].strip(), line[ index + 1 : ].strip(), index )

    return ( line.strip(), '', None )
