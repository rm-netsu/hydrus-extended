# Hydrus Extended — WTFPL

"""The KVMeta sqlite storage layer.

Pure functions over a sqlite3 connection; they are always executed on the
hx db worker thread. Schema v2 (service 0.2.0):

    kvmeta_keys ( key_id, key )          key text is unique, lowercase
    kvmeta_entries ( hash, key_id, value_type, value_* )
        WITHOUT ROWID, PRIMARY KEY ( hash, key_id ) -- the rows live in
        the primary-key btree itself: one btree less than a rowid
        table, and hash-first lookups (the manage dialog, the icon
        rules, the per-file reads) need one seek instead of seek +
        rowid hop
        kvmeta_entries_key_id_hash ( key_id, hash ) -- a covering index
        for key-first lookups: 'which files have this key' and the
        ordering scans answer straight out of the index, ordered by
        hash, no sort step
    timestamps pack their optional extras into the spare columns:
    value_int holds whole seconds (unchanged since 0.1.0, so ordering
    scans keep working), value_real the microsecond fraction, value_text
    the explicit stored zone

Migration v2 rebuilds the table from the v1 shape and runs ANALYZE so
the query planner sees the new indexes.

Files are identified by their raw 32-byte sha256 hash, which keeps this
database fully decoupled from the main hydrus db internals.
"""

import sqlite3

from hx import HXConstants as HXC
from hx.framework import HXVersions
from hx.services.kvmeta import KVTypes

SCHEMA_VERSION = 2

SERVICE_NAME = 'kvmeta'
SERVICE_VERSION = '0.2.0'


class KeyStats:

    __slots__ = ( 'key', 'file_count', 'entry_count', 'types', 'distinct_values' )

    def __init__( self, key, file_count, entry_count, types, distinct_values ):

        self.key = key
        self.file_count = file_count
        self.entry_count = entry_count
        self.types = types
        self.distinct_values = distinct_values


class DistinctValueRow:

    __slots__ = ( 'kv_value', 'count' )

    def __init__( self, kv_value, count ):

        self.kv_value = kv_value
        self.count = count


# --- schema / migrations ---

def _CreateSchemaV1( connection ) -> None:

    connection.execute( 'CREATE TABLE IF NOT EXISTS kvmeta_keys ( key_id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE );' )

    connection.execute( '''
        CREATE TABLE IF NOT EXISTS kvmeta_entries (
            hash BLOB NOT NULL,
            key_id INTEGER NOT NULL,
            value_type INTEGER NOT NULL,
            value_int INTEGER,
            value_real REAL,
            value_text TEXT,
            value_blob BLOB,
            PRIMARY KEY ( hash, key_id )
        );
    ''' )

    connection.execute( 'CREATE INDEX IF NOT EXISTS kvmeta_entries_key_id ON kvmeta_entries ( key_id );' )


def _MigrateToV2( connection ) -> None:
    """0.2.0: the storage / indexing optimisation.

    * ``kvmeta_entries`` is rebuilt WITHOUT ROWID: the data lives in
      the ( hash, key_id ) primary-key btree, so the rowid indirection
      (and the separate implicit UNIQUE index of a rowid table) is gone
      -- smaller files, faster hash-first reads, faster writes;
    * the plain ``( key_id )`` index becomes the covering
      ``( key_id, hash )``: key-first lookups ('files with this key',
      ordering scans) answer straight out of the index, ordered by
      hash, with no sort step and no row fetches;
    * ANALYZE runs once so the planner knows the new shapes.
    """

    connection.execute( '''
        CREATE TABLE IF NOT EXISTS kvmeta_entries_v2 (
            hash BLOB NOT NULL,
            key_id INTEGER NOT NULL,
            value_type INTEGER NOT NULL,
            value_int INTEGER,
            value_real REAL,
            value_text TEXT,
            value_blob BLOB,
            PRIMARY KEY ( hash, key_id )
        ) WITHOUT ROWID;
    ''' )

    connection.execute( '''
        INSERT INTO kvmeta_entries_v2 ( hash, key_id, value_type, value_int, value_real, value_text, value_blob )
        SELECT hash, key_id, value_type, value_int, value_real, value_text, value_blob FROM kvmeta_entries;
    ''' )

    connection.execute( 'DROP TABLE kvmeta_entries;' )

    connection.execute( 'ALTER TABLE kvmeta_entries_v2 RENAME TO kvmeta_entries;' )

    connection.execute( 'DROP INDEX IF EXISTS kvmeta_entries_key_id;' )

    connection.execute( 'CREATE INDEX IF NOT EXISTS kvmeta_entries_key_id_hash ON kvmeta_entries ( key_id, hash );' )

    connection.execute( 'ANALYZE;' )


def GetMigrations() -> tuple:

    return (
        ( 1, _CreateSchemaV1 ),
        ( 2, _MigrateToV2 ),
    )


def InitAndMigrate( connection ) -> dict:

    """Run the shared migration runner for the kvmeta service."""

    class _ServiceShim:

        SERVICE_NAME = SERVICE_NAME
        SERVICE_VERSION = SERVICE_VERSION
        SCHEMA_VERSION = SCHEMA_VERSION

        @classmethod
        def GetMigrations( cls ):

            return GetMigrations()

        @classmethod
        def GetServiceInfoExtra( cls ):

            return { 'description' : 'arbitrary key-value metadata for files' }

    return HXVersions.RunServiceMigrations( connection, _ServiceShim )


# --- internal helpers ---

def _GetOrCreateKeyIds( connection, keys ) -> dict:

    """keys: iterable of validated key strings. Returns { key: key_id }."""

    keys = sorted( set( keys ) )

    if not keys:

        return {}

    connection.executemany(
        'INSERT INTO kvmeta_keys ( key ) VALUES ( ? ) ON CONFLICT ( key ) DO NOTHING;',
        ( ( key, ) for key in keys )
    )

    result = {}

    for ( key, key_id ) in connection.execute( 'SELECT key, key_id FROM kvmeta_keys WHERE key IN ( {} );'.format( ', '.join( '?' * len( keys ) ) ), keys ):

        result[ key ] = key_id

    return result


def _GetKeyId( connection, key: str ):

    key_id = connection.execute( 'SELECT key_id FROM kvmeta_keys WHERE key = ?;', ( key, ) ).fetchone()

    if key_id is None:

        return None

    return key_id[ 0 ]


def _PurgeKeysIfUnused( connection, key_ids ) -> int:
    """Delete the keys of ``key_ids`` that no longer have any entry.

    0.2.0: the old purge was a full-table 'key_id NOT IN ( SELECT
    DISTINCT key_id FROM kvmeta_entries )' scan on *every* remove; now
    only the keys the remove actually touched are probed -- one index
    seek per key against kvmeta_entries_key_id_hash.
    """

    deleted = 0

    for key_id in set( key_ids ):

        if key_id is None:

            continue

        has_entries = connection.execute(
            'SELECT 1 FROM kvmeta_entries WHERE key_id = ? LIMIT 1;',
            ( key_id, )
        ).fetchone() is not None

        if not has_entries:

            cursor = connection.execute( 'DELETE FROM kvmeta_keys WHERE key_id = ?;', ( key_id, ) )

            deleted += cursor.rowcount

    return deleted


def _RowToKVValue( row ) -> KVTypes.KVValue:

    ( value_type, value_int, value_real, value_text, value_blob ) = row

    return KVTypes.UnpackValue( value_type, value_int, value_real, value_text, value_blob )


_VALUE_COLUMNS = 'value_type, value_int, value_real, value_text, value_blob'


def _ChunkSequence( sequence, chunk_size ):

    sequence = list( sequence )

    for i in range( 0, len( sequence ), chunk_size ):

        yield sequence[ i : i + chunk_size ]


# --- reads ---

def GetHashesWithAnyEntry( connection ) -> set:

    return { bytes( row[ 0 ] ) for row in connection.execute( 'SELECT DISTINCT hash FROM kvmeta_entries;' ) }


def GetValuesForHashes( connection, hashes ) -> dict:

    """Returns { hash(bytes): { key: KVValue } }."""

    result = {}

    for chunk in _ChunkSequence( hashes, 400 ):

        placeholders = ', '.join( '?' * len( chunk ) )

        query = f'''
            SELECT e.hash, k.key, e.{_VALUE_COLUMNS.replace( ', ', ', e.' )}
            FROM kvmeta_entries e JOIN kvmeta_keys k ON k.key_id = e.key_id
            WHERE e.hash IN ( {placeholders} );
        '''

        for row in connection.execute( query, [ bytes( h ) for h in chunk ] ):

            ( hash_bytes, key, value_type, value_int, value_real, value_text, value_blob ) = row

            result.setdefault( bytes( hash_bytes ), {} )[ key ] = _RowToKVValue( ( value_type, value_int, value_real, value_text, value_blob ) )

    return result


def GetAllForHash( connection, hash_bytes: bytes ) -> dict:

    return GetValuesForHashes( connection, ( hash_bytes, ) ).get( bytes( hash_bytes ), {} )


def ListKeyStats( connection, prefix: str | None = None ) -> list:

    """Returns a list of KeyStats, sorted by key."""

    if prefix:

        pattern = prefix.rstrip( '.' ) + '.%'

        rows = connection.execute( '''
            SELECT k.key, COUNT( e.hash ), e.value_type
            FROM kvmeta_keys k JOIN kvmeta_entries e ON e.key_id = k.key_id
            WHERE k.key LIKE ?
            GROUP BY k.key, e.value_type
            ORDER BY k.key;
        ''', ( pattern, ) ).fetchall()

    else:

        rows = connection.execute( '''
            SELECT k.key, COUNT( e.hash ), e.value_type
            FROM kvmeta_keys k JOIN kvmeta_entries e ON e.key_id = k.key_id
            GROUP BY k.key, e.value_type
            ORDER BY k.key;
        ''' ).fetchall()

    grouped: dict[ str, KeyStats ] = {}

    for ( key, file_count, value_type ) in rows:

        stats = grouped.get( key )

        if stats is None:

            stats = KeyStats( key, 0, 0, set(), 0 )
            grouped[ key ] = stats

        stats.file_count += file_count
        stats.entry_count += file_count
        stats.types.add( KVTypes.INT_TO_TYPE_LOOKUP[ value_type ] )

    # distinct value counts per key (one query, grouped in python)

    for ( key, distinct_count ) in connection.execute( '''
        SELECT k.key, COUNT( DISTINCT
            COALESCE( CAST( e.value_int AS TEXT ), '' ) || '|' ||
            COALESCE( CAST( e.value_real AS TEXT ), '' ) || '|' ||
            COALESCE( e.value_text, '' ) || '|' ||
            COALESCE( HEX( e.value_blob ), '' ) )
        FROM kvmeta_keys k JOIN kvmeta_entries e ON e.key_id = k.key_id
        GROUP BY k.key;
    ''' ):

        if key in grouped:

            grouped[ key ].distinct_values = distinct_count

    return [ grouped[ key ] for key in sorted( grouped.keys() ) ]


def ListKeys( connection, prefix: str | None = None ) -> list:

    return [ stats.key for stats in ListKeyStats( connection, prefix ) ]


def GetDistinctValues( connection, key: str ) -> list:

    """Returns [ DistinctValueRow( KVValue, count ) ] sorted by count desc."""

    key_id = _GetKeyId( connection, key )

    if key_id is None:

        return []

    rows = connection.execute( f'''
        SELECT e.{_VALUE_COLUMNS.replace( ', ', ', e.' )}, COUNT( e.hash )
        FROM kvmeta_entries e
        WHERE e.key_id = ?
        GROUP BY e.value_type, e.value_int, e.value_real, e.value_text, e.value_blob
        ORDER BY COUNT( e.hash ) DESC;
    ''', ( key_id, ) ).fetchall()

    results = []

    for ( value_type, value_int, value_real, value_text, value_blob, count ) in rows:

        results.append( DistinctValueRow( _RowToKVValue( ( value_type, value_int, value_real, value_text, value_blob ) ), count ) )

    return results


def FindHashes( connection, key: str, operator: str = 'exists', kv_value: KVTypes.KVValue | None = None, limit: int | None = None ) -> list:

    """operator: 'exists' | '=' | '!=' | '<' | '<=' | '>' | '>='

    Comparison operators only make sense for integer/float/timestamp;
    '=' and '!=' work for every type. Returns a list of 32-byte hashes.
    """

    key_id = _GetKeyId( connection, key )

    if key_id is None:

        return []

    sql = 'SELECT hash FROM kvmeta_entries WHERE key_id = ?'
    params: list = [ key_id ]

    if operator == 'exists':

        pass

    elif operator == '=' or operator == '!=':

        if kv_value is None:

            raise KVTypes.KVValueTypeError( 'A value is required for this operator.' )

        packed = KVTypes.PackValue( kv_value )

        if kv_value.value_type == KVTypes.KVValueType.TIMESTAMP:

            # instant equality: seconds + fraction, the stored zone is
            # display metadata and does not take part

            comparison = 'value_type = ? AND value_int = ? AND COALESCE( value_real, 0 ) = ?'

            comparison_params = [ packed.value_type, packed.value_int, kv_value.timestamp_micros or 0 ]

        else:

            conditions = [ 'value_type = ?' ]
            params.append( packed.value_type )

            for column in ( 'value_int', 'value_real', 'value_text', 'value_blob' ):

                value = getattr( packed, column )

                if value is None:

                    conditions.append( f'{column} IS NULL' )

                else:

                    conditions.append( f'{column} = ?' )
                    params.append( value )

            comparison = ' AND '.join( conditions )

            comparison_params = None

        if operator == '=':

            if comparison_params is not None:

                sql += f' AND ( {comparison} )'
                params.extend( comparison_params )

            else:

                sql += f' AND ( {comparison} )'

        else:

            if comparison_params is not None:

                sql += f' AND NOT ( {comparison} )'
                params.extend( comparison_params )

            else:

                sql += f' AND NOT ( {comparison} )'

    elif operator in ( '<', '<=', '>', '>=' ):

        if kv_value is None:

            raise KVTypes.KVValueTypeError( 'A value is required for this operator.' )

        if kv_value.value_type not in ( KVTypes.KVValueType.INTEGER, KVTypes.KVValueType.FLOAT, KVTypes.KVValueType.TIMESTAMP ):

            raise KVTypes.KVValueTypeError( 'Ordering comparisons are only supported for integer, float and timestamp values.' )

        packed = KVTypes.PackValue( kv_value )

        if kv_value.value_type == KVTypes.KVValueType.FLOAT:

            column = 'value_real'
            params.append( packed.value_real )

            sql += f' AND value_type = ? AND {column} {operator} ?'
            params.insert( 1, packed.value_type )

        elif kv_value.value_type == KVTypes.KVValueType.TIMESTAMP:

            # ordering over ( seconds, fraction ): a threshold with a
            # fraction ('>= 10:00:00.5') means what it says -- the OR
            # form is the row-value comparison ( a, b ) >= ( x, y )
            # written out, so it works on every sqlite

            seconds = packed.value_int
            micros = kv_value.timestamp_micros or 0

            fraction_compare = f'COALESCE( value_real, 0 ) {operator} ?'

            if operator in ( '>', '>=' ):

                sql += ' AND value_type = ? AND ( value_int > ? OR ( value_int = ? AND ' + fraction_compare + ' ) )'

            else:

                sql += ' AND value_type = ? AND ( value_int < ? OR ( value_int = ? AND ' + fraction_compare + ' ) )'

            params.extend( [ seconds, seconds, micros ] )
            params.insert( 1, packed.value_type )

        else:

            column = 'value_int'
            params.append( packed.value_int )

            sql += f' AND value_type = ? AND {column} {operator} ?'
            params.insert( 1, packed.value_type )

    else:

        raise KVTypes.KVValueTypeError( f'Unknown operator: {operator!r}' )

    sql += ' ORDER BY hash'

    if limit is not None and limit > 0:

        sql += ' LIMIT ?'
        params.append( int( limit ) )

    return [ bytes( row[ 0 ] ) for row in connection.execute( sql, params ) ]


def GetStats( connection ) -> dict:

    ( num_keys, ) = connection.execute( 'SELECT COUNT( * ) FROM kvmeta_keys;' ).fetchone()
    ( num_entries, ) = connection.execute( 'SELECT COUNT( * ) FROM kvmeta_entries;' ).fetchone()
    ( num_files, ) = connection.execute( 'SELECT COUNT( DISTINCT hash ) FROM kvmeta_entries;' ).fetchone()

    return {
        'num_keys' : num_keys,
        'num_entries' : num_entries,
        'num_files' : num_files,
    }


# --- writes ---

def SetValues( connection, hashes, key: str, kv_value: KVTypes.KVValue ) -> int:

    """Set `key` to `kv_value` for every hash. Returns number of rows written."""

    key = KVTypes.ValidateAndNormaliseKey( key )

    hashes = [ bytes( h ) for h in hashes ]

    key_id = _GetOrCreateKeyIds( connection, ( key, ) )[ key ]

    packed = KVTypes.PackValue( kv_value )

    written = 0

    for chunk in _ChunkSequence( hashes, HXC.KV_WRITE_BATCH_SIZE ):

        connection.executemany(
            '''
            INSERT INTO kvmeta_entries ( hash, key_id, value_type, value_int, value_real, value_text, value_blob )
            VALUES ( ?, ?, ?, ?, ?, ?, ? )
            ON CONFLICT ( hash, key_id ) DO UPDATE SET
                value_type = excluded.value_type,
                value_int = excluded.value_int,
                value_real = excluded.value_real,
                value_text = excluded.value_text,
                value_blob = excluded.value_blob;
            ''',
            [
                ( h, key_id, packed.value_type, packed.value_int, packed.value_real, packed.value_text, packed.value_blob )
                for h in chunk
            ]
        )

        written += len( chunk )

    return written


def RemoveValues( connection, hashes, key: str ) -> int:

    """Remove `key` from every given hash. Returns number of rows deleted."""

    key_id = _GetKeyId( connection, key )

    if key_id is None:

        return 0

    deleted = 0

    for chunk in _ChunkSequence( hashes, HXC.KV_WRITE_BATCH_SIZE ):

        placeholders = ', '.join( '?' * len( chunk ) )

        cursor = connection.execute(
            f'DELETE FROM kvmeta_entries WHERE key_id = ? AND hash IN ( {placeholders} );',
            [ key_id ] + [ bytes( h ) for h in chunk ]
        )

        deleted += cursor.rowcount

    # only this key can have become unused -- one index probe, not a
    # full purge scan

    _PurgeKeysIfUnused( connection, ( key_id, ) )

    return deleted


def _DeleteEntriesForHashes( connection, chunk ) -> tuple:
    """DELETE one chunk of hashes, answering ( rows_deleted, key_ids
    their rows carried ) so the caller can purge exactly those keys.

    Prefers sqlite's RETURNING (3.35+, 2021 -- the delete hands the
    key ids out for free); on older sqlite a DISTINCT pre-pass over the
    primary key collects them before the delete.
    """

    placeholders = ', '.join( '?' * len( chunk ) )

    hash_params = [ bytes( h ) for h in chunk ]

    try:

        cursor = connection.execute(
            f'DELETE FROM kvmeta_entries WHERE hash IN ( {placeholders} ) RETURNING key_id;',
            hash_params
        )

        rows = [ row[ 0 ] for row in cursor ]

        return ( len( rows ), set( rows ) )

    except sqlite3.OperationalError:

        pass # no RETURNING on this sqlite -- use the pre-pass

    affected = {
        row[ 0 ]
        for row in connection.execute(
            f'SELECT DISTINCT key_id FROM kvmeta_entries WHERE hash IN ( {placeholders} );',
            hash_params
        )
    }

    cursor = connection.execute(
        f'DELETE FROM kvmeta_entries WHERE hash IN ( {placeholders} );',
        hash_params
    )

    return ( cursor.rowcount, affected )


def RemoveAllForHashes( connection, hashes ) -> int:

    deleted = 0

    affected_key_ids: set = set()

    for chunk in _ChunkSequence( hashes, HXC.KV_WRITE_BATCH_SIZE ):

        ( chunk_deleted, chunk_keys ) = _DeleteEntriesForHashes( connection, chunk )

        deleted += chunk_deleted

        affected_key_ids.update( chunk_keys )

    _PurgeKeysIfUnused( connection, affected_key_ids )

    return deleted


def RemoveKeysEverywhere( connection, keys ) -> int:

    """Remove whole keys (and their entries) for every file."""

    keys = [ KVTypes.ValidateAndNormaliseKey( key ) for key in keys ]

    deleted = 0

    for key in keys:

        key_id = _GetKeyId( connection, key )

        if key_id is None:

            continue

        cursor = connection.execute( 'DELETE FROM kvmeta_entries WHERE key_id = ?;', ( key_id, ) )

        deleted += cursor.rowcount

        connection.execute( 'DELETE FROM kvmeta_keys WHERE key_id = ?;', ( key_id, ) )

    return deleted


def PurgeHashes( connection, hashes ) -> int:

    """Delete every entry for the given hashes (used by orphan cleanup)."""

    return RemoveAllForHashes( connection, hashes )


# --- export / import ---

def ExportAll( connection ) -> dict:

    """Returns { hash_hex: { key: [ type_name, json_value ] } }."""

    result: dict[ str, dict ] = {}

    for row in connection.execute( f'''
        SELECT e.hash, k.key, e.{_VALUE_COLUMNS.replace( ', ', ', e.' )}
        FROM kvmeta_entries e JOIN kvmeta_keys k ON k.key_id = e.key_id
        ORDER BY e.hash, k.key;
    ''' ):

        ( hash_bytes, key, value_type, value_int, value_real, value_text, value_blob ) = row

        kv_value = _RowToKVValue( ( value_type, value_int, value_real, value_text, value_blob ) )

        result.setdefault( bytes( hash_bytes ).hex(), {} )[ key ] = [
            kv_value.GetTypeString(),
            KVTypes.ValueToJSONValue( kv_value )
        ]

    return result


def ImportData( connection, data: dict, replace_existing: bool = True ) -> dict:

    """Import an ExportAll()-style dict. Returns counters."""

    imported_entries = 0
    imported_files = 0

    for ( hash_hex, entries ) in data.items():

        try:

            hash_bytes = bytes.fromhex( hash_hex )

        except ValueError:

            continue

        if len( hash_bytes ) != 32:

            continue

        file_had_something = False

        for ( key, payload ) in entries.items():

            try:

                key = KVTypes.ValidateAndNormaliseKey( key )

                type_name, json_value = payload

                value_type = KVTypes.NAME_TYPE_LOOKUP[ type_name ]

                kv_value = KVTypes.JSONValueToValue( value_type, json_value )

            except Exception:

                continue

            SetValues( connection, ( hash_bytes, ), key, kv_value )

            imported_entries += 1
            file_had_something = True

        if file_had_something:

            imported_files += 1

    return { 'imported_files' : imported_files, 'imported_entries' : imported_entries }
