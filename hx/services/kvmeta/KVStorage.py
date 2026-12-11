# Hydrus Extended — WTFPL

"""The KVMeta sqlite storage layer.

Pure functions over a sqlite3 connection; they are always executed on the
hx db worker thread. Schema v1:

    kvmeta_keys ( key_id, key )          key text is unique, lowercase
    kvmeta_entries ( hash, key_id, value_type, value_* )
        primary key ( hash, key_id ) -- one file, one key, one value
        index on key_id for key-first lookups

Files are identified by their raw 32-byte sha256 hash, which keeps this
database fully decoupled from the main hydrus db internals.
"""

from hx import HXConstants as HXC
from hx.framework import HXVersions
from hx.services.kvmeta import KVTypes

SCHEMA_VERSION = 1

SERVICE_NAME = 'kvmeta'
SERVICE_VERSION = '0.1.0'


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


def GetMigrations() -> tuple:

    return (
        ( 1, _CreateSchemaV1 ),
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


def _PurgeUnusedKeys( connection ) -> int:

    cursor = connection.execute(
        'DELETE FROM kvmeta_keys WHERE key_id NOT IN ( SELECT DISTINCT key_id FROM kvmeta_entries );'
    )

    return cursor.rowcount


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

        if operator == '=':

            sql += f' AND ( {comparison} )'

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

    _PurgeUnusedKeys( connection )

    return deleted


def RemoveAllForHashes( connection, hashes ) -> int:

    deleted = 0

    for chunk in _ChunkSequence( hashes, HXC.KV_WRITE_BATCH_SIZE ):

        placeholders = ', '.join( '?' * len( chunk ) )

        cursor = connection.execute(
            f'DELETE FROM kvmeta_entries WHERE hash IN ( {placeholders} );',
            [ bytes( h ) for h in chunk ]
        )

        deleted += cursor.rowcount

    _PurgeUnusedKeys( connection )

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
