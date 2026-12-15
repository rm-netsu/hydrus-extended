# Hydrus Extended — WTFPL

"""The Hydrus Extended manager (bootstrap).

Created once per client session from the ClientController hook. Owns:
  * the shared ext-service db worker thread,
  * the set of running services (kvmeta, tagwiki in 0.1.0),
  * the per-service change listeners (gui refresh),
  * small global flags in the framework db (disclaimer accepted, ...).

The framework db itself (`hx.ext-service.db`) stores the service registry
metadata and global flags. Every service keeps its own
`<name>.ext-service.db`.
"""

import os
import threading
import traceback

from hx import HXConstants as HXC
from hx import HX_VERSION
from hx.framework import HXVersions
from hx.framework.HXDBController import HXDBController
from hx.services import GetServiceClasses


# global flags stored in the framework db
FLAG_DISCLAIMER_ACCEPTED = 'disclaimer_accepted_hx_version'


class _FrameworkServiceShim:

    """A pseudo-service for the framework db itself."""

    SERVICE_NAME = HXC.FRAMEWORK_SERVICE_NAME
    SERVICE_VERSION = HX_VERSION
    SCHEMA_VERSION = 2

    @classmethod
    def GetMigrations( cls ) -> tuple:

        def create_v1( connection ):

            connection.execute( '''
                CREATE TABLE IF NOT EXISTS hx_globals (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
            ''' )

        def migrate_v2_ui_settings( connection ):
            """0.8.0: the ui settings move from one JSON blob under the
            'ui_settings_v1' global flag to per-key rows in
            hx_ui_settings (see HXUISettingsDB) -- one row per setting,
            writes touch only their own keys."""

            from hx.framework import HXUISettingsDB

            HXUISettingsDB.EnsureTable( connection )

            HXUISettingsDB.MigrateFromLegacyBlob( connection )

        return (
            ( 1, create_v1 ),
            ( 2, migrate_v2_ui_settings ),
        )

    @classmethod
    def GetServiceInfoExtra( cls ) -> dict:

        return { 'description' : 'Hydrus Extended framework registry' }


class HXManager:

    def __init__( self, controller ):

        self._controller = controller
        self._db_dir = controller.GetDBDir()

        self._db = HXDBController()

        self._services: dict[ str, object ] = {}
        self._service_errors: dict[ str, str ] = {}

        self._service_listeners: dict[ str, list ] = {}
        self._listeners_lock = threading.Lock()

        self._started = False

    # --- lifecycle ---

    def Start( self ) -> None:

        if self._started:

            return

        self._db.RegisterDatabase( HXC.FRAMEWORK_SERVICE_NAME, self._GetFrameworkDBPath() )

        self._db.Start()

        self._started = True

        # framework db first (registry + flags)

        try:

            self._db.WriteSync(
                HXC.FRAMEWORK_SERVICE_NAME,
                HXVersions.RunServiceMigrations,
                _FrameworkServiceShim()
            )

        except Exception as e:

            self._RecordStartupError( HXC.FRAMEWORK_SERVICE_NAME, e )

            return  # without the framework db nothing else makes sense

        # then every registered service

        for service_class in GetServiceClasses():

            service_name = service_class.SERVICE_NAME

            try:

                self._db.RegisterDatabase( service_name, self._GetServiceDBPath( service_name ) )

                service = service_class( self )
                service.Start()

                self._services[ service_name ] = service

            except Exception as e:

                self._RecordStartupError( service_name, e )

    def Shutdown( self ) -> None:

        if not self._started:

            return

        # anything a dialog left pending goes to disk before the worker
        # stops (HXUISettings keeps a small write-behind buffer)

        try:

            from hx.ui import HXUISettings

            HXUISettings.FlushUISettings()

        except Exception:

            traceback.print_exc()

        for service in self._services.values():

            try:

                service.Shutdown()

            except Exception:

                traceback.print_exc()

        try:

            self._db.Shutdown()

        except Exception as e:

            print( f'Hydrus Extended: db worker shutdown problem: {e}' )

        self._services = {}
        self._started = False

    def _RecordStartupError( self, service_name: str, error: Exception ) -> None:

        message = f'{service_name}: {error}'

        self._service_errors[ service_name ] = message

        print( f'Hydrus Extended: service failed to start: {message}' )

        traceback.print_exc()

    # --- accessors ---

    @property
    def db( self ) -> HXDBController:

        return self._db

    def GetDBDir( self ) -> str:

        return self._db_dir

    def GetService( self, name: str ):

        return self._services.get( name, None )

    def GetKVMeta( self ):

        return self._services.get( 'kvmeta', None )

    def GetTagWiki( self ):

        return self._services.get( 'tagwiki', None )

    def GetServiceNames( self ) -> list:

        return sorted( self._services.keys() )

    def GetServiceErrors( self ) -> dict:

        return dict( self._service_errors )

    def IsServiceRunning( self, name: str ) -> bool:

        return name in self._services

    def _GetFrameworkDBPath( self ) -> str:

        return os.path.join( self._db_dir, HXC.FRAMEWORK_DB_FILENAME )

    def _GetServiceDBPath( self, service_name: str ) -> str:

        return os.path.join( self._db_dir, HXC.ExtServiceDBFilename( service_name ) )

    # --- framework db flags ---

    def ReadGlobalFlag( self, key: str ) -> str | None:

        def read( connection ):

            row = connection.execute( 'SELECT value FROM hx_globals WHERE key = ?;', ( key, ) ).fetchone()

            if row is None:

                return None

            return row[ 0 ]

        try:

            return self._db.ReadSync( HXC.FRAMEWORK_SERVICE_NAME, read )

        except Exception as e:

            print( f'Hydrus Extended: could not read flag {key!r}: {e}' )

            return None

    def WriteGlobalFlag( self, key: str, value: str ) -> None:

        def write( connection ):

            connection.execute(
                'INSERT INTO hx_globals ( key, value ) VALUES ( ?, ? ) ON CONFLICT ( key ) DO UPDATE SET value = excluded.value;',
                ( key, value )
            )

        try:

            self._db.WriteSync( HXC.FRAMEWORK_SERVICE_NAME, write )

        except Exception as e:

            print( f'Hydrus Extended: could not write flag {key!r}: {e}' )

    # --- ui settings (per-key rows in hx_ui_settings, 0.8.0) ---

    def ReadUISetting( self, key: str ) -> str | None:
        """The raw JSON document of one ui setting (None when absent)."""

        from hx.framework import HXUISettingsDB

        try:

            return self._db.ReadSync( HXC.FRAMEWORK_SERVICE_NAME, HXUISettingsDB.GetValue, key )

        except Exception as e:

            print( f'Hydrus Extended: could not read ui setting {key!r}: {e}' )

            return None

    def WriteUISettings( self, key_to_json: dict ) -> None:
        """Upsert ui setting rows asynchronously (one tiny write job;
        the single db worker serialises them, so nothing is lost)."""

        from hx.framework import HXUISettingsDB

        try:

            self._db.Write( HXC.FRAMEWORK_SERVICE_NAME, HXUISettingsDB.SetValues, key_to_json )

        except Exception as e:

            print( f'Hydrus Extended: could not write ui settings: {e}' )

    def WriteUISettingsSync( self, key_to_json: dict ) -> None:
        """The blocking variant -- the shutdown flush uses it."""

        from hx.framework import HXUISettingsDB

        self._db.WriteSync( HXC.FRAMEWORK_SERVICE_NAME, HXUISettingsDB.SetValues, key_to_json )

    # --- service change events ---

    def AddServiceListener( self, service_name: str, listener ) -> None:

        """listener( argument_or_None ) -- called on the qt gui thread."""

        with self._listeners_lock:

            listeners = self._service_listeners.setdefault( service_name, [] )

            if listener not in listeners:

                listeners.append( listener )

    def RemoveServiceListener( self, service_name: str, listener ) -> None:

        with self._listeners_lock:

            listeners = self._service_listeners.get( service_name )

            if listeners is not None and listener in listeners:

                listeners.remove( listener )

    def NotifyServiceChanged( self, service_name: str, argument = None ) -> None:

        """Called from the db worker thread after successful writes."""

        with self._listeners_lock:

            listeners = list( self._service_listeners.get( service_name, [] ) )

        if not listeners:

            return

        controller = self._controller

        gui = getattr( controller, 'gui', None )

        if gui is None:

            return

        for listener in listeners:

            try:

                controller.CallAfterQtSafe( gui, listener, argument )

            except Exception:

                traceback.print_exc()

    # --- kvmeta change events (thin wrappers over the generic ones) ---

    def AddKVMetaListener( self, listener ) -> None:

        """listener( hashes_or_None ) -- called on the qt gui thread."""

        self.AddServiceListener( 'kvmeta', listener )

    def RemoveKVMetaListener( self, listener ) -> None:

        self.RemoveServiceListener( 'kvmeta', listener )

    def NotifyKVMetaChanged( self, hashes = None ) -> None:

        """Called from the db worker thread after successful writes."""

        self.NotifyServiceChanged( 'kvmeta', hashes )

    # --- orphans ---

    def GetKnownClientHashes( self ) -> set:

        """Hashes currently known to the hydrus client (read job).

        Uses the public 'file_info_managers' controller read, which only
        returns hashes the db still knows about.
        """

        kvmeta = self.GetKVMeta()

        if kvmeta is None:

            return set()

        stored_hashes = kvmeta.GetHashesWithAnyEntry()

        if not stored_hashes:

            return set()

        try:

            file_info_managers = self._controller.Read( 'file_info_managers', stored_hashes )

        except Exception as e:

            print( f'Hydrus Extended: could not fetch known hashes for purge: {e}' )

            return set()

        return { fim.hash for fim in file_info_managers }


# --- module-level singleton ---

_manager: HXManager | None = None
_manager_lock = threading.Lock()


def StartManager( controller ) -> HXManager:

    global _manager

    with _manager_lock:

        if _manager is not None:

            return _manager

        manager = HXManager( controller )

        manager.Start()

        _manager = manager

        return _manager


def ShutdownManager() -> None:

    global _manager

    with _manager_lock:

        if _manager is None:

            return

        _manager.Shutdown()

        _manager = None


def GetManager() -> HXManager | None:

    return _manager


def GetKVMeta():

    manager = GetManager()

    if manager is None:

        return None

    return manager.GetKVMeta()


def GetTagWiki():

    manager = GetManager()

    if manager is None:

        return None

    return manager.GetTagWiki()
