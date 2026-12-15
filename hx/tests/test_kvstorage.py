# Hydrus Extended — WTFPL

import os
import sqlite3
import tempfile
import uuid

import unittest

from hx.services.kvmeta import KVStorage
from hx.services.kvmeta import KVTypes


H1 = bytes.fromhex( 'aa' * 32 )
H2 = bytes.fromhex( 'bb' * 32 )
H3 = bytes.fromhex( 'cc' * 32 )


def _Connect() -> sqlite3.Connection:

    connection = sqlite3.connect( ':memory:' )

    KVStorage.InitAndMigrate( connection )

    return connection


class TestSchema( unittest.TestCase ):

    def test_fresh_create( self ):

        connection = _Connect()

        info = dict( connection.execute( 'SELECT name, value FROM hx_service_info;' ) )

        self.assertEqual( info[ 'service_name' ], 'kvmeta' )
        self.assertEqual( info[ 'service_version' ], '0.2.0' )
        self.assertEqual( info[ 'schema_version' ], '2' )

    def test_reopen_is_stable( self ):

        with tempfile.TemporaryDirectory() as temp_dir:

            path = os.path.join( temp_dir, 'kvmeta.ext-service.db' )

            connection = sqlite3.connect( path )
            KVStorage.InitAndMigrate( connection )
            connection.commit()
            connection.close()

            connection = sqlite3.connect( path )
            info = KVStorage.InitAndMigrate( connection )

            self.assertEqual( info[ 'schema_version' ], '2' )
            connection.close()

    def test_version_too_new_refused( self ):

        connection = _Connect()

        connection.execute( "UPDATE hx_service_info SET value = '99' WHERE name = 'schema_version';" )

        with self.assertRaises( Exception ):

            KVStorage.InitAndMigrate( connection )


class TestEntries( unittest.TestCase ):

    def setUp( self ):

        self.connection = _Connect()

    def tearDown( self ):

        self.connection.close()

    def test_set_and_get( self ):

        kv_value = KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 5 )

        KVStorage.SetValues( self.connection, ( H1, H2 ), 'domain.sub.value', kv_value )

        result = KVStorage.GetValuesForHashes( self.connection, ( H1, H2, H3 ) )

        self.assertIn( H1, result )
        self.assertIn( H2, result )
        self.assertNotIn( H3, result )

        self.assertEqual( result[ H1 ][ 'domain.sub.value' ], kv_value )

    def test_overwrite_same_key( self ):

        KVStorage.SetValues( self.connection, ( H1, ), 'x.y', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 1 ) )
        KVStorage.SetValues( self.connection, ( H1, ), 'x.y', KVTypes.KVValue( KVTypes.KVValueType.STRING, 'now a string' ) )

        values = KVStorage.GetAllForHash( self.connection, H1 )

        self.assertEqual( values[ 'x.y' ], KVTypes.KVValue( KVTypes.KVValueType.STRING, 'now a string' ) )

    def test_remove_values( self ):

        KVStorage.SetValues( self.connection, ( H1, H2 ), 'x.y', KVTypes.KVValue( KVTypes.KVValueType.BOOLEAN, True ) )

        deleted = KVStorage.RemoveValues( self.connection, ( H1, ), 'x.y' )

        self.assertEqual( deleted, 1 )

        values = KVStorage.GetAllForHash( self.connection, H1 )

        self.assertNotIn( 'x.y', values )

        values = KVStorage.GetAllForHash( self.connection, H2 )

        self.assertIn( 'x.y', values )

    def test_remove_all_for_hashes( self ):

        KVStorage.SetValues( self.connection, ( H1, ), 'a.b', KVTypes.KVValue( KVTypes.KVValueType.FLOAT, 1.5 ) )
        KVStorage.SetValues( self.connection, ( H1, ), 'c.d', KVTypes.KVValue( KVTypes.KVValueType.FLOAT, 2.5 ) )

        deleted = KVStorage.RemoveAllForHashes( self.connection, ( H1, ) )

        self.assertEqual( deleted, 2 )
        self.assertEqual( KVStorage.GetAllForHash( self.connection, H1 ), {} )

    def test_remove_keys_everywhere( self ):

        KVStorage.SetValues( self.connection, ( H1, H2 ), 'a.b', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 1 ) )
        KVStorage.SetValues( self.connection, ( H1, ), 'c.d', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 2 ) )

        deleted = KVStorage.RemoveKeysEverywhere( self.connection, [ 'a.b' ] )

        self.assertEqual( deleted, 2 )

        self.assertEqual( KVStorage.ListKeys( self.connection ), [ 'c.d' ] )


class TestQueries( unittest.TestCase ):

    def setUp( self ):

        self.connection = _Connect()

        KVStorage.SetValues( self.connection, ( H1, H2 ), 'rating.score', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 10 ) )
        KVStorage.SetValues( self.connection, ( H3, ), 'rating.score', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 20 ) )
        KVStorage.SetValues( self.connection, ( H1, ), 'meta.title', KVTypes.KVValue( KVTypes.KVValueType.STRING, 'hello' ) )

    def tearDown( self ):

        self.connection.close()

    def test_list_keys( self ):

        keys = KVStorage.ListKeys( self.connection )

        self.assertEqual( keys, [ 'meta.title', 'rating.score' ] )

        keys = KVStorage.ListKeys( self.connection, prefix = 'rating' )

        self.assertEqual( keys, [ 'rating.score' ] )

    def test_key_stats( self ):

        stats = { s.key : s for s in KVStorage.ListKeyStats( self.connection ) }

        self.assertEqual( stats[ 'rating.score' ].file_count, 3 )
        self.assertEqual( stats[ 'rating.score' ].distinct_values, 2 )
        self.assertEqual( stats[ 'meta.title' ].file_count, 1 )

    def test_find_hashes( self ):

        found = KVStorage.FindHashes( self.connection, 'rating.score', 'exists' )
        self.assertEqual( set( found ), { H1, H2, H3 } )

        found = KVStorage.FindHashes( self.connection, 'rating.score', '=', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 10 ) )
        self.assertEqual( set( found ), { H1, H2 } )

        found = KVStorage.FindHashes( self.connection, 'rating.score', '>=', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 11 ) )
        self.assertEqual( set( found ), { H3 } )

        found = KVStorage.FindHashes( self.connection, 'meta.title', '=', KVTypes.KVValue( KVTypes.KVValueType.STRING, 'hello' ) )
        self.assertEqual( set( found ), { H1 } )

    def test_distinct_values( self ):

        rows = KVStorage.GetDistinctValues( self.connection, 'rating.score' )

        self.assertEqual( len( rows ), 2 )
        self.assertEqual( sum( row.count for row in rows ), 3 )

    def test_stats( self ):

        stats = KVStorage.GetStats( self.connection )

        self.assertEqual( stats[ 'num_keys' ], 2 )
        self.assertEqual( stats[ 'num_entries' ], 4 )
        self.assertEqual( stats[ 'num_files' ], 3 )


class TestExportImport( unittest.TestCase ):

    def test_round_trip( self ):

        connection = _Connect()

        u = uuid.uuid4()

        KVStorage.SetValues( connection, ( H1, ), 'a.b', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 1 ) )
        KVStorage.SetValues( connection, ( H1, ), 'a.c', KVTypes.KVValue( KVTypes.KVValueType.STRING, 'text' ) )
        KVStorage.SetValues( connection, ( H1, ), 'a.d', KVTypes.KVValue( KVTypes.KVValueType.UUID, u ) )
        KVStorage.SetValues( connection, ( H2, ), 'a.b', KVTypes.KVValue( KVTypes.KVValueType.TIMESTAMP, 1765440000 ) )

        export_data = KVStorage.ExportAll( connection )

        self.assertIn( H1.hex(), export_data )
        self.assertEqual( export_data[ H1.hex() ][ 'a.d' ], [ 'uuid', str( u ) ] )

        connection.close()

        # import into a fresh db

        connection2 = _Connect()

        counters = KVStorage.ImportData( connection2, export_data )

        self.assertEqual( counters[ 'imported_files' ], 2 )
        self.assertEqual( counters[ 'imported_entries' ], 4 )

        restored = KVStorage.GetAllForHash( connection2, H1 )

        self.assertEqual( restored[ 'a.d' ], KVTypes.KVValue( KVTypes.KVValueType.UUID, u ) )

        connection2.close()

    def test_import_skips_garbage( self ):

        connection = _Connect()

        counters = KVStorage.ImportData( connection, {
            'not-hex' : { 'a.b' : [ 'integer', 1 ] },
            'zz' : { 'a.b' : [ 'integer', 1 ] },
            H1.hex() : { 'bad key!!' : [ 'integer', 1 ], 'ok.key' : [ 'no-such-type', 1 ] },
        } )

        self.assertEqual( counters[ 'imported_entries' ], 0 )
        self.assertEqual( KVStorage.GetStats( connection )[ 'num_entries' ], 0 )


class TestPurge( unittest.TestCase ):

    def test_purge_orphans( self ):

        connection = _Connect()

        KVStorage.SetValues( connection, ( H1, H2, H3 ), 'a.b', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 1 ) )

        deleted = KVStorage.PurgeHashes( connection, { H2 } )

        self.assertEqual( deleted, 1 )

        stats = KVStorage.GetStats( connection )

        self.assertEqual( stats[ 'num_files' ], 2 )



class TestSchemaV2( unittest.TestCase ):
    """The 0.2.0 storage / indexing optimisation."""

    def test_entries_table_is_without_rowid( self ):

        connection = _Connect()

        ( sql, ) = connection.execute( "SELECT sql FROM sqlite_master WHERE name = 'kvmeta_entries';" ).fetchone()

        self.assertIn( 'WITHOUT ROWID', sql )


    def test_covering_key_index_exists_and_old_one_gone( self ):

        connection = _Connect()

        indexes = {
            name for ( name, ) in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = 'kvmeta_entries';"
            )
        }

        self.assertIn( 'kvmeta_entries_key_id_hash', indexes )
        self.assertNotIn( 'kvmeta_entries_key_id', indexes )

        # and it really covers the hash column

        ( sql, ) = connection.execute( "SELECT sql FROM sqlite_master WHERE name = 'kvmeta_entries_key_id_hash';" ).fetchone()

        self.assertIn( 'key_id', sql )
        self.assertIn( 'hash', sql )


    def test_v1_database_migrates_and_keeps_its_rows( self ):

        with tempfile.TemporaryDirectory() as temp_dir:

            path = os.path.join( temp_dir, 'kvmeta.ext-service.db' )

            connection = sqlite3.connect( path )

            # hand-build a 0.1.0 (schema v1) database with one entry

            KVStorage._CreateSchemaV1( connection )

            from hx.framework import HXVersions

            HXVersions.WriteServiceInfo( connection, 'service_name', 'kvmeta' )
            HXVersions.WriteServiceInfo( connection, 'schema_version', '1' )
            HXVersions.WriteServiceInfo( connection, 'service_version', '0.1.0' )

            kv_value = KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 42 )

            packed = KVTypes.PackValue( kv_value )

            connection.execute( 'INSERT INTO kvmeta_keys ( key ) VALUES ( ? );', ( 'test.key', ) )
            connection.execute(
                'INSERT INTO kvmeta_entries ( hash, key_id, value_type, value_int ) VALUES ( ?, 1, ?, ? );',
                ( H1, packed.value_type, packed.value_int )
            )
            connection.commit()
            connection.close()

            # migrate

            connection = sqlite3.connect( path )

            info = KVStorage.InitAndMigrate( connection )

            self.assertEqual( info[ 'schema_version' ], '2' )

            # the row survived

            values = KVStorage.GetAllForHash( connection, H1 )

            self.assertIn( 'test.key', values )
            self.assertEqual( values[ 'test.key' ].value, 42 )

            # and the v2 shape is in place

            ( sql, ) = connection.execute( "SELECT sql FROM sqlite_master WHERE name = 'kvmeta_entries';" ).fetchone()

            self.assertIn( 'WITHOUT ROWID', sql )

            connection.close()


    def test_remove_cleans_up_unused_keys( self ):

        connection = _Connect()

        KVStorage.SetValues( connection, ( H1, ), 'test.key', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 1 ) )
        KVStorage.SetValues( connection, ( H2, ), 'other.key', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 2 ) )

        self.assertEqual( len( KVStorage.ListKeys( connection ) ), 2 )

        # removing the only entry of a key takes the key with it

        KVStorage.RemoveValues( connection, ( H1, ), 'test.key' )

        self.assertEqual( KVStorage.ListKeys( connection ), [ 'other.key' ] )

        # but a key that still has entries stays

        KVStorage.RemoveAllForHashes( connection, ( H3, ) )

        self.assertEqual( KVStorage.ListKeys( connection ), [ 'other.key' ] )

        KVStorage.RemoveAllForHashes( connection, ( H2, ) )

        self.assertEqual( KVStorage.ListKeys( connection ), [] )


class TestTimestampQueries( unittest.TestCase ):
    """Fraction- and zone-aware FindHashes (0.2.0)."""

    T = KVTypes.KVValueType.TIMESTAMP

    def setUp( self ):

        self.connection = _Connect()

        # three files: 10:00:00.000, 10:00:00.500, 10:00:01.000
        # (2026-12-11, utc); the middle one stored with an explicit zone

        base = 1796983200

        KVStorage.SetValues( self.connection, ( H1, ), 'shot.date', KVTypes.KVValue( self.T, base ) )
        KVStorage.SetValues( self.connection, ( H2, ), 'shot.date', KVTypes.KVValue( self.T, base, timestamp_micros = 500000, timestamp_tz = 'EST' ) )
        KVStorage.SetValues( self.connection, ( H3, ), 'shot.date', KVTypes.KVValue( self.T, base + 1 ) )


    def test_equality_matches_the_instant_not_the_zone( self ):

        found = KVStorage.FindHashes( self.connection, 'shot.date', '=', KVTypes.KVValue( self.T, 1796983200, timestamp_micros = 500000 ) )

        # the EST zone on the stored row does not block the match

        self.assertEqual( found, [ H2 ] )


    def test_ordering_respects_the_fraction( self ):

        threshold_half = KVTypes.ParseTimestampValueFromText( '2026-12-11 10:00:00.5' )
        threshold_whole = KVTypes.ParseTimestampValueFromText( '2026-12-11 10:00:00' )

        self.assertEqual( threshold_half.value, 1796983200 )
        self.assertEqual( threshold_half.timestamp_micros, 500000 )

        # >= .5 -> only the .5 row and the later one

        found = KVStorage.FindHashes( self.connection, 'shot.date', '>=', threshold_half )

        self.assertEqual( set( found ), { H2, H3 } )

        # > .5 -> only the later one (a plain value_int > would have
        # wrongly kept H2)

        found = KVStorage.FindHashes( self.connection, 'shot.date', '>', threshold_half )

        self.assertEqual( found, [ H3 ] )

        # <= whole second -> only the exact-second rows (the .5 row is
        # out -- a plain value_int <= would have wrongly kept it)

        found = KVStorage.FindHashes( self.connection, 'shot.date', '<=', threshold_whole )

        self.assertEqual( found, [ H1 ] )

        # < .5 -> only H1

        found = KVStorage.FindHashes( self.connection, 'shot.date', '<', threshold_half )

        self.assertEqual( found, [ H1 ] )


    def test_predicate_zone_thresholds( self ):

        # the same threshold expressed in another zone is still the
        # same instant

        threshold = KVTypes.ParseTimestampValueFromText( '2026-12-11 13:00:00.5 GMT+3' )

        found = KVStorage.FindHashes( self.connection, 'shot.date', '>', threshold )

        self.assertEqual( found, [ H3 ] )


    def test_old_whole_second_comparisons_still_work( self ):

        found = KVStorage.FindHashes( self.connection, 'shot.date', '>=', KVTypes.KVValue( self.T, 1796983200 ) )

        self.assertEqual( set( found ), { H1, H2, H3 } )

        found = KVStorage.FindHashes( self.connection, 'shot.date', '<', KVTypes.KVValue( self.T, 1796983201 ) )

        self.assertEqual( set( found ), { H1, H2 } )


    def test_values_round_trip_with_extras( self ):

        base = 1796983200

        rich = KVTypes.KVValue( self.T, base, timestamp_tz = 'GMT+3', timestamp_micros = 250000 )

        KVStorage.SetValues( self.connection, ( H1, ), 'rich.date', rich )

        values = KVStorage.GetAllForHash( self.connection, H1 )

        self.assertEqual( values[ 'rich.date' ], rich )
        self.assertEqual( values[ 'rich.date' ].timestamp_tz, 'GMT+3' )
        self.assertEqual( values[ 'rich.date' ].timestamp_micros, 250000 )

        self.assertEqual( values[ 'rich.date' ].ToDisplayString(), '2026-12-11 13:00:00.25 GMT+3' )


if __name__ == '__main__':

    unittest.main()
