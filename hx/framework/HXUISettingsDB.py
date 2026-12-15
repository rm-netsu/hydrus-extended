# Hydrus Extended — WTFPL

"""Row-level storage for the ui settings (framework schema v2, 0.8.0).

The 0.7.0 layer kept every setting in one JSON blob under the
``ui_settings_v1`` global flag: every write re-read the whole blob,
merged, and rewrote it -- a read-modify-write cycle per change, all
synchronous. This module is the replacement: one row per setting in a
dedicated ``hx_ui_settings`` table, so a write touches exactly its own
keys, never blocks on a read, and frequent small writes coalesce on the
single db worker thread.

Every value is stored as its own JSON document (the same encoding the
blob used per key), so any JSON type round-trips per row.

Pure functions over a sqlite3 connection; always executed on the hx db
worker thread. No Qt, no hydrus imports.
"""

UI_SETTINGS_TABLE = 'hx_ui_settings'

_CREATE_TABLE = f'''
CREATE TABLE IF NOT EXISTS {UI_SETTINGS_TABLE} (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
'''

# the 0.7.0 blob flag this table replaces

LEGACY_BLOB_FLAG = 'ui_settings_v1'


def EnsureTable( connection ) -> None:

    connection.execute( _CREATE_TABLE )


def GetValue( connection, key: str ) -> str | None:
    """The raw JSON document of one key, or None."""

    row = connection.execute(
        f'SELECT value FROM {UI_SETTINGS_TABLE} WHERE key = ?;',
        ( key, )
    ).fetchone()

    if row is None:

        return None

    return row[ 0 ]


def GetValues( connection, keys ) -> dict:
    """Several raw JSON documents at once ({ key: json_text })."""

    keys = [ key for key in keys if isinstance( key, str ) ]

    result = {}

    for chunk_start in range( 0, len( keys ), 400 ):

        chunk = keys[ chunk_start : chunk_start + 400 ]

        placeholders = ', '.join( '?' * len( chunk ) )

        for ( key, value ) in connection.execute(
            f'SELECT key, value FROM {UI_SETTINGS_TABLE} WHERE key IN ( {placeholders} );',
            chunk
        ):

            result[ key ] = value

    return result


def SetValues( connection, key_to_json: dict ) -> int:
    """Upsert rows ({ key: json_text }); returns rows written."""

    rows = [
        ( key, json_text )
        for ( key, json_text ) in key_to_json.items()
        if isinstance( key, str ) and isinstance( json_text, str )
    ]

    if not rows:

        return 0

    connection.executemany(
        f'''
        INSERT INTO {UI_SETTINGS_TABLE} ( key, value ) VALUES ( ?, ? )
        ON CONFLICT ( key ) DO UPDATE SET value = excluded.value;
        ''',
        rows
    )

    return len( rows )


def DeleteKeys( connection, keys ) -> int:

    keys = [ key for key in keys if isinstance( key, str ) ]

    deleted = 0

    for key in keys:

        cursor = connection.execute( f'DELETE FROM {UI_SETTINGS_TABLE} WHERE key = ?;', ( key, ) )

        deleted += cursor.rowcount

    return deleted


def MigrateFromLegacyBlob( connection ) -> int:
    """Framework migration v2: split the ``ui_settings_v1`` JSON blob
    into per-key rows, then drop the flag. Returns keys migrated."""

    import json

    try:

        row = connection.execute(
            'SELECT value FROM hx_globals WHERE key = ?;',
            ( LEGACY_BLOB_FLAG, )
        ).fetchone()

    except Exception:

        return 0 # no hx_globals table yet -- nothing to migrate

    if row is None:

        return 0

    try:

        blob = json.loads( row[ 0 ] )

    except Exception:

        # an unreadable blob is dropped -- ui settings are cosmetic,
        # a broken one must never block boot

        connection.execute( 'DELETE FROM hx_globals WHERE key = ?;', ( LEGACY_BLOB_FLAG, ) )

        return 0

    connection.execute( 'DELETE FROM hx_globals WHERE key = ?;', ( LEGACY_BLOB_FLAG, ) )

    if not isinstance( blob, dict ):

        return 0

    EnsureTable( connection )

    key_to_json = {}

    for ( key, value ) in blob.items():

        if not isinstance( key, str ):

            continue

        try:

            key_to_json[ key ] = json.dumps( value )

        except Exception:

            continue

    SetValues( connection, key_to_json )

    return len( key_to_json )
