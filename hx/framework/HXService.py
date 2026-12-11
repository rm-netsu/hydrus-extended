# Hydrus Extended — WTFPL

"""Base class for Hydrus Extended ext-services.

Subclasses live in `hx/services/<name>/` and define:

    SERVICE_NAME     stable, lowercase [a-z0-9_-]+; also the db filename stem
    SERVICE_VERSION  human-readable service version, e.g. '0.1.0'
    SCHEMA_VERSION   int, bumped on every schema change
    GetMigrations()  ((version, callable(connection)), ...) — migration
                     `version` transforms schema version-1 into `version`;
                     migration 1 creates the schema from nothing
    GetServiceInfoExtra()  extra rows for the hx_service_info table

Reads are submitted as blocking jobs against the shared worker thread;
writes are submitted as async jobs (with an optional callback) and are
wrapped in a transaction by the db controller.
"""

from hx import HXConstants as HXC


class HXService:

    SERVICE_NAME: str = 'abstract'
    SERVICE_VERSION: str = '0.0.0'
    SCHEMA_VERSION: int = 0

    def __init__( self, manager ):

        self._manager = manager

    # to be overridden

    @classmethod
    def GetMigrations( cls ) -> tuple:

        return ()

    @classmethod
    def GetServiceInfoExtra( cls ) -> dict:

        return {}

    def Start( self ) -> None:

        """Called after the db is migrated and the service is registered."""

        pass

    def Shutdown( self ) -> None:

        pass

    # plumbing

    @property
    def manager( self ):

        return self._manager

    def GetDBFilename( self ) -> str:

        return HXC.ExtServiceDBFilename( self.SERVICE_NAME )

    def _Read( self, fn, *args, **kwargs ):

        return self._manager.db.ReadSync( self.SERVICE_NAME, fn, *args, **kwargs )

    def _WriteSync( self, fn, *args, **kwargs ):

        return self._manager.db.WriteSync( self.SERVICE_NAME, fn, *args, **kwargs )

    def _Write( self, fn, *args, callback = None, **kwargs ):

        return self._manager.db.Write( self.SERVICE_NAME, fn, *args, callback = callback, **kwargs )
