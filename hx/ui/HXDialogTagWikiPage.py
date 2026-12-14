# Hydrus Extended — WTFPL

"""The per-tag TagWiki page dialog (e621-style wiki page).

One dialog per tag, with three tabs:

  view     the saved page rendered as markdown (Qt's own engine),
           followed by blocks derived from the *main* tag system --
           "The following tags are aliased to this tag:" (tag siblings),
           "This tag implicates:" / "The following tags implicate this
           tag:" (tag parents) -- and a small row of the most recent
           files with this tag. These blocks exist even when the tag has
           no wiki page yet.
  edit     title, other names (comma-separated) and the markdown source
  preview  the *unsaved* edit fields rendered as markdown

The page body itself may reference other tags and files:

  [[tag]] / [[tag|display text]]   a link to that tag's wiki page
  ![[id:123]]                      an inline thumbnail of that file
  ![[sha256:<64 hex chars>]]       ditto, by sha256 hash
  ![[kvmeta:<key>:<value>]]        ditto, the newest file whose kvmeta
                                   <key> equals <value> (the value is
                                   everything up to the closing ']]')

Tag links work everywhere the body renders (view + preview); embedded
thumbnails are resolved and fetched for the view tab -- the preview
shows them as small `[file: ...]` chips. Tokens inside code spans or
fenced code blocks stay literal.

The binding row at the top selects which local tag domain ('my tags',
'downloader tags', ...) the page belongs to -- the same tag can have
different wiki content in every domain. Switching the domain loads that
binding's page and re-reads the tag-system blocks for that domain;
saving writes to the currently selected domain and leaves other
bindings untouched.

The whole view tab lives inside one QTextBrowser document (header, body,
tag-system blocks, thumbnails), so growing content scrolls inside the
browser instead of resizing the dialog -- that was the old
'content slightly does not fit' scrollbar bug.
"""

from qtpy import QtCore as QC
from qtpy import QtGui as QG
from qtpy import QtWidgets as QW

from hydrus.core import HydrusConstants as HC
from hydrus.client import ClientConstants as CC
from hydrus.client import ClientGlobals as CG
from hydrus.client import ClientLocation
from hydrus.client.gui import ClientGUIAsync
from hydrus.client.gui import ClientGUIDialogsMessage
from hydrus.client.gui import ClientGUIDialogsQuick
from hydrus.client.gui import ClientGUIFunctions
from hydrus.client.gui import QtPorting as QP
from hydrus.client.gui.panels import ClientGUIScrolledPanels
from hydrus.client.gui.widgets import ClientGUICommon
from hydrus.client.media import ClientMediaSort
from hydrus.client.metadata import ClientTags
from hydrus.client.search import ClientSearchFileSearchContext
from hydrus.client.search import ClientSearchPredicate
from hydrus.client.search import ClientSearchTagContext

from hx import HXBootstrap
from hx.services.kvmeta import KVSearch
from hx.services.tagwiki import TagWikiTypes
from hx.services.tagwiki import TagWikiViewBlocks

TAB_VIEW = 0
TAB_EDIT = 1
TAB_PREVIEW = 2

RECENT_FILE_LIMIT = TagWikiViewBlocks.MAX_RECENT_FILES
THUMB_DISPLAY_SIZE = 96
THUMB_RESOURCE_SCHEME = 'hxtthumb'


def _GetLocalTagDomains() -> list:
    """[ ( service_key(bytes), service_name(str) ) ] for every local tag
    domain (in v698: every local tag service)."""

    services = CG.client_controller.services_manager.GetServices( ( HC.LOCAL_TAG, ) )

    return [ ( service.GetServiceKey(), service.GetName() ) for service in services ]


def _PickEmbedHash( hashes ):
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


class TagWikiPagePanel( ClientGUIScrolledPanels.ResizingScrolledPanel ):

    def __init__( self, parent, tagwiki_service, tag = '', tag_service_key = None ):

        super().__init__( parent )

        self._tagwiki = tagwiki_service

        self._tag = ( tag or '' ).strip().lower()

        self._creating = not self._tag

        # ( service_key, name ) rows; None until the first successful reload

        self._domains: list = []
        self._bindings: dict = {}  # service_key -> TagWikiPage
        self._domain_stats: dict = {}

        self._current_service_key = None

        # --- state derived from the main tag system (async) ---

        self._tag_system_info = None  # None = not loaded yet, else dict
        self._recent_media_results: list = []
        self._recent_has_more = False
        self._tag_system_generation = 0
        self._thumb_pixmaps: dict = {}  # recent-file index -> QG.QPixmap
        self._thumbs_in_flight: set = set()
        self._initial_tab_done = False

        # --- state derived from the page body (async) ---

        # the current body's embed tokens (TagWikiViewBlocks.BodyEmbedRef)

        self._body_embeds: list = []

        # ref index -> MediaResult (resolved) or None (no such file);
        # a missing key means 'not resolved yet' (fetch in flight)

        self._embed_media: dict = {}
        self._embed_pixmaps: dict = {}  # ref index -> QG.QPixmap
        self._embed_in_flight: set = set()

        manager = HXBootstrap.GetManager()
        manager.AddServiceListener( 'tagwiki', self._TagWikiChanged )

        #

        # only visible for the 'no local tag domains' error -- a hidden
        # word-wrapped label must never grow the layout (scrollbar bug)

        self._info_label = ClientGUICommon.BetterStaticText( self, '' )
        self._info_label.setWordWrap( True )
        self._info_label.setVisible( False )

        # --- binding row ---

        if self._creating:

            self._tag_input = QW.QLineEdit( self )
            self._tag_input.setPlaceholderText( 'namespace:subtag, e.g. character:jane' )
            self._tag_input.setMinimumWidth( ClientGUIFunctions.ConvertTextToPixelWidth( self._tag_input, 36 ) )

            self._tag_label = None

        else:

            self._tag_input = None

            self._tag_label = ClientGUICommon.BetterStaticText( self, self._tag )

        self._domain_choice = ClientGUICommon.BetterChoice( self )
        self._domain_choice.currentIndexChanged.connect( self._DomainChanged )

        self._bindings_label = ClientGUICommon.BetterStaticText( self, '' )
        self._bindings_label.setWordWrap( True )

        # reserve the tallest text this label can hold, so a loaded page
        # never grows the minimum layout size (scrollbar bug)

        ( min_width, min_height ) = ClientGUIFunctions.ConvertTextToPixels( self._bindings_label, ( 0, 2 ) )

        self._bindings_label.setMinimumHeight( min_height )

        # --- view tab ---

        self._view_browser = QW.QTextBrowser( self )
        self._view_browser.setOpenExternalLinks( False )
        self._view_browser.setOpenLinks( False )
        self._view_browser.setReadOnly( True )
        self._view_browser.anchorClicked.connect( self._AnchorClicked )

        ( min_width, min_height ) = ClientGUIFunctions.ConvertTextToPixels( self._view_browser, ( 72, 24 ) )

        self._view_browser.setMinimumSize( min_width, min_height )

        self._edit_button = ClientGUICommon.BetterButton( self, 'edit page', self._SwitchToEdit )
        self._edit_button.setToolTip( ClientGUIFunctions.WrapToolTip( 'Edit this page (title, other names, markdown body).' ) )

        self._delete_button = ClientGUICommon.BetterButton( self, 'delete page', self._DeleteClicked )
        self._delete_button.setToolTip( ClientGUIFunctions.WrapToolTip( 'Delete this page from the selected tag domain. Other domains keep their pages.' ) )

        # --- edit tab ---

        self._title_input = QW.QLineEdit( self )
        self._title_input.setPlaceholderText( 'optional display title, e.g. Jane Harker (character)' )

        self._other_names_input = QW.QLineEdit( self )
        self._other_names_input.setPlaceholderText( 'comma-separated alternative names, e.g. jane h, harker' )

        self._body_input = QW.QPlainTextEdit( self )
        self._body_input.setPlaceholderText( 'the page body, in markdown' )

        ( min_width, min_height ) = ClientGUIFunctions.ConvertTextToPixels( self._body_input, ( 72, 20 ) )

        self._body_input.setMinimumSize( min_width, min_height )

        self._help_button = ClientGUICommon.BetterButton( self, 'markdown help', self._ShowMarkdownHelp )
        self._save_button = ClientGUICommon.BetterButton( self, 'save page', self._SaveClicked )
        self._save_button.setToolTip( ClientGUIFunctions.WrapToolTip( 'Save to the selected tag domain. Other domains are not touched.' ) )

        # --- preview tab ---

        self._preview_browser = QW.QTextBrowser( self )
        self._preview_browser.setOpenExternalLinks( False )
        self._preview_browser.setOpenLinks( False )
        self._preview_browser.setReadOnly( True )
        self._preview_browser.anchorClicked.connect( self._AnchorClicked )

        self._preview_browser.setMinimumSize( min_width, min_height )

        #

        self._tabs = QW.QTabWidget( self )
        self._tabs.currentChanged.connect( self._TabChanged )

        # view

        view_panel = QW.QWidget( self._tabs )

        view_vbox = QP.VBoxLayout()

        QP.AddToLayout( view_vbox, self._view_browser, CC.FLAGS_EXPAND_BOTH_WAYS )

        view_button_row = QP.HBoxLayout()

        QP.AddToLayout( view_button_row, self._edit_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( view_button_row, self._delete_button, CC.FLAGS_CENTER_PERPENDICULAR )

        QP.AddToLayout( view_vbox, view_button_row, CC.FLAGS_ON_RIGHT )

        view_panel.setLayout( view_vbox )

        self._tabs.addTab( view_panel, 'view' )

        # edit

        edit_panel = QW.QWidget( self._tabs )

        edit_grid = QW.QGridLayout()

        edit_grid.addWidget( ClientGUICommon.BetterStaticText( edit_panel, 'title' ), 0, 0 )
        edit_grid.addWidget( self._title_input, 0, 1 )
        edit_grid.addWidget( ClientGUICommon.BetterStaticText( edit_panel, 'other names' ), 1, 0 )
        edit_grid.addWidget( self._other_names_input, 1, 1 )
        edit_grid.addWidget( ClientGUICommon.BetterStaticText( edit_panel, 'body' ), 2, 0 )
        edit_grid.addWidget( self._body_input, 2, 1 )

        edit_grid.setColumnStretch( 1, 1 )
        edit_grid.setRowStretch( 2, 1 )

        edit_button_row = QP.HBoxLayout()

        QP.AddToLayout( edit_button_row, self._help_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( edit_button_row, self._save_button, CC.FLAGS_CENTER_PERPENDICULAR )

        edit_vbox = QP.VBoxLayout()

        QP.AddToLayout( edit_vbox, edit_grid, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( edit_vbox, edit_button_row, CC.FLAGS_ON_RIGHT )

        edit_panel.setLayout( edit_vbox )

        self._tabs.addTab( edit_panel, 'edit' )

        # preview

        preview_panel = QW.QWidget( self._tabs )

        preview_vbox = QP.VBoxLayout()

        QP.AddToLayout( preview_vbox, self._preview_browser, CC.FLAGS_EXPAND_BOTH_WAYS )

        preview_panel.setLayout( preview_vbox )

        self._tabs.addTab( preview_panel, 'preview' )

        #

        binding_grid = QW.QGridLayout()

        self._binding_grid = binding_grid

        binding_grid.addWidget( ClientGUICommon.BetterStaticText( self, 'tag' ), 0, 0 )

        if self._creating:

            binding_grid.addWidget( self._tag_input, 0, 1 )

        else:

            binding_grid.addWidget( self._tag_label, 0, 1 )

        binding_grid.addWidget( ClientGUICommon.BetterStaticText( self, 'tag domain' ), 1, 0 )
        binding_grid.addWidget( self._domain_choice, 1, 1 )
        binding_grid.addWidget( self._bindings_label, 2, 0, 1, 2 )

        binding_grid.setColumnStretch( 1, 1 )

        vbox = QP.VBoxLayout()

        QP.AddToLayout( vbox, self._info_label, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( vbox, binding_grid, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( vbox, self._tabs, CC.FLAGS_EXPAND_BOTH_WAYS )

        self.widget().setLayout( vbox )

        #

        self._Reload( select_service_key = tag_service_key )


    def CleanBeforeDestroy( self ):

        manager = HXBootstrap.GetManager()

        if manager is not None:

            manager.RemoveServiceListener( 'tagwiki', self._TagWikiChanged )

        # cancel any in-flight tag-system lookups

        self._tag_system_generation += 1


    # --- data ---

    def _GetSelectedServiceKey( self ):

        return self._domain_choice.currentData()


    def _Reload( self, select_service_key = None ):
        """Re-read domains, bindings and the current page from the service."""

        self._domains = _GetLocalTagDomains()

        if not self._domains:

            self._info_label.setText( 'No local tag domains found -- add one under services > manage services first.' )
            self._info_label.setVisible( True )

            self._tabs.setEnabled( False )
            self._domain_choice.setEnabled( False )

            return

        if not self._creating:

            self._bindings = self._tagwiki.GetBindingsForTag( self._tag )

        else:

            self._bindings = {}

        try:

            self._domain_stats = self._tagwiki.GetDomainStats()

        except Exception:

            self._domain_stats = {}

        # pick the domain to show

        if select_service_key is None:

            select_service_key = self._current_service_key

        if select_service_key is None or select_service_key not in [ key for ( key, name ) in self._domains ]:

            try:

                select_service_key = CG.client_controller.services_manager.GetDefaultLocalTagService().GetServiceKey()

            except Exception:

                select_service_key = self._domains[ 0 ][ 0 ]

        # (re)build the combo without firing _DomainChanged

        self._domain_choice.blockSignals( True )

        self._domain_choice.clear()

        for ( service_key, name ) in self._domains:

            label = name

            if service_key in self._bindings:

                label += ' *'

            self._domain_choice.addItem( label, service_key )

        self._domain_choice.blockSignals( False )

        index = self._domain_choice.findData( select_service_key )

        if index != -1:

            self._domain_choice.setCurrentIndex( index )

        self._current_service_key = select_service_key

        # bindings summary

        if self._creating:

            self._bindings_label.setText( 'type a tag, pick a tag domain, write the page and save. (* marks domains that already have a page for the tag.)' )

        elif self._bindings:

            names = []

            for ( service_key, name ) in self._domains:

                if service_key in self._bindings:

                    names.append( name )

            if not names:

                # bound to a domain that vanished (should not happen)

                names = [ key.hex() for key in self._bindings.keys() ]

            self._bindings_label.setText( 'this tag has wiki page(s) in: {} (* marks domains that already have a page.)'.format( ', '.join( names ) ) )

        else:

            self._bindings_label.setText( 'no wiki page for this tag yet -- the edit tab starts a new one for the selected domain.' )

        self._LoadCurrentPage()


    def _LoadCurrentPage( self ):
        """Load the current domain's page into the view and edit tabs."""

        page = self._GetCurrentPage()

        self._PrepareBodyEmbeds( page )
        self._RenderViewDocument()
        self._QueueTagSystemInfoFetch()

        # edit tab fields

        self._title_input.setText( page.title if page is not None else '' )
        self._other_names_input.setText( ', '.join( page.other_names ) if page is not None else '' )
        self._body_input.setPlainText( page.body if page is not None else '' )

        self._delete_button.setEnabled( page is not None )

        # tab default on the very first load only: a creating dialog
        # starts on edit; a known tag without a page stays on view so the
        # tag-system blocks (aliases / implications / recent files) show

        if not self._initial_tab_done:

            if self._creating:

                self._tabs.setCurrentIndex( TAB_EDIT )

            self._initial_tab_done = True


    def _GetCurrentPage( self ):

        if self._creating or self._current_service_key is None:

            return None

        return self._bindings.get( self._current_service_key )


    def _GetDomainName( self, service_key ) -> str:

        for ( key, name ) in self._domains:

            if key == service_key:

                return name

        try:

            return CG.client_controller.services_manager.GetNameSafe( service_key )

        except Exception:

            return service_key.hex() if service_key is not None else '?'

    def _PrepareBodyEmbeds( self, page ):
        """(Re)parse the current page body for file-embed tokens.

        The parse is pure/deterministic (the render step runs it again
        to build the actual markdown); this call only fixes the ref
        numbering the async resolution and the thumbnail loads use, and
        resets the per-body resolution state.
        """

        body = page.body if page is not None else ''

        ( unused, self._body_embeds ) = TagWikiViewBlocks.PrepareBodyMarkdown( body )

        self._embed_media = {}
        self._embed_pixmaps = {}
        self._embed_in_flight = set()


    # --- view document ---

    def _ThumbResourceName( self, index ) -> str:

        return f'{THUMB_RESOURCE_SCHEME}://{index}'


    def _RenderViewDocument( self ):
        """Compose the whole view tab into the QTextBrowser document."""

        page = self._GetCurrentPage()

        domain_name = self._GetDomainName( self._current_service_key )

        document = self._view_browser.document()

        document.clear()

        for ( index, pixmap ) in self._thumb_pixmaps.items():

            # resources survive clear(), but re-add in case Qt flushed them

            document.addResource( QG.QTextDocument.ResourceType.ImageResource, QC.QUrl( self._ThumbResourceName( index ) ), pixmap )

        for ( index, pixmap ) in self._embed_pixmaps.items():

            document.addResource( QG.QTextDocument.ResourceType.ImageResource, QC.QUrl( TagWikiViewBlocks.BuildEmbedImageName( index ) ), pixmap )

        cursor = QG.QTextCursor( document )

        if self._creating:

            cursor.insertMarkdown( '*type a tag, pick a tag domain and save to create the page. the view tab then shows aliases, implications and recent files for the tag.*' )

            return

        cursor.insertHtml( TagWikiViewBlocks.BuildHeaderHTML( self._tag, domain_name, page ) )

        cursor.insertBlock()

        if page is not None and page.body.strip():

            # body-embedded thumbnails: while a ref's file is being
            # resolved (or once it proved unresolvable) the renderer
            # swaps in a small chip instead of the image box

            def render_embed( ref ):

                if ref.index in self._embed_media and self._embed_media[ ref.index ] is None:

                    return ref.GetPlaceholderMarkup( 'file not found' )

                return ref.GetImageMarkup()

            ( prepared_body, unused_embeds ) = TagWikiViewBlocks.PrepareBodyMarkdown( page.body, render_embed )

            cursor.insertMarkdown( prepared_body )

            # every embed image gets its reserved 96x96 box + an 'open
            # this file' anchor, so the layout never reflows when the
            # pixmap arrives and the thumbnail is clickable

            self._StyleEmbedImages( document )

        elif page is not None:

            cursor.insertMarkdown( '*this page has no body yet*' )

        else:

            cursor.insertMarkdown( f'*no wiki page for this tag in* **{domain_name}** *yet -- the edit tab starts one.*' )

        # --- blocks derived from the main tag system ---

        if self._tag_system_info is None:

            cursor.insertBlock()
            cursor.insertHtml( '<hr><p><i>loading tag relations and recent files from the client database ...</i></p>' )

        else:

            relations_html = TagWikiViewBlocks.BuildTagRelationsBlocksHTML(
                self._tag,
                self._tag_system_info.get( 'siblings', () ),
                self._tag_system_info.get( 'ancestors', () ),
                self._tag_system_info.get( 'descendants', () )
            )

            if relations_html:

                cursor.insertBlock()
                cursor.insertHtml( '<hr>' + relations_html )

            num_files = len( self._recent_media_results )

            recent_html = TagWikiViewBlocks.BuildRecentFilesHTML(
                num_files,
                self._recent_has_more,
                self._ThumbResourceName,
                search_href = TagWikiViewBlocks.BuildSearchHref() if num_files > 0 else None
            )

            cursor.insertBlock()
            cursor.insertHtml( '<hr>' + recent_html )


    def _StyleEmbedImages( self, document ):
        """Reserve every body-embed image's box and make it clickable.

        Qt's markdown importer cannot carry width/height/anchor on an
        image, so walk the fresh document once: every image fragment
        named 'hxembedimg://<index>' gets a fixed 96x96 size (the
        thumbnail pixmap arriving later never reflows the layout, same
        trick as the recent-files row) and an anchor href the browser's
        existing link routing understands.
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

                        image_format.setWidth( THUMB_DISPLAY_SIZE )
                        image_format.setHeight( THUMB_DISPLAY_SIZE )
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


    def _QueueTagSystemInfoFetch( self ):
        """Async: read sibling/parent chains and the newest files for the
        current tag + tag domain from the main client database, and
        resolve the page body's embedded-thumbnail refs to files."""

        if self._creating or not self._tag:

            self._tag_system_info = None
            self._recent_media_results = []
            self._recent_has_more = False
            self._thumb_pixmaps = {}
            self._thumbs_in_flight = set()
            self._embed_media = {}
            self._embed_pixmaps = {}
            self._embed_in_flight = set()

            return

        self._tag_system_generation += 1

        generation = self._tag_system_generation

        tag = self._tag
        service_key = self._current_service_key
        embed_refs = list( self._body_embeds )

        def work_callable():

            siblings: set = set()
            ideal_tag = tag
            ancestors: set = set()
            descendants: set = set()
            media_results: list = []
            has_more = False

            try:

                lookup = CG.client_controller.Read( 'tag_siblings_and_parents_lookup', ClientTags.TAG_DISPLAY_DISPLAY_ACTUAL, [ tag ] )

                ( sibling_chain_members, ideal_tag, descendants, ancestors ) = lookup[ tag ][ service_key ]

                siblings = { sibling for sibling in sibling_chain_members }

                ancestors = set( ancestors )
                descendants = set( descendants )

            except Exception:

                pass # no relations -> the blocks simply do not render

            try:

                tag_predicate = ClientSearchPredicate.Predicate( ClientSearchPredicate.PREDICATE_TYPE_TAG, value = tag, inclusive = True )
                limit_predicate = ClientSearchPredicate.Predicate( ClientSearchPredicate.PREDICATE_TYPE_SYSTEM_LIMIT, RECENT_FILE_LIMIT )

                tag_context = ClientSearchTagContext.TagContext( service_key = service_key )
                location_context = ClientLocation.LocationContext.STATICCreateSimple( CC.COMBINED_LOCAL_FILE_DOMAINS_SERVICE_KEY )

                file_search_context = ClientSearchFileSearchContext.FileSearchContext(
                    location_context = location_context,
                    tag_context = tag_context,
                    predicates = [ tag_predicate, limit_predicate ]
                )

                sort_by = ClientMediaSort.MediaSort( sort_type = ( 'system', CC.SORT_FILES_BY_IMPORT_TIME ), sort_order = CC.SORT_DESC )

                hash_ids = CG.client_controller.Read( 'file_query_ids', file_search_context, sort_by = sort_by, apply_implicit_limit = False )

                hash_ids = list( hash_ids )[ : RECENT_FILE_LIMIT ]

                has_more = len( hash_ids ) >= RECENT_FILE_LIMIT

                if hash_ids:

                    hash_ids_to_hashes = CG.client_controller.Read( 'hash_ids_to_hashes', hash_ids = hash_ids )

                    unsorted_media_results = CG.client_controller.Read( 'media_results_from_ids', hash_ids )

                    hashes_to_media_results = { media_result.GetHash() : media_result for media_result in unsorted_media_results }

                    # keep the newest-first order of the search

                    for hash_id in hash_ids:

                        hash = hash_ids_to_hashes.get( hash_id )

                        if hash is not None and hash in hashes_to_media_results:

                            media_results.append( hashes_to_media_results[ hash ] )

            except Exception:

                media_results = []

            # --- resolve the page body's embed tokens ---

            embed_results: dict = {}  # ref index -> hash | None

            if embed_refs:

                kvmeta_service = None

                try:

                    manager = HXBootstrap.GetManager()

                    if manager is not None:

                        kvmeta_service = manager.GetKVMeta()

                except Exception:

                    kvmeta_service = None

                for ref in embed_refs:

                    try:

                        if ref.kind == 'id':

                            hash_ids_to_hashes = CG.client_controller.Read( 'hash_ids_to_hashes', hash_ids = [ ref.file_id ] )

                            embed_results[ ref.index ] = hash_ids_to_hashes.get( ref.file_id )

                        elif ref.kind == 'sha256':

                            embed_results[ ref.index ] = ref.GetHashBytes()

                        elif ref.kind == 'kvmeta' and kvmeta_service is not None:

                            spec = KVSearch.KVMetaSearchSpec( ref.kv_key, '=', ref.kv_value, True )

                            hashes = KVSearch.ResolveSpecHashes( spec, kvmeta_service.FindHashes )

                            embed_results[ ref.index ] = _PickEmbedHash( hashes )

                        else:

                            embed_results[ ref.index ] = None

                    except Exception:

                        embed_results[ ref.index ] = None

            # one batched media-results read for every resolved hash
            # (unknown / deleted files come back missing -> 'file not
            # found' chips in the view)

            # every ref index ends up in here: MediaResult when it
            # resolved to a known file, None when it did not

            embed_media: dict = { index: None for index in embed_results }

            resolved = { index: h for ( index, h ) in embed_results.items() if h is not None }

            if resolved:

                try:

                    media_results_for_embeds = CG.client_controller.Read( 'media_results', hashes = list( set( resolved.values() ) ) )

                    media_by_hash = { media_result.GetHash(): media_result for media_result in media_results_for_embeds }

                except Exception:

                    media_by_hash = {}

                embed_media.update( { index: media_by_hash.get( h ) for ( index, h ) in resolved.items() } )

            return {
                'siblings' : siblings,
                'ideal_tag' : ideal_tag,
                'ancestors' : ancestors,
                'descendants' : descendants,
                'media_results' : media_results,
                'has_more' : has_more,
                'embed_media' : embed_media
            }

        def publish_callable( result ):

            if generation != self._tag_system_generation:

                return # a newer fetch (or a destroy) happened meanwhile

            self._tag_system_info = {
                'siblings' : result[ 'siblings' ],
                'ideal_tag' : result[ 'ideal_tag' ],
                'ancestors' : result[ 'ancestors' ],
                'descendants' : result[ 'descendants' ]
            }

            self._recent_media_results = result[ 'media_results' ]
            self._recent_has_more = result[ 'has_more' ]
            self._embed_media = result[ 'embed_media' ]
            self._thumb_pixmaps = {}
            self._thumbs_in_flight = set()
            self._embed_pixmaps = {}
            self._embed_in_flight = set()

            self._RenderViewDocument()

            self._QueueThumbnailLoads()

            self._QueueEmbedThumbnailLoads()

        job = ClientGUIAsync.AsyncQtJob( self, work_callable, publish_callable )

        job.start()


    def _QueueThumbnailLoads( self ):
        """Kick off one async job per recent file's thumbnail."""

        self._QueueThumbnailJobsFor(
            self._view_browser,
            (
                ( index, self._ThumbResourceName( index ), media_result )
                for ( index, media_result ) in enumerate( self._recent_media_results )
            ),
            self._thumb_pixmaps,
            self._thumbs_in_flight
        )


    def _QueueEmbedThumbnailLoads( self ):
        """Kick off one async job per resolved body-embed thumbnail."""

        self._QueueThumbnailJobsFor(
            self._view_browser,
            (
                ( ref.index, TagWikiViewBlocks.BuildEmbedImageName( ref.index ), self._embed_media[ ref.index ] )
                for ref in self._body_embeds
                if self._embed_media.get( ref.index ) is not None
            ),
            self._embed_pixmaps,
            self._embed_in_flight
        )


    def _QueueThumbnailJobsFor( self, browser, jobs, pixmaps, in_flight ):
        """The shared per-thumbnail async load.

        `jobs` yields ( key, resource_name, media_result ); `pixmaps` /
        `in_flight` are the caller's per-group bookkeeping dicts (keyed
        by the same key). Every pixmap is padded into a transparent
        96x96 square so the box reserved in the document never distorts
        or reflows on arrival.
        """

        for ( key, resource_name, media_result ) in jobs:

            if key in pixmaps or key in in_flight:

                continue

            in_flight.add( key )

            generation = self._tag_system_generation

            def work_callable( media_result = media_result ):

                thumbnail_hydrus_bmp = CG.client_controller.thumbnails_cache.GetThumbnail( media_result )

                return thumbnail_hydrus_bmp

            def publish_callable( thumbnail_hydrus_bmp, key = key, resource_name = resource_name, browser = browser, generation = generation ):

                if generation != self._tag_system_generation:

                    return

                in_flight.discard( key )

                try:

                    pixmap = thumbnail_hydrus_bmp.GetQtPixmap()

                    scaled = pixmap.scaled( THUMB_DISPLAY_SIZE, THUMB_DISPLAY_SIZE, QC.Qt.AspectRatioMode.KeepAspectRatio, QC.Qt.TransformationMode.SmoothTransformation )

                    square = QG.QPixmap( THUMB_DISPLAY_SIZE, THUMB_DISPLAY_SIZE )

                    square.fill( QC.Qt.GlobalColor.transparent )

                    painter = QG.QPainter( square )

                    painter.drawPixmap( ( THUMB_DISPLAY_SIZE - scaled.width() ) // 2, ( THUMB_DISPLAY_SIZE - scaled.height() ) // 2, scaled )

                    painter.end()


                except Exception:

                    return

                pixmaps[ key ] = square

                browser.document().addResource( QG.QTextDocument.ResourceType.ImageResource, QC.QUrl( resource_name ), square )

                # the layout already reserved the box, a repaint is enough

                viewport = browser.viewport()

                if viewport is not None:

                    viewport.update()

            job = ClientGUIAsync.AsyncQtJob( self, work_callable, publish_callable )

            job.start()


    # --- events ---

    def _DomainChanged( self, index ):

        service_key = self._domain_choice.currentData()

        if service_key is None:

            return

        self._current_service_key = service_key

        # switching the binding reloads that domain's page (unsaved edit
        # fields are replaced -- wiki pages are small, write as you go)
        # and re-reads the tag-system blocks for the new domain

        page = self._GetCurrentPage()

        self._PrepareBodyEmbeds( page )
        self._RenderViewDocument()
        self._QueueTagSystemInfoFetch()

        self._title_input.setText( page.title if page is not None else '' )
        self._other_names_input.setText( ', '.join( page.other_names ) if page is not None else '' )
        self._body_input.setPlainText( page.body if page is not None else '' )

        self._delete_button.setEnabled( page is not None )


    def _TabChanged( self, index ):

        if index == TAB_PREVIEW:

            self._RenderPreview()


    def _TagWikiChanged( self, tag ):

        if not self.isVisible():

            return

        if tag is not None and self._tag and tag != self._tag:

            return

        self._Reload()


    def _AnchorClicked( self, url ):
        """Route the custom link schemes used inside the view document."""

        href = url.toString()

        tag = TagWikiViewBlocks.DecodeTagHref( href )

        if tag:

            from hx.ui import HXUIActions

            HXUIActions.LaunchTagWikiPage( self, tag, tag_service_key = self._current_service_key )

            return

        file_index = TagWikiViewBlocks.ParseFileHref( href )

        if file_index is not None:

            media_results = self._recent_media_results or []

            if 0 <= file_index < len( media_results ):

                self._OpenFileSearchPage( initial_hashes = ( media_results[ file_index ].GetHash(), ) )

            return

        embed_index = TagWikiViewBlocks.ParseEmbedHref( href )

        if embed_index is not None:

            media_result = self._embed_media.get( embed_index )

            if media_result is not None:

                self._OpenFileSearchPage( initial_hashes = ( media_result.GetHash(), ) )

            return

        if TagWikiViewBlocks.IsSearchHref( href ):

            self._OpenFileSearchPage()

            return

        if href.startswith( 'http://' ) or href.startswith( 'https://' ):

            from hydrus.client.gui.executables import ClientGUIExecutableActions

            ClientGUIExecutableActions.OpenExternallyURLDefault( self, href )


    # --- actions ---

    def _OpenFileSearchPage( self, initial_hashes = None ):
        """Open a new search page for this tag (same tag domain)."""

        try:

            predicates = [ ClientSearchPredicate.Predicate( ClientSearchPredicate.PREDICATE_TYPE_TAG, value = self._tag, inclusive = True ) ]

            location_context = ClientLocation.LocationContext.STATICCreateSimple( CC.COMBINED_LOCAL_FILE_DOMAINS_SERVICE_KEY )

            tag_context = ClientSearchTagContext.TagContext( service_key = self._current_service_key )

            file_search_context = ClientSearchFileSearchContext.FileSearchContext(
                location_context = location_context,
                tag_context = tag_context,
                predicates = predicates
            )

            gui = CG.client_controller.gui

            if gui is not None and hasattr( gui, 'NewPageQueryFileSearchContext' ):

                gui.NewPageQueryFileSearchContext( file_search_context, initial_hashes = initial_hashes, page_name = 'tag wiki' )

            else:

                CG.client_controller.pub( 'new_page_query', location_context, initial_predicates = predicates, initial_hashes = initial_hashes )

        except Exception as e:

            ClientGUIDialogsMessage.ShowCritical( self, 'search failed', f'Could not open the search page: {e}' )


    def _SwitchToEdit( self ):

        self._tabs.setCurrentIndex( TAB_EDIT )

        ClientGUIFunctions.SetFocusLater( self._title_input )


    def _RenderPreview( self ):

        title = self._title_input.text().strip() or ( self._tag or 'the tag' )
        other_names = self._other_names_input.text().strip()
        body = self._body_input.toPlainText()

        header_bits = [ f'# {title}' ]

        if other_names:

            header_bits.append( f'*other names: {other_names}*' )

        # the preview renders the same prepared markdown as the view
        # tab (so [[tag]] links are live and clickable) but shows file
        # embeds as small chips -- resolving thumbnails would race the
        # per-keystroke preview re-render

        ( prepared_body, unused_embeds ) = TagWikiViewBlocks.PrepareBodyMarkdown(
            body,
            lambda ref: ref.GetPlaceholderMarkup()
        )

        markdown = '\n\n'.join( header_bits ) + '\n\n---\n\n' + ( prepared_body if body.strip() else '*the body is empty*' )

        self._preview_browser.setMarkdown( markdown )


    def _ShowMarkdownHelp( self ):

        from hx.ui import HXTexts
        from hx.ui import HXUIActions

        HXUIActions.ShowTextDialog( self, 'tagwiki markdown help', 'hx_show_text_dialog', HXTexts.TAGWIKI_MARKDOWN_HELP )


    def _GetCurrentTagForSave( self ) -> str:

        if self._creating:

            tag = TagWikiTypes.CleanAndValidateTag( self._tag_input.text() )

        else:

            tag = TagWikiTypes.CleanAndValidateTag( self._tag )

        return tag


    def _SaveClicked( self ):

        service_key = self._current_service_key

        if service_key is None:

            ClientGUIDialogsMessage.ShowWarning( self, 'No tag domain selected!' )

            return

        try:

            tag = self._GetCurrentTagForSave()

            title = TagWikiTypes.ValidateTitle( self._title_input.text() )
            other_names = TagWikiTypes.ParseOtherNamesText( self._other_names_input.text() )
            body = TagWikiTypes.ValidateBody( self._body_input.toPlainText() )

        except TagWikiTypes.TagWikiError as e:

            ClientGUIDialogsMessage.ShowWarning( self, f'Cannot save the page: {e}' )

            return

        # saving a creating dialog fixes the tag from now on

        if self._creating:

            self._tag = tag
            self._creating = False

            if self._tag_label is None and self._tag_input is not None:

                self._tag_label = ClientGUICommon.BetterStaticText( self, self._tag )

                self._binding_grid.replaceWidget( self._tag_input, self._tag_label )

                self._tag_input.deleteLater()
                self._tag_input = None

        def callback( page, error ):

            if error is not None:

                CG.client_controller.CallAfterQtSafe(
                    self,
                    ClientGUIDialogsMessage.ShowCritical,
                    self,
                    'save failed',
                    str( error )
                )

            else:

                CG.client_controller.CallAfterQtSafe( self, self._SaveFinished )

        self._save_button.setEnabled( False )

        return self._tagwiki.SetPage( tag, service_key, title, body, other_names, callback = callback )


    def _SaveFinished( self ):

        self._save_button.setEnabled( True )

        self._Reload()

        self._tabs.setCurrentIndex( TAB_VIEW )


    def _DeleteClicked( self ):

        if self._creating or self._current_service_key is None:

            return

        tag = self._tag
        service_key = self._current_service_key
        domain_name = self._GetDomainName( service_key )

        result = ClientGUIDialogsQuick.GetYesNo(
            self,
            f"Delete the wiki page for '{tag}' from '{domain_name}'?\nOther tag domains are not touched.",
            yes_label = 'delete',
            no_label = 'forget it'
        )

        if result != QW.QDialog.DialogCode.Accepted:

            return

        def callback( num_deleted, error ):

            if error is not None:

                CG.client_controller.CallAfterQtSafe(
                    self,
                    ClientGUIDialogsMessage.ShowCritical,
                    self,
                    'delete failed',
                    str( error )
                )

            else:

                CG.client_controller.CallAfterQtSafe( self, self._DeleteFinished )

        return self._tagwiki.DeletePages( [ ( tag, service_key ) ], callback = callback )


    def _DeleteFinished( self ):

        self._Reload()
