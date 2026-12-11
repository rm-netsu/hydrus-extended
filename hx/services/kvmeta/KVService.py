# Hydrus Extended — WTFPL

"""The KVMeta service (v0.1.0).

Arbitrary typed key-value metadata attached to files by sha256 hash.
Data lives in `<db dir>/kvmeta.ext-service.db`, fully separate from the
main hydrus database so the vanilla client can safely share the same
database directory.
"""

from hx.framework.HXService import HXService
from hx.services.kvmeta import KVStorage
from hx.services.kvmeta import KVTypes


class ServiceKVMeta( HXService ):

    SERVICE_NAME = KVStorage.SERVICE_NAME
    SERVICE_VERSION = KVStorage.SERVICE_VERSION
    SCHEMA_VERSION = KVStorage.SCHEMA_VERSION

    def __init__( self, manager ):

        super().__init__( manager )

        self._initialised = False

    @classmethod
    def GetMigrations( cls ) -> tuple:

        return KVStorage.GetMigrations()

    @classmethod
    def GetServiceInfoExtra( cls ) -> dict:

        return { 'description' : 'arbitrary key-value metadata for files' }

    def Start( self ) -> None:

        # run migrations now (sync write job) so problems surface on boot

        self._WriteSync( KVStorage.InitAndMigrate )

        self._initialised = True

    # --- reads (blocking) ---

    def IsInitialised( self ) -> bool:

        return self._initialised

    def GetAllForHashes( self, hashes ) -> dict:

        """{ hash_bytes: { key: KVValue } }"""

        return self._Read( KVStorage.GetValuesForHashes, hashes )

    def GetAllForHash( self, hash_bytes: bytes ) -> dict:

        return self._Read( KVStorage.GetAllForHash, hash_bytes )

    def GetKeyStats( self, prefix: str | None = None ) -> list:

        if prefix is not None:

            prefix = KVTypes.ValidateAndNormaliseKey( prefix )

        return self._Read( KVStorage.ListKeyStats, prefix )

    def GetKeys( self, prefix: str | None = None ) -> list:

        return [ stats.key for stats in self.GetKeyStats( prefix ) ]

    def GetDistinctValues( self, key: str ) -> list:

        key = KVTypes.ValidateAndNormaliseKey( key )

        return self._Read( KVStorage.GetDistinctValues, key )

    def FindHashes( self, key: str, operator: str = 'exists', kv_value = None, limit: int | None = None ) -> list:

        key = KVTypes.ValidateAndNormaliseKey( key )

        return self._Read( KVStorage.FindHashes, key, operator, kv_value, limit )

    def GetStats( self ) -> dict:

        return self._Read( KVStorage.GetStats )

    def ExportAll( self ) -> dict:

        return self._Read( KVStorage.ExportAll )

    def GetHashesWithAnyEntry( self ) -> set:

        return self._Read( KVStorage.GetHashesWithAnyEntry )

    # --- writes (async; change event published after success) ---

    def _WriteAndNotify( self, fn, *args, hashes_touched = None, user_callback = None, **kwargs ):

        manager = self._manager

        def callback( result, error ):

            if error is None:

                manager.NotifyKVMetaChanged( hashes_touched )

            if user_callback is not None:

                try:

                    user_callback( result, error )

                except Exception:

                    import traceback

                    traceback.print_exc()

        return self._Write( fn, *args, callback = callback, **kwargs )

    def SetValues( self, hashes, key: str, kv_value: KVTypes.KVValue, callback = None ):

        key = KVTypes.ValidateAndNormaliseKey( key )

        hashes = set( hashes )

        if not hashes:

            raise KVTypes.KVKeyError( 'No files selected.' )

        return self._WriteAndNotify(
            KVStorage.SetValues, hashes, key, kv_value,
            hashes_touched = hashes, user_callback = callback
        )

    def RemoveValues( self, hashes, key: str, callback = None ):

        key = KVTypes.ValidateAndNormaliseKey( key )

        hashes = set( hashes )

        return self._WriteAndNotify(
            KVStorage.RemoveValues, hashes, key,
            hashes_touched = hashes, user_callback = callback
        )

    def RemoveAllForHashes( self, hashes, callback = None ):

        hashes = set( hashes )

        return self._WriteAndNotify(
            KVStorage.RemoveAllForHashes, hashes,
            hashes_touched = hashes, user_callback = callback
        )

    def RemoveKeysEverywhere( self, keys, callback = None ):

        keys = [ KVTypes.ValidateAndNormaliseKey( key ) for key in keys ]

        return self._WriteAndNotify(
            KVStorage.RemoveKeysEverywhere, keys,
            hashes_touched = None, user_callback = callback
        )

    def PurgeOrphanEntries( self, existing_hashes, callback = None ):

        """Delete entries whose hash is not in `existing_hashes`.

        `existing_hashes` is the set of hashes currently known to the
        hydrus client (see HXBootstrap/CLI for how it is obtained).
        Returns the queued job, or None if there was nothing to purge.
        """

        stored_hashes = self.GetHashesWithAnyEntry()

        orphan_hashes = stored_hashes.difference( existing_hashes )

        if not orphan_hashes:

            if callback is not None:

                callback( 0, None )

            return None

        return self._WriteAndNotify(
            KVStorage.PurgeHashes, orphan_hashes,
            hashes_touched = orphan_hashes, user_callback = callback
        )

    def ImportData( self, data: dict, callback = None ):

        return self._WriteAndNotify(
            KVStorage.ImportData, data,
            hashes_touched = None, user_callback = callback
        )
