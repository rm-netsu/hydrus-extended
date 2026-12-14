# Hydrus Extended — WTFPL

"""Shared embed rendering for the TagWiki views (0.7.0).

The page dialog's view tab, the page dialog's preview tab and the
browser's preview panel all render the same ``![[id:...]]`` /
``![[sha256:...]]`` / ``![[kvmeta:...]]`` file embeds, so the three
moving parts live here once:

* ``ResolveRefsToMedia`` -- one (caller-thread) pass that turns
  ``BodyEmbedRef`` objects into ``{ index: MediaResult | None }``
  (id and sha256 read the main db, kvmeta lookups go through the
  kvmeta ext-service, several matching files collapse to the newest,
  and every ref ends up in the dict -- None meaning 'no such file');
* ``StyleEmbedImages`` -- walks a fresh QTextDocument and gives every
  embed image fragment its reserved 96x96 box and its 'open this file'
  anchor (the layout never reflows when the pixmap arrives);
* ``QueueThumbnailLoads`` -- the per-thumbnail async job that loads,
  pads and publishes each pixmap into a browser's document.

Every dialog keeps its own state dicts (media / pixmaps / in-flight /
generation) and calls into here; nothing here is dialog-specific.
"""

from qtpy import QtCore as QC
from qtpy import QtGui as QG

from hydrus.client import ClientConstants as CC
from hydrus.client import ClientGlobals as CG
from hydrus.client.gui import ClientGUIAsync

from hx import HXBootstrap
from hx.services.kvmeta import KVSearch
from hx.services.tagwiki import TagWikiViewBlocks

# the square every embed thumbnail is padded into (matches the box the
# document reserves, see StyleEmbedImages)

THUMB_DISPLAY_SIZE = 96


def PickNewestHash( hashes ):
    """Several files can match one kvmeta embed -- take the newest by
    import time (ties and unreadable timestamps: the lowest hash, so
    the choice is at least deterministic)."""

    if not hashes:

        return None

    if len( hashes ) == 1:

        return next( iter( hashes ) )

    try:

        media_results = CG.client_controller.Read( 'media_results', hashes = list( hashes ) )

    except Exception:

        media_results = []

    if not media_results:

        return sorted( hashes )[ 0 ]

    def import_time( media_result ):

        try:

            return media_result.GetTimesManager().GetImportedTimestampMS( CC.COMBINED_LOCAL_FILE_DOMAINS_SERVICE_KEY ) or 0

        except Exception:

            return 0

    return max( media_results, key = lambda media_result: ( import_time( media_result ), media_result.GetHash() ) ).GetHash()


def ResolveRefsToMedia( refs ) -> dict:
    """Resolve body-embed refs to media results.

    Runs on the caller's thread (inside a dialog's async work callable);
    the caller publishes the result. Returns ``{ ref.index: MediaResult
    | None }`` -- every ref index is present, None meaning the ref did
    not resolve to a file the client knows about (rendered as a
    'file not found' chip).
    """

    embed_results: dict = {}  # ref index -> hash | None

    kvmeta_service = None

    try:

        manager = HXBootstrap.GetManager()

        if manager is not None:

            kvmeta_service = manager.GetKVMeta()

    except Exception:

        kvmeta_service = None

    for ref in refs:

        try:

            if ref.kind == 'id':

                hash_ids_to_hashes = CG.client_controller.Read( 'hash_ids_to_hashes', hash_ids = [ ref.file_id ] )

                embed_results[ ref.index ] = hash_ids_to_hashes.get( ref.file_id )

            elif ref.kind == 'sha256':

                embed_results[ ref.index ] = ref.GetHashBytes()

            elif ref.kind == 'kvmeta' and kvmeta_service is not None:

                spec = KVSearch.KVMetaSearchSpec( ref.kv_key, '=', ref.kv_value, True )

                hashes = KVSearch.ResolveSpecHashes( spec, kvmeta_service.FindHashes )

                embed_results[ ref.index ] = PickNewestHash( hashes )

            else:

                embed_results[ ref.index ] = None

        except Exception:

            embed_results[ ref.index ] = None

    # one batched media-results read for every resolved hash (unknown /
    # deleted files come back missing -> 'file not found' chips)

    embed_media: dict = { index: None for index in embed_results }

    resolved = { index: h for ( index, h ) in embed_results.items() if h is not None }

    if resolved:

        try:

            media_results_for_embeds = CG.client_controller.Read( 'media_results', hashes = list( set( resolved.values() ) ) )

            media_by_hash = { media_result.GetHash(): media_result for media_result in media_results_for_embeds }

        except Exception:

            media_by_hash = {}

        embed_media.update( { index: media_by_hash.get( h ) for ( index, h ) in resolved.items() } )

    return embed_media


def StyleEmbedImages( document, display_size = THUMB_DISPLAY_SIZE ) -> None:
    """Reserve every body-embed image's box and make it clickable.

    Qt's markdown importer cannot carry width/height/anchor on an
    image, so walk the fresh document once: every image fragment named
    'hxembedimg://<index>' gets a fixed box (the thumbnail pixmap
    arriving later never reflows the layout) and an anchor href the
    browser's link routing understands.
    """

    restyles = []

    block = document.firstBlock()

    while block.isValid():

        fragment_iterator = block.begin()

        while not fragment_iterator.atEnd():

            fragment = fragment_iterator.fragment()

            char_format = fragment.charFormat()

            if char_format.isImageFormat():

                index = TagWikiViewBlocks.ParseEmbedImageName( char_format.toImageFormat().name() )

                if index is not None:

                    image_format = char_format.toImageFormat()

                    image_format.setWidth( display_size )
                    image_format.setHeight( display_size )
                    image_format.setAnchor( True )
                    image_format.setAnchorHref( TagWikiViewBlocks.EncodeEmbedHref( index ) )

                    restyles.append( ( fragment.position(), image_format ) )

            fragment_iterator += 1

        block = block.next()

    if not restyles:

        return

    cursor = QG.QTextCursor( document )

    for ( position, image_format ) in restyles:

        cursor.setPosition( position, QG.QTextCursor.MoveMode.MoveAnchor )
        cursor.setPosition( position + 1, QG.QTextCursor.MoveMode.KeepAnchor )
        cursor.setCharFormat( image_format )


def QueueThumbnailLoads( parent, browser, jobs, pixmaps, in_flight, is_current, display_size = THUMB_DISPLAY_SIZE ) -> None:
    """Kick off one async thumbnail load per job.

    ``jobs`` yields ``( key, resource_name, media_result )``;
    ``pixmaps`` / ``in_flight`` are the caller's per-group bookkeeping
    dicts (keyed by the same key); ``is_current()`` is checked when a
    load finishes -- a dialog that moved on (or closed) drops the
    result instead of publishing into a dead document. Every pixmap is
    padded into a transparent square so the box reserved in the
    document never distorts or reflows on arrival.
    """

    for ( key, resource_name, media_result ) in jobs:

        if key in pixmaps or key in in_flight:

            continue

        in_flight.add( key )

        def work_callable( media_result = media_result ):

            thumbnail_hydrus_bmp = CG.client_controller.thumbnails_cache.GetThumbnail( media_result )

            return thumbnail_hydrus_bmp

        def publish_callable( thumbnail_hydrus_bmp, key = key, resource_name = resource_name, browser = browser ):

            if not is_current():

                return

            in_flight.discard( key )

            try:

                pixmap = thumbnail_hydrus_bmp.GetQtPixmap()

                scaled = pixmap.scaled( display_size, display_size, QC.Qt.AspectRatioMode.KeepAspectRatio, QC.Qt.TransformationMode.SmoothTransformation )

                square = QG.QPixmap( display_size, display_size )

                square.fill( QC.Qt.GlobalColor.transparent )

                painter = QG.QPainter( square )

                painter.drawPixmap( ( display_size - scaled.width() ) // 2, ( display_size - scaled.height() ) // 2, scaled )

                painter.end()

            except Exception:

                return

            pixmaps[ key ] = square

            browser.document().addResource( QG.QTextDocument.ResourceType.ImageResource, QC.QUrl( resource_name ), square )

            # the layout already reserved the box, a repaint is enough

            viewport = browser.viewport()

            if viewport is not None:

                viewport.update()

        job = ClientGUIAsync.AsyncQtJob( parent, work_callable, publish_callable )

        job.start()
