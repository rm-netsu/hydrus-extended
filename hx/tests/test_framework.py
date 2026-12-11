# Hydrus Extended — WTFPL

import os
import sqlite3
import tempfile
import threading

import unittest

from hx.framework import HXVersions
from hx.framework.HXDBController import HXDBController


class TestVersionHelpers( unittest.TestCase ):

    def test_parse( self ):

        self.assertEqual( HXVersions.ParseVersionString( '0.1.0' ), ( 0, 1, 0 ) )
        self.assertEqual( HXVersions.ParseVersionString( '10.20' ), ( 10, 20 ) )

        for bad in ( '', 'x.y.z', '1..2', None, 5 ):

            with self.assertRaises( HXVersions.HXVersionError ):

                HXVersions.ParseVersionString( bad )

    def test_is_newer( self ):

        self.assertTrue( HXVersions.IsNewer( '0.2.0', '0.1.9' ) )
        self.assertFalse( HXVersions.IsNewer( '0.1.0', '0.1.0' ) )
        self.assertFalse( HXVersions.IsNewer( '0.1', '0.1.1' ) )


class _FakeService:

    SERVICE_NAME = 'fake'
    SERVICE_VERSION = '9.9.9'
    SCHEMA_VERSION = 2

    @classmethod
    def GetMigrations( cls ):

        def migrate_1( connection ):

            connection.execute( 'CREATE TABLE fake_table ( id INTEGER PRIMARY KEY );' )

        def migrate_2( connection ):

            connection.execute( 'ALTER TABLE fake_table ADD COLUMN note TEXT;' )

        return (
            ( 2, migrate_2 ),
            ( 1, migrate_1 ),
        )

    @classmethod
    def GetServiceInfoExtra( cls ):

        return { 'description' : 'fake service for tests' }


class TestMigrations( unittest.TestCase ):

    def _Connect( self ):

        connection = sqlite3.connect( ':memory:' )

        HXVersions.EnsureServiceInfoTable( connection )

        return connection

    def test_fresh_full_chain( self ):

        connection = self._Connect()

        info = HXVersions.RunServiceMigrations( connection, _FakeService )

        self.assertEqual( info[ 'schema_version' ], '2' )
        self.assertEqual( info[ 'service_version' ], '9.9.9' )

        columns = { row[ 1 ] for row in connection.execute( 'PRAGMA table_info( fake_table );' ) }

        self.assertEqual( columns, { 'id', 'note' } )

    def test_stepwise( self ):

        connection = self._Connect()

        # pretend we are at v1 (v1 schema exists, version row says 1)

        connection.execute( 'CREATE TABLE fake_table ( id INTEGER PRIMARY KEY );' )

        HXVersions.WriteServiceInfo( connection, 'service_name', 'fake' )
        HXVersions.WriteServiceInfo( connection, 'schema_version', '1' )

        HXVersions.RunServiceMigrations( connection, _FakeService )

        self.assertEqual( HXVersions.ReadServiceInfo( connection )[ 'schema_version' ], '2' )

        columns = { row[ 1 ] for row in connection.execute( 'PRAGMA table_info( fake_table );' ) }

        self.assertIn( 'note', columns )

    def test_too_new_refused( self ):

        connection = self._Connect()

        HXVersions.WriteServiceInfo( connection, 'service_name', 'fake' )
        HXVersions.WriteServiceInfo( connection, 'schema_version', '3' )

        with self.assertRaises( HXVersions.HXVersionTooNewError ):

            HXVersions.RunServiceMigrations( connection, _FakeService )

    def test_wrong_service_refused( self ):

        connection = self._Connect()

        HXVersions.WriteServiceInfo( connection, 'service_name', 'other' )

        with self.assertRaises( HXVersions.HXVersionError ):

            HXVersions.RunServiceMigrations( connection, _FakeService )


class TestDBController( unittest.TestCase ):

    def _Controller( self, temp_dir ):

        controller = HXDBController()

        controller.RegisterDatabase( 'svc', os.path.join( temp_dir, 'svc.ext-service.db' ) )

        controller.Start()

        return controller

    def test_read_write_sync( self ):

        with tempfile.TemporaryDirectory() as temp_dir:

            controller = self._Controller( temp_dir )

            try:

                def create( connection ):

                    connection.execute( 'CREATE TABLE t ( id INTEGER PRIMARY KEY, name TEXT );' )

                def insert( connection ):

                    connection.execute( 'INSERT INTO t ( name ) VALUES ( ? );', ( 'hello', ) )

                def count( connection ):

                    return connection.execute( 'SELECT COUNT( * ) FROM t;' ).fetchone()[ 0 ]

                controller.WriteSync( 'svc', create )
                controller.WriteSync( 'svc', insert )

                self.assertEqual( controller.ReadSync( 'svc', count ), 1 )

                # unknown service raises cleanly

                with self.assertRaises( Exception ):

                    controller.ReadSync( 'nope', count )

            finally:

                controller.Shutdown()

            self.assertFalse( controller.IsRunning() )

    def test_async_write_and_callback( self ):

        with tempfile.TemporaryDirectory() as temp_dir:

            controller = self._Controller( temp_dir )

            try:

                def create( connection ):

                    connection.execute( 'CREATE TABLE t ( id INTEGER PRIMARY KEY );' )

                controller.WriteSync( 'svc', create )

                callback_results = []

                callback_event = threading.Event()

                def callback( result, error ):

                    callback_results.append( ( result, error ) )
                    callback_event.set()

                job = controller.Write( 'svc', lambda connection: connection.execute( 'INSERT INTO t DEFAULT VALUES;' ).rowcount, callback = callback )

                job.done.wait( timeout = 10 )
                callback_event.wait( timeout = 10 )

                self.assertEqual( callback_results[ 0 ][ 1 ], None )
                self.assertEqual( callback_results[ 0 ][ 0 ], 1 )

            finally:

                controller.Shutdown()

    def test_write_error_rolls_back_and_raises( self ):

        with tempfile.TemporaryDirectory() as temp_dir:

            controller = self._Controller( temp_dir )

            try:

                def create( connection ):

                    connection.execute( 'CREATE TABLE t ( id INTEGER PRIMARY KEY CHECK ( id < 10 ) );' )

                controller.WriteSync( 'svc', create )

                def bad_write( connection ):

                    connection.execute( 'INSERT INTO t ( id ) VALUES ( 5 );' )
                    connection.execute( 'INSERT INTO t ( id ) VALUES ( 50 );' )  # violates the check

                    return 'unreachable'

                with self.assertRaises( Exception ):

                    controller.WriteSync( 'svc', bad_write )

                count = controller.ReadSync( 'svc', lambda connection: connection.execute( 'SELECT COUNT( * ) FROM t;' ).fetchone()[ 0 ] )

                self.assertEqual( count, 0 )

            finally:

                controller.Shutdown()


if __name__ == '__main__':

    unittest.main()
