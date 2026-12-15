# Hydrus Extended — WTFPL

"""Tests for the 0.8.0 ui settings layer: the row store (HXUISettingsDB),
the cached api (HXUISettings, against a fake manager), the legacy-blob
migration and the column-width helpers."""

import json
import os
import sqlite3
import unittest

os.environ.setdefault( 'QT_QPA_PLATFORM', 'offscreen' )

from hx.framework import HXUISettingsDB
from hx.ui import HXUISettings


class TestRowStore( unittest.TestCase ):
    """HXUISettingsDB over a bare sqlite connection."""

    def setUp( self ):

        self.connection = sqlite3.connect( ':memory:' )

        HXUISettingsDB.EnsureTable( self.connection )


    def test_set_get_delete_round_trip( self ):

        self.assertIsNone( HXUISettingsDB.GetValue( self.connection, 'missing' ) )

        HXUISettingsDB.SetValues( self.connection, { 'a' : '1', 'b' : '"x"' } )

        self.assertEqual( HXUISettingsDB.GetValue( self.connection, 'a' ), '1' )
        self.assertEqual( HXUISettingsDB.GetValue( self.connection, 'b' ), '"x"' )

        # upsert

        HXUISettingsDB.SetValues( self.connection, { 'a' : '2' } )

        self.assertEqual( HXUISettingsDB.GetValue( self.connection, 'a' ), '2' )

        self.assertEqual(
            HXUISettingsDB.GetValues( self.connection, [ 'a', 'b', 'missing' ] ),
            { 'a' : '2', 'b' : '"x"' }
        )

        HXUISettingsDB.DeleteKeys( self.connection, [ 'a' ] )

        self.assertIsNone( HXUISettingsDB.GetValue( self.connection, 'a' ) )


    def test_garbage_rows_are_ignored( self ):

        # non-str keys / values are dropped, not written

        written = HXUISettingsDB.SetValues( self.connection, { 'ok' : '1', 5 : 'x', 'bad' : None } )

        self.assertEqual( written, 1 )



class TestLegacyBlobMigration( unittest.TestCase ):

    def setUp( self ):

        self.connection = sqlite3.connect( ':memory:' )

        self.connection.execute( 'CREATE TABLE hx_globals ( key TEXT PRIMARY KEY, value TEXT NOT NULL );' )

        HXUISettingsDB.EnsureTable( self.connection )


    def test_blob_splits_into_rows_and_flag_goes( self ):

        blob = { 'mode' : 'tree', 'widths' : [ 100, 200 ], 'count' : 3 }

        self.connection.execute(
            'INSERT INTO hx_globals ( key, value ) VALUES ( ?, ? );',
            ( HXUISettingsDB.LEGACY_BLOB_FLAG, json.dumps( blob ) )
        )

        migrated = HXUISettingsDB.MigrateFromLegacyBlob( self.connection )

        self.assertEqual( migrated, 3 )

        # the flag is gone, the rows are there

        self.assertIsNone( self.connection.execute( 'SELECT value FROM hx_globals WHERE key = ?;', ( HXUISettingsDB.LEGACY_BLOB_FLAG, ) ).fetchone() )

        self.assertEqual( json.loads( HXUISettingsDB.GetValue( self.connection, 'mode' ) ), 'tree' )
        self.assertEqual( json.loads( HXUISettingsDB.GetValue( self.connection, 'widths' ) ), [ 100, 200 ] )


    def test_no_blob_is_a_noop( self ):

        self.assertEqual( HXUISettingsDB.MigrateFromLegacyBlob( self.connection ), 0 )


    def test_broken_blob_is_dropped_not_fatal( self ):

        self.connection.execute(
            'INSERT INTO hx_globals ( key, value ) VALUES ( ?, ? );',
            ( HXUISettingsDB.LEGACY_BLOB_FLAG, '{not json' )
        )

        self.assertEqual( HXUISettingsDB.MigrateFromLegacyBlob( self.connection ), 0 )

        self.assertIsNone( self.connection.execute( 'SELECT value FROM hx_globals WHERE key = ?;', ( HXUISettingsDB.LEGACY_BLOB_FLAG, ) ).fetchone() )



class _FakeManager:
    """Stand-in for HXManager: rows in a sqlite table, sync writes,
    async writes collected for inspection."""

    def __init__( self ):

        self.connection = sqlite3.connect( ':memory:' )

        self.connection.execute( 'CREATE TABLE hx_globals ( key TEXT PRIMARY KEY, value TEXT NOT NULL );' )

        HXUISettingsDB.EnsureTable( self.connection )

        self.async_writes: list = []


    def ReadUISetting( self, key ):

        return HXUISettingsDB.GetValue( self.connection, key )


    def WriteUISettings( self, key_to_json ):

        self.async_writes.append( dict( key_to_json ) )

        HXUISettingsDB.SetValues( self.connection, key_to_json )


    def WriteUISettingsSync( self, key_to_json ):

        HXUISettingsDB.SetValues( self.connection, key_to_json )



class TestCachedAPI( unittest.TestCase ):

    def setUp( self ):

        HXUISettings.ResetForTests()

        self.saved_manager_getter = HXUISettings._GetManager

        self.manager = _FakeManager()

        HXUISettings._GetManager = lambda: self.manager


    def tearDown( self ):

        HXUISettings._GetManager = self.saved_manager_getter

        HXUISettings.ResetForTests()


    def test_set_then_get_round_trip( self ):

        HXUISettings.SetUISetting( 'mode', 'tree' )

        # cached: answers even if the row were gone

        self.assertEqual( HXUISettings.GetUISetting( 'mode' ), 'tree' )

        # and the write was queued as one async upsert

        self.assertEqual( self.manager.async_writes, [ { 'mode' : '"tree"' } ] )

        # and landed in the table

        self.assertEqual( json.loads( HXUISettingsDB.GetValue( self.manager.connection, 'mode' ) ), 'tree' )


    def test_batch_update_is_one_write( self ):

        HXUISettings.UpdateUISettings( { 'a' : 1, 'b' : [ 1, 2 ], 'c' : 'x' } )

        self.assertEqual( len( self.manager.async_writes ), 1 )

        self.assertEqual( HXUISettings.GetUISetting( 'a' ), 1 )
        self.assertEqual( HXUISettings.GetUISetting( 'b' ), [ 1, 2 ] )
        self.assertEqual( HXUISettings.GetUISetting( 'c' ), 'x' )


    def test_cache_survives_and_defaults_answer( self ):

        self.assertIsNone( HXUISettings.GetUISetting( 'never.set' ) )

        self.assertEqual( HXUISettings.GetUISetting( 'never.set', 'fallback' ), 'fallback' )


    def test_flush_writes_the_cache_synchronously( self ):

        HXUISettings.SetUISetting( 'a', 1 )

        # simulate the async write having failed: the row is missing

        self.manager.connection.execute( 'DELETE FROM hx_ui_settings;' )

        HXUISettings.FlushUISettings()

        self.assertEqual( json.loads( HXUISettingsDB.GetValue( self.manager.connection, 'a' ) ), 1 )


    def test_read_from_disk_populates_the_cache( self ):

        # a row written by a previous session

        HXUISettingsDB.SetValues( self.manager.connection, { 'mode' : '"flat"' } )

        self.assertEqual( HXUISettings.GetUISetting( 'mode' ), 'flat' )

        # now cached: a disk wipe does not change the answer

        self.manager.connection.execute( 'DELETE FROM hx_ui_settings;' )

        self.assertEqual( HXUISettings.GetUISetting( 'mode' ), 'flat' )



class TestNoManagerFallback( unittest.TestCase ):

    def setUp( self ):

        HXUISettings.ResetForTests()

        self.saved_manager_getter = HXUISettings._GetManager

        HXUISettings._GetManager = lambda: None


    def tearDown( self ):

        HXUISettings._GetManager = self.saved_manager_getter

        HXUISettings.ResetForTests()


    def test_memory_fallback( self ):

        self.assertIsNone( HXUISettings.GetUISetting( 'x' ) )

        HXUISettings.SetUISetting( 'x', { 'k' : 'v' } )

        self.assertEqual( HXUISettings.GetUISetting( 'x' ), { 'k' : 'v' } )

        # flush without a manager is a no-op, not an error

        HXUISettings.FlushUISettings()



class TestSplitterAndColumnHelpers( unittest.TestCase ):

    def setUp( self ):

        HXUISettings.ResetForTests()

        self.saved_manager_getter = HXUISettings._GetManager

        HXUISettings._GetManager = lambda: None


    def tearDown( self ):

        HXUISettings._GetManager = self.saved_manager_getter

        HXUISettings.ResetForTests()


    def test_splitter_sizes_validation( self ):

        HXUISettings.SetUISetting( 'good', [ 100, 200 ] )

        self.assertEqual( HXUISettings.GetSplitterSizes( 'good', 2 ), [ 100, 200 ] )
        self.assertEqual( HXUISettings.GetSplitterSizes( 'good', 3 ), None )
        self.assertEqual( HXUISettings.GetSplitterSizes( 'good', 2, [ 5, 5 ] ), [ 100, 200 ] )
        self.assertEqual( HXUISettings.GetSplitterSizes( 'missing', 2, [ 7, 7 ] ), [ 7, 7 ] )

        HXUISettings.SetUISetting( 'tiny', [ 2, 200 ] )

        self.assertEqual( HXUISettings.GetSplitterSizes( 'tiny', 2, [ 'd' ] ), [ 'd' ] )


    def test_column_width_round_trip( self ):

        try:

            from qtpy import QtWidgets as QW

        except Exception:

            self.skipTest( 'qtpy + Qt not available' )

        app = QW.QApplication.instance() or QW.QApplication( [] )

        tree = QW.QTreeWidget()
        tree.setColumnCount( 3 )

        updates = {}

        HXUISettings.SaveColumnWidths( tree, 'widths', updates )

        self.assertEqual( len( updates[ 'widths' ] ), 3 )

        # restore into a fresh tree: sections take the stored sizes

        tree2 = QW.QTreeWidget()
        tree2.setColumnCount( 3 )

        HXUISettings.SetUISetting( 'widths', updates[ 'widths'] )

        HXUISettings.RestoreColumnWidths( tree2, 'widths' )

        for column in range( 3 ):

            self.assertEqual( tree2.header().sectionSize( column ), updates[ 'widths' ][ column ] )

        # garbage never raises

        HXUISettings.SetUISetting( 'widths', 'garbage' )

        HXUISettings.RestoreColumnWidths( tree2, 'widths' )



class TestFrameworkMigration( unittest.TestCase ):
    """The framework db itself migrates to v2 and carries the blob."""

    def test_framework_shim_migrates_the_blob( self ):

        from hx.framework import HXVersions
        from hx.HXBootstrap import _FrameworkServiceShim

        connection = sqlite3.connect( ':memory:' )

        # a 0.7.0 framework db: hx_globals with the blob, schema v1

        HXVersions.RunServiceMigrations( connection, _v1_shim() )

        connection.execute(
            'INSERT INTO hx_globals ( key, value ) VALUES ( ?, ? );',
            ( HXUISettingsDB.LEGACY_BLOB_FLAG, json.dumps( { 'options_last_panel_v1' : 'kvmeta', 'tag_list_display_search_page' : 'tree' } ) )
        )

        # boot the 0.8.0 shim: migration 2 runs

        info = HXVersions.RunServiceMigrations( connection, _FrameworkServiceShim )

        self.assertEqual( info[ 'schema_version' ], '2' )

        # the blob became rows, the flag is gone

        self.assertEqual( json.loads( HXUISettingsDB.GetValue( connection, 'options_last_panel_v1' ) ), 'kvmeta' )
        self.assertEqual( json.loads( HXUISettingsDB.GetValue( connection, 'tag_list_display_search_page' ) ), 'tree' )

        self.assertIsNone( connection.execute( 'SELECT value FROM hx_globals WHERE key = ?;', ( HXUISettingsDB.LEGACY_BLOB_FLAG, ) ).fetchone() )

        # existing flags (the disclaimer) survive untouched

        connection.execute(
            'INSERT INTO hx_globals ( key, value ) VALUES ( ?, ? );',
            ( 'disclaimer_accepted_hx_version', '0.7.0' )
        )

        connection.commit()

        info = HXVersions.RunServiceMigrations( connection, _FrameworkServiceShim )

        self.assertEqual( info[ 'schema_version' ], '2' )

        self.assertEqual(
            connection.execute( "SELECT value FROM hx_globals WHERE key = 'disclaimer_accepted_hx_version';" ).fetchone()[ 0 ],
            '0.7.0'
        )



def _v1_shim():

    class _V1Shim:

        SERVICE_NAME = 'hx'
        SERVICE_VERSION = '0.7.0'
        SCHEMA_VERSION = 1

        @classmethod
        def GetMigrations( cls ):

            def create_v1( connection ):

                connection.execute( 'CREATE TABLE IF NOT EXISTS hx_globals ( key TEXT PRIMARY KEY, value TEXT NOT NULL );' )

            return ( ( 1, create_v1 ), )

        @classmethod
        def GetServiceInfoExtra( cls ):

            return {}

    return _V1Shim



if __name__ == '__main__':

    unittest.main()
