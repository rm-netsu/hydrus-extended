# Hydrus Extended — WTFPL

"""The TagWiki service (v0.2.0).

e621-style wiki pages for tags: one markdown page per ( tag, local tag
domain ) binding. In upstream hydrus v698 the local tag domains are the
local tag services, so the binding key is simply the service key of e.g.
'my tags' or 'downloader tags'.

Data lives in `<db dir>/tagwiki.ext-service.db`, fully separate from
the main hydrus database so the vanilla client can safely share the
same database directory.
"""

from hx.framework.HXService import HXService
from hx.services.tagwiki import TagWikiStorage
from hx.services.tagwiki import TagWikiTypes


class ServiceTagWiki( HXService ):

    SERVICE_NAME = TagWikiStorage.SERVICE_NAME
    SERVICE_VERSION = TagWikiStorage.SERVICE_VERSION
    SCHEMA_VERSION = TagWikiStorage.SCHEMA_VERSION

    def __init__( self, manager ):

        super().__init__( manager )

        self._initialised = False

    @classmethod
    def GetMigrations( cls ) -> tuple:

        return TagWikiStorage.GetMigrations()

    @classmethod
    def GetServiceInfoExtra( cls ) -> dict:

        return { 'description' : 'per-tag wiki pages (markdown), bound to local tag domains' }

    def Start( self ) -> None:

        # run migrations now (sync write job) so problems surface on boot

        self._WriteSync( TagWikiStorage.InitAndMigrate )

        self._initialised = True

    # --- reads (blocking) ---

    def IsInitialised( self ) -> bool:

        return self._initialised

    def GetPage( self, tag: str, tag_service_key: bytes ) -> TagWikiTypes.TagWikiPage | None:

        tag = TagWikiTypes.CleanAndValidateTag( tag )
        tag_service_key = TagWikiTypes.ValidateServiceKey( tag_service_key )

        return self._Read( TagWikiStorage.GetPage, tag, tag_service_key )

    def GetBindingsForTag( self, tag: str ) -> dict:
        """{ tag_service_key(bytes): TagWikiPage } -- every domain this
        tag has a wiki page in."""

        tag = TagWikiTypes.CleanAndValidateTag( tag )

        return self._Read( TagWikiStorage.GetBindingsForTag, tag )

    def SearchPages( self, tag_service_key = None, search_text = '', limit = None ) -> list:

        if tag_service_key is not None:

            tag_service_key = TagWikiTypes.ValidateServiceKey( tag_service_key )

        return self._Read( TagWikiStorage.SearchPages, tag_service_key, search_text, limit )

    def GetDomainStats( self ) -> dict:

        return self._Read( TagWikiStorage.GetDomainStats )

    def GetStats( self ) -> dict:

        return self._Read( TagWikiStorage.GetStats )

    def ExportAll( self ) -> dict:

        return self._Read( TagWikiStorage.ExportAll )

    # --- writes (async; change event published after success) ---

    def _WriteAndNotify( self, fn, *args, tag_touched = None, user_callback = None, **kwargs ):

        manager = self._manager

        def callback( result, error ):

            if error is None:

                manager.NotifyServiceChanged( 'tagwiki', tag_touched )

            if user_callback is not None:

                try:

                    user_callback( result, error )

                except Exception:

                    import traceback

                    traceback.print_exc()

        return self._Write( fn, *args, callback = callback, **kwargs )

    def SetPage( self, tag: str, tag_service_key: bytes, title: str = '', body: str = '', other_names = (), callback = None ):
        """Insert or update the ( tag, domain ) wiki page."""

        # validate synchronously so the ui gets immediate errors

        tag = TagWikiTypes.CleanAndValidateTag( tag )
        tag_service_key = TagWikiTypes.ValidateServiceKey( tag_service_key )
        title = TagWikiTypes.ValidateTitle( title )
        body = TagWikiTypes.ValidateBody( body )
        other_names = TagWikiTypes.ValidateOtherNames( other_names )

        return self._WriteAndNotify(
            TagWikiStorage.SetPage, tag, tag_service_key, title, body, other_names,
            tag_touched = tag, user_callback = callback
        )

    def DeletePages( self, pairs, callback = None ):
        """Delete pages for ( tag, tag_service_key ) pairs."""

        clean_pairs = []

        for ( tag, tag_service_key ) in pairs:

            clean_pairs.append( (
                TagWikiTypes.CleanAndValidateTag( tag ),
                TagWikiTypes.ValidateServiceKey( tag_service_key )
            ) )

        if not clean_pairs:

            if callback is not None:

                callback( 0, None )

            return None

        return self._WriteAndNotify(
            TagWikiStorage.DeletePages, clean_pairs,
            tag_touched = None, user_callback = callback
        )

    def ImportData( self, data: dict, callback = None ):

        if not isinstance( data, dict ):

            raise TagWikiTypes.TagWikiError( 'This file does not look like a tagwiki export.' )

        return self._WriteAndNotify(
            TagWikiStorage.ImportData, data,
            tag_touched = None, user_callback = callback
        )

    def PurgeOrphanPages( self, existing_service_keys, callback = None ):
        """Delete pages whose local tag domain no longer exists.

        `existing_service_keys` is the set of local tag service keys the
        client currently knows (the ui gathers them from the services
        manager). Returns the queued job, or None if there was nothing
        to purge.
        """

        stored_keys = self._Read( TagWikiStorage.GetServiceKeysWithPages )

        orphan_keys = stored_keys.difference( bytes( key ) for key in existing_service_keys )

        if not orphan_keys:

            if callback is not None:

                callback( 0, None )

            return None

        return self._WriteAndNotify(
            TagWikiStorage.PurgeOrphanServiceKeys, set( existing_service_keys ),
            tag_touched = None, user_callback = callback
        )
