# Hydrus Extended — WTFPL

"""Integration test: the full kvmeta service stack (worker thread + service
api) against a mock manager/controller, no gui."""

import os
import tempfile
import threading

import unittest

from hx.framework.HXDBController import HXDBController
from hx.framework import HXVersions
from hx.services.kvmeta import KVService
from hx.services.kvmeta import KVTypes

H1 = bytes.fromhex( 'aa' * 32 )
H2 = bytes.fromhex( 'bb' * 32 )
H3 = bytes.fromhex( 'cc' * 32 )


class MockManager:

    """Just enough of HXManager for ServiceKVMeta."""

    def __init__( self, db_dir ):

        self.db = HXDBController()

        self.db.RegisterDatabase( 'kvmeta', os.path.join( db_dir, 'kvmeta.ext-service.db' ) )
        self.db.Start()

        self.notifications = []
        self.notifications_lock = threading.Lock()

    def NotifyKVMetaChanged( self, hashes = None ):

        with self.notifications_lock:

            self.notifications.append( hashes )

    def Shutdown( self ):

        self.db.Shutdown()


class TestServiceKVMeta( unittest.TestCase ):

    def setUp( self ):

        self._temp_dir = tempfile.TemporaryDirectory()

        self.manager = MockManager( self._temp_dir.name )

        self.service = KVService.ServiceKVMeta( self.manager )
        self.service.Start()

    def tearDown( self ):

        self.service.Shutdown()
        self.manager.Shutdown()
        self._temp_dir.cleanup()

    def test_start_migrates_db( self ):

        # starting twice (like a second client boot) is stable

        service2 = KVService.ServiceKVMeta( self.manager )
        service2.Start()

        self.assertTrue( self.service.IsInitialised() )

    def test_set_get_remove_flow( self ):

        kv_value = KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 7 )

        job = self.service.SetValues( { H1, H2 }, 'test.integration.value', kv_value )

        job.done.wait( timeout = 10 )

        values = self.service.GetAllForHashes( { H1, H2, H3 } )

        self.assertEqual( values[ H1 ][ 'test.integration.value' ], kv_value )
        self.assertEqual( values[ H2 ][ 'test.integration.value' ], kv_value )
        self.assertNotIn( H3, values )

        # change notification fired with the touched hashes

        with self.manager.notifications_lock:

            self.assertIn( { H1, H2 }, self.manager.notifications )

        # remove

        job = self.service.RemoveValues( { H1 }, 'test.integration.value' )

        job.done.wait( timeout = 10 )

        values = self.service.GetAllForHash( H1 )

        self.assertEqual( values, {} )

    def test_invalid_key_rejected( self ):

        with self.assertRaises( KVTypes.KVKeyError ):

            self.service.SetValues( { H1 }, 'Bad Key!', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 1 ) )

    def test_find_hashes( self ):

        self.service.SetValues( { H1, H2 }, 'score', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 5 ) ).done.wait( timeout = 10 )
        self.service.SetValues( { H3 }, 'score', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 15 ) ).done.wait( timeout = 10 )

        found = self.service.FindHashes( 'score', '>', KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 10 ) )

        self.assertEqual( found, [ H3 ] )

    def test_export_import_round_trip( self ):

        self.service.SetValues( { H1 }, 'a.b', KVTypes.KVValue( KVTypes.KVValueType.STRING, 'hello' ) ).done.wait( timeout = 10 )

        export_data = self.service.ExportAll()

        self.assertEqual( export_data[ H1.hex() ][ 'a.b' ], [ 'string', 'hello' ] )

        job = self.service.ImportData( export_data )

        job.done.wait( timeout = 10 )

        self.assertEqual( job.result[ 'imported_entries' ], 1 )

    def test_purge_orphans( self ):

        self.service.SetValues( { H1, H2, H3 }, 'keep.me', KVTypes.KVValue( KVTypes.KVValueType.BOOLEAN, True ) ).done.wait( timeout = 10 )

        job = self.service.PurgeOrphanEntries( { H1, H2 } )  # H3 is 'unknown'

        self.assertIsNotNone( job )

        job.done.wait( timeout = 10 )

        values = self.service.GetAllForHashes( { H1, H2, H3 } )

        self.assertIn( 'keep.me', values[ H1 ] )
        self.assertNotIn( H3, values )


if __name__ == '__main__':

    unittest.main()
