# Hydrus Extended — WTFPL

"""The global TagWiki browser dialog.

Left: every wiki page for the selected local tag domain (or all
domains), filterable by substring over tag / title / other names / body,
shown either as a flat list (one row per page) or as a namespace tree
(grouping nodes per namespace segment, dotted sub-namespaces nested:
``ns.subns:x`` hangs under ``ns`` -> ``subns`` -> ``x``) -- a radio box
switches the two presentations and remembers the choice.
Right: the selected page rendered as markdown, file embeds included
(0.7.0): ``![[id:...]]`` / ``![[sha256:...]]`` / ``![[kvmeta:...]]``
tokens resolve and load their thumbnails exactly like in the page
dialog, tag links open the page dialog, embeds open the file.
Buttons: create, open, delete, copy key names, export/import JSON, and
purge pages whose tag domain no longer exists.
"""

import json

from qtpy import QtCore as QC
from qtpy import QtGui as QG
from qtpy import QtWidgets as QW

from hydrus.core import HydrusConstants as HC
from hydrus.client import ClientConstants as CC
from hydrus.client import ClientGlobals as CG
from hydrus.client import ClientLocation
from hydrus.client.gui import ClientGUIDialogsFiles
from hydrus.client.gui import ClientGUIDialogsMessage
from hydrus.client.gui import ClientGUIDialogsQuick
from hydrus.client.gui import ClientGUIFunctions
from hydrus.client.gui import QtPorting as QP
from hydrus.client.gui.panels import ClientGUIScrolledPanels
from hydrus.client.gui.widgets import ClientGUICommon
from hydrus.client.search import ClientSearchFileSearchContext

from hx import HXBootstrap
from hx.services.tagwiki import TagWikiViewBlocks
from hx.ui import HXTagTree
from hx.ui import HXTagWikiEmbeds
from hx.ui import HXUISettings

TREE_ROLE_PAGE_INDEX = QC.Qt.ItemDataRole.UserRole

# the two presentations of the page list, switchable in the dialog and
# remembered as a ui setting

LIST_MODE_FLAT = 'flat'
LIST_MODE_TREE = 'tree'
LIST_MODE_SETTING = 'tagwiki_list_mode_v1'


def _GetLocalTagDomainRows() -> list:
    """[ ( service_key(bytes), service_name(str) ) ] for every local tag
    domain (in v698: every local tag service)."""

    services = CG.client_controller.services_manager.GetServices( ( HC.LOCAL_TAG, ) )

    return [ ( service.GetServiceKey(), service.GetName() ) for service in services ]


class TagWikiBrowserPanel( ClientGUIScrolledPanels.ResizingScrolledPanel ):

    def __init__( self, parent, tagwiki_service ):

        super().__init__( parent )

        self._tagwiki = tagwiki_service

        # ( service_key or None, name ) rows of the domain combo
        # (None = 'all domains')

        self._domain_rows: list = []
        self._pages: list = []  # TagWikiPage rows currently listed
        self._selected_page = None

        self._domain_stats: dict = {}
        self._first_refresh = True

        # --- preview-panel embed state (0.7.0), cached by the embed's
        # spec text so re-selecting a page (or the same token in another
        # page) reuses the lookups ---

        self._preview_embeds: list = []
        self._preview_media_cache: dict = {}  # ref raw -> MediaResult | None
        self._preview_pixmaps: dict = {}  # ref raw -> QG.QPixmap
        self._preview_thumb_in_flight: set = set()
        self._preview_resolving = False
        self._preview_generation = 0

        manager = HXBootstrap.GetManager()
        manager.AddServiceListener( 'tagwiki', self._TagWikiChanged )

        #

        self._info_label = ClientGUICommon.BetterStaticText( self, '' )
        self._info_label.setWordWrap( True )

        self._domain_choice = ClientGUICommon.BetterChoice( self )
        self._domain_choice.currentIndexChanged.connect( self._DomainChanged )
        self._domain_choice.setMinimumWidth( ClientGUIFunctions.ConvertTextToPixelWidth( self._domain_choice, 24 ) )

        self._filter = QW.QLineEdit( self )
        self._filter.setPlaceholderText( 'filter pages (tag, title, other names, body)' )
        self._filter.textChanged.connect( self._PopulateList )

        self._refresh_button = ClientGUICommon.BetterButton( self, 'refresh', self._RefreshData )

        self._list_mode = self._GetSavedListMode()

        self._list_mode_radio = ClientGUICommon.BetterRadioBox(
            self,
            [
                ( 'flat list', LIST_MODE_FLAT, 'One row per page: the full tag, its title and last-modified time.' ),
                ( 'tree by namespace', LIST_MODE_TREE, 'Group the pages by namespace, dotted sub-namespaces nested: ns.subns:x hangs under ns -> subns -> x.' ),
            ]
        )

        self._list_mode_radio.radioBoxChanged.connect( self._ListModeChanged )

        self._list_mode_radio.SetValue( self._list_mode )

        self._tree = QW.QTreeWidget( self )
        self._tree.setColumnCount( 3 )
        self._tree.setHeaderLabels( [ 'tag', 'title', 'modified' ] )
        self._tree.setRootIsDecorated( self._list_mode == LIST_MODE_TREE )
        self._tree.setSelectionMode( QW.QAbstractItemView.SelectionMode.ExtendedSelection )
        self._tree.itemSelectionChanged.connect( self._SelectionChanged )
        self._tree.itemDoubleClicked.connect( self._DoubleClicked )

        # small minimums: both panes scroll in both directions, so the
        # dialog's minimum must only keep them recognizable -- a large
        # one (the 48x20 / 56x20 chars this used to be) overflows small
        # screens and puts scrollbars on the dialog itself (0.7.0 fix)

        ( min_width, min_height ) = ClientGUIFunctions.ConvertTextToPixels( self._tree, ( 24, 4 ) )

        self._tree.setMinimumSize( min_width, min_height )

        # 0.8.0: remembered column widths (per-key ui settings rows)

        HXUISettings.RestoreColumnWidths( self._tree, 'tagwiki_browser_column_widths_v1' )

        self._view_header = ClientGUICommon.BetterStaticText( self, '' )
        self._view_header.setWordWrap( True )

        # the filled-in header (tag / other names / domain + modified) is
        # three lines tall, and that growth-on-selection used to push the
        # dialog over its own minimum and raise scrollbars -- reserve the
        # room up front so the minimum never changes (0.7.0 fix)

        self._view_header.setMinimumHeight( ClientGUIFunctions.ConvertTextToPixelHeight( self._view_header, 3 ) )

        self._view_browser = QW.QTextBrowser( self )
        self._view_browser.setOpenExternalLinks( False )
        self._view_browser.setOpenLinks( False )
        self._view_browser.setReadOnly( True )
        self._view_browser.anchorClicked.connect( self._PreviewAnchorClicked )

        ( min_width, min_height ) = ClientGUIFunctions.ConvertTextToPixels( self._view_browser, ( 28, 4 ) )

        self._view_browser.setMinimumSize( min_width, min_height )

        self._new_button = ClientGUICommon.BetterButton( self, 'new page', self._NewPage )
        self._open_button = ClientGUICommon.BetterButton( self, 'open page', self._OpenSelected )
        self._delete_button = ClientGUICommon.BetterButton( self, 'delete selected', self._DeleteSelected )
        self._export_button = ClientGUICommon.BetterButton( self, 'export json', self._Export )
        self._import_button = ClientGUICommon.BetterButton( self, 'import json', self._Import )
        self._purge_button = ClientGUICommon.BetterButton( self, 'purge orphaned pages', self._PurgeOrphans )

        #

        top_row = QP.HBoxLayout()

        QP.AddToLayout( top_row, ClientGUICommon.BetterStaticText( self, 'tag domain' ), CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( top_row, self._domain_choice, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( top_row, self._filter, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( top_row, self._refresh_button, CC.FLAGS_CENTER_PERPENDICULAR )

        list_box = ClientGUICommon.StaticBox( self, 'pages' )

        list_col = QP.VBoxLayout()

        QP.AddToLayout( list_col, self._list_mode_radio, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( list_col, self._tree, CC.FLAGS_EXPAND_BOTH_WAYS )

        list_box.Add( list_col, CC.FLAGS_EXPAND_BOTH_WAYS )

        view_box = ClientGUICommon.StaticBox( self, 'preview' )

        view_col = QP.VBoxLayout()

        QP.AddToLayout( view_col, self._view_header, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( view_col, self._view_browser, CC.FLAGS_EXPAND_BOTH_WAYS )

        view_box.Add( view_col, CC.FLAGS_EXPAND_BOTH_WAYS )

        button_row_1 = QP.HBoxLayout()

        QP.AddToLayout( button_row_1, self._new_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( button_row_1, self._open_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( button_row_1, self._delete_button, CC.FLAGS_CENTER_PERPENDICULAR )

        button_row_2 = QP.HBoxLayout()

        QP.AddToLayout( button_row_2, self._export_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( button_row_2, self._import_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( button_row_2, self._purge_button, CC.FLAGS_CENTER_PERPENDICULAR )

        self._stats_label = ClientGUICommon.BetterStaticText( self, '' )
        self._stats_label.setWordWrap( True )

        #

        vbox = QP.VBoxLayout()

        QP.AddToLayout( vbox, self._info_label, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( vbox, top_row, CC.FLAGS_EXPAND_PERPENDICULAR )

        hbox = QP.HBoxLayout()

        QP.AddToLayout( hbox, list_box, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( hbox, view_box, CC.FLAGS_EXPAND_BOTH_WAYS )

        QP.AddToLayout( vbox, hbox, CC.FLAGS_EXPAND_SIZER_BOTH_WAYS )

        QP.AddToLayout( vbox, button_row_1, CC.FLAGS_ON_RIGHT )
        QP.AddToLayout( vbox, button_row_2, CC.FLAGS_ON_RIGHT )
        QP.AddToLayout( vbox, self._stats_label, CC.FLAGS_EXPAND_PERPENDICULAR )

        self.widget().setLayout( vbox )

        #

        self._RefreshData()


    def CleanBeforeDestroy( self ):

        manager = HXBootstrap.GetManager()

        if manager is not None:

            manager.RemoveServiceListener( 'tagwiki', self._TagWikiChanged )

        # 0.8.0: the column widths the user leaves are remembered

        updates = {}

        HXUISettings.SaveColumnWidths( self._tree, 'tagwiki_browser_column_widths_v1', updates )

        HXUISettings.UpdateUISettings( updates )

        # cancel any in-flight preview lookups

        self._preview_generation += 1


    # --- data ---

    def _GetSelectedServiceKey( self ):
        """None means 'all domains'."""

        return self._domain_choice.currentData()


    def _RefreshData( self ):

        self._domain_rows = _GetLocalTagDomainRows()

        try:

            self._domain_stats = self._tagwiki.GetDomainStats()

        except Exception:

            self._domain_stats = {}

        # (re)build the domain combo, keeping the current selection

        previous_key = self._GetSelectedServiceKey()

        self._domain_choice.blockSignals( True )

        self._domain_choice.clear()

        num_all = sum( self._domain_stats.values() )

        self._domain_choice.addItem( f'all domains ({num_all})', None )

        default_key = None

        for ( service_key, name ) in self._domain_rows:

            count = self._domain_stats.get( service_key, 0 )

            self._domain_choice.addItem( f'{name} ({count})', service_key )

            if default_key is None:

                default_key = service_key

        self._domain_choice.blockSignals( False )

        select_key = previous_key

        if self._first_refresh and previous_key is None:

            # first open: default to the first local tag domain ('my tags')

            select_key = default_key

        self._first_refresh = False

        index = self._domain_choice.findData( select_key )

        if index == -1:

            index = 0

        self._domain_choice.setCurrentIndex( index )

        stats = self._tagwiki.GetStats()

        self._info_label.setText(
            'tagwiki 0.2.0 -- e621-style wiki pages for tags, bound to your local tag domains. '
            'right-click any tag in the client and choose "tag wiki" to open its page.'
        )

        self._stats_label.setText(
            '{} page(s) across {} tag domain(s), {} distinct tag(s). '
            'note: *.ext-service.db files are not part of hydrus\' own backups; export json or back them up yourself.'.format(
                stats[ 'num_pages' ], stats[ 'num_domains' ], stats[ 'num_tags' ]
            )
        )

        self._QueryPages()


    def _QueryPages( self ):

        service_key = self._GetSelectedServiceKey()

        try:

            self._pages = self._tagwiki.SearchPages( service_key )

        except Exception as e:

            self._pages = []

            ClientGUIDialogsMessage.ShowWarning( self, f'Could not load the wiki pages: {e}' )

        self._PopulateList()


    def _PopulateList( self ):

        filter_text = self._filter.text().strip().lower()

        self._tree.clear()

        if self._list_mode == LIST_MODE_TREE:

            self._PopulateTreeList( filter_text )

        else:

            self._PopulateFlatList( filter_text )

        self._selected_page = None

        # a fresh list kills the old preview: drop in-flight state, show
        # the placeholder and let the generation counter drop stragglers

        self._preview_generation += 1

        self._preview_resolving = False

        self._view_header.setText( '' )

        self._view_browser.setMarkdown( '*select a page to preview it here*' )


    def _PageMatchesFilter( self, page, filter_text: str ) -> bool:

        if not filter_text:

            return True

        haystack_parts = [ page.tag, page.title, ' '.join( page.other_names ), page.body ]

        haystack = '\n'.join( haystack_parts ).lower()

        return filter_text in haystack


    def _PrettyModified( self, page ) -> str:

        try:

            from hydrus.core import HydrusTime

            return HydrusTime.TimestampToPrettyTime( page.modified )

        except Exception:

            return str( page.modified )


    def _PopulateFlatList( self, filter_text: str ):

        self._tree.setRootIsDecorated( False )

        for ( index, page ) in enumerate( self._pages ):

            if not self._PageMatchesFilter( page, filter_text ):

                continue

            item = QW.QTreeWidgetItem( [ page.tag, page.title, self._PrettyModified( page ) ] )

            item.setData( 0, TREE_ROLE_PAGE_INDEX, index )

            tooltip = f'{page.tag}\n{page.title}' if page.title else page.tag

            item.setToolTip( 0, ClientGUIFunctions.WrapToolTip( tooltip ) )

            self._tree.addTopLevelItem( item )


    def _PopulateTreeList( self, filter_text: str ):

        self._tree.setRootIsDecorated( True )

        # the same tag can have pages on several tag domains (in the 'all
        # domains' view) -- one tree leaf per tag, every page index on it

        page_indexes_for_tag: dict = {}

        for ( index, page ) in enumerate( self._pages ):

            if not self._PageMatchesFilter( page, filter_text ):

                continue

            page_indexes_for_tag.setdefault( page.tag, [] ).append( index )

        roots = HXTagTree.BuildTagTree( page_indexes_for_tag.keys() )

        self._AddTreeNodes( self._tree.invisibleRootItem(), roots, page_indexes_for_tag )

        # expand the top level (the namespace roots); deeper levels stay
        # collapsed, so big dotted namespaces stay browsable

        for index in range( self._tree.topLevelItemCount() ):

            self._tree.topLevelItem( index ).setExpanded( True )


    def _AddTreeNodes( self, parent_item, nodes, page_indexes_for_tag: dict ) -> None:

        for node in nodes:

            if node.tag is not None:

                indexes = page_indexes_for_tag.get( node.tag, [] )

                page = self._pages[ indexes[ 0 ] ] if indexes else None

                columns = [
                    node.label,
                    page.title if page is not None else '',
                    self._PrettyModified( page ) if page is not None else ''
                ]

                item = QW.QTreeWidgetItem( columns )

                # one page -> its index; several domains -> all of them

                payload = indexes[ 0 ] if len( indexes ) == 1 else list( indexes )

                item.setData( 0, TREE_ROLE_PAGE_INDEX, payload )

                tooltip_lines = [ node.tag ]

                if page is not None and page.title:

                    tooltip_lines.append( page.title )

                if len( indexes ) > 1:

                    tooltip_lines.append( f'{len( indexes )} pages for this tag (different tag domains)' )

                tooltip = '\n'.join( tooltip_lines )

            else:

                item = QW.QTreeWidgetItem( [ node.label, '', '' ] )

                tooltip = node.path

            item.setToolTip( 0, ClientGUIFunctions.WrapToolTip( tooltip ) )

            if node.children:

                self._AddTreeNodes( item, node.children, page_indexes_for_tag )

            parent_item.addChild( item )


    def _ListModeChanged( self ):

        mode = self._list_mode_radio.GetValue()

        if mode not in ( LIST_MODE_FLAT, LIST_MODE_TREE ) or mode == self._list_mode:

            return

        self._list_mode = mode

        try:

            HXUISettings.SetUISetting( LIST_MODE_SETTING, mode )

        except Exception:

            pass # a settings write must never break the dialog

        self._PopulateList()


    def _GetSavedListMode( self ) -> str:

        try:

            saved = HXUISettings.GetUISetting( LIST_MODE_SETTING, LIST_MODE_FLAT )

            if saved in ( LIST_MODE_FLAT, LIST_MODE_TREE ):

                return saved

        except Exception:

            pass

        return LIST_MODE_FLAT


    def _GetSelectedPages( self ) -> list:

        pages = []

        seen_indexes = set()

        for item in self._tree.selectedItems():

            raw = item.data( 0, TREE_ROLE_PAGE_INDEX )

            if raw is None:

                continue # a grouping node in tree mode

            # flat mode stores one index; tree mode a tag's whole index
            # list (the same tag can have pages on several domains)

            indexes = raw if isinstance( raw, list ) else [ raw ]

            for index in indexes:

                if isinstance( index, int ) and 0 <= index < len( self._pages ) and index not in seen_indexes:

                    seen_indexes.add( index )

                    pages.append( self._pages[ index ] )

        return pages


    def _DoubleClicked( self, item, column ) -> None:

        # a double-click on a grouping node just expands it

        if item.data( 0, TREE_ROLE_PAGE_INDEX ) is None:

            return

        self._OpenSelected()


    # --- events ---

    def _DomainChanged( self, index ):

        self._QueryPages()

    def _SelectionChanged( self ):

        pages = self._GetSelectedPages()

        if not pages:

            self._selected_page = None

            return

        page = pages[ 0 ]

        self._selected_page = page

        try:

            from hydrus.core import HydrusTime

            modified = HydrusTime.TimestampToPrettyTime( page.modified )

        except Exception:

            modified = str( page.modified )

        header = page.tag

        if page.title:

            header += f' -- {page.title}'

        if page.other_names:

            header += '\nother names: ' + ', '.join( page.other_names )

        try:

            domain_name = CG.client_controller.services_manager.GetNameSafe( page.tag_service_key )

        except Exception:

            domain_name = page.tag_service_key.hex()

        header += f'\ntag domain: {domain_name}, last modified: {modified}'

        self._view_header.setText( header )

        self._RenderPagePreview( page )


    # --- the preview panel: markdown with real file embeds (0.7.0) ---

    def _RenderPagePreview( self, page ):
        """Render the selected page into the preview panel, embeds and all.

        Same pipeline as the page dialog: reserved image boxes now, an
        async resolve pass for the body's embed tokens right after,
        'file not found' chips for refs that resolve to nothing, then
        the thumbnails. Lookups and pixmaps are cached by the embed's
        spec text, so flipping through pages reuses everything it can.
        """

        self._preview_generation += 1

        generation = self._preview_generation

        body = page.body if page is not None else ''

        if not body.strip():

            self._preview_embeds = []

            self._view_browser.setMarkdown( '*this page has no body yet*' )

            return

        def render_embed( ref ):

            if ref.raw in self._preview_media_cache and self._preview_media_cache[ ref.raw ] is None:

                return ref.GetPlaceholderMarkup( 'file not found' )

            return ref.GetImageMarkup()

        ( prepared_body, self._preview_embeds ) = TagWikiViewBlocks.PrepareBodyMarkdown( body, render_embed )

        self._view_browser.setMarkdown( prepared_body )

        # the fresh document needs its resources back (and its embed
        # boxes + anchors), exactly like the page dialog's documents

        document = self._view_browser.document()

        for ref in self._preview_embeds:

            pixmap = self._preview_pixmaps.get( ref.raw )

            if pixmap is not None:

                document.addResource( QG.QTextDocument.ResourceType.ImageResource, QC.QUrl( TagWikiViewBlocks.BuildEmbedImageName( ref.index ) ), pixmap )

        HXTagWikiEmbeds.StyleEmbedImages( document )

        self._QueuePreviewEmbedResolve( generation )

        self._QueuePreviewThumbnailLoads( generation )


    def _QueuePreviewEmbedResolve( self, generation ):
        """Async: resolve the preview body's still-unknown embed refs."""

        unresolved = [ ref for ref in self._preview_embeds if ref.raw not in self._preview_media_cache ]

        if not unresolved or self._preview_resolving:

            return

        self._preview_resolving = True

        def work_callable():

            return HXTagWikiEmbeds.ResolveRefsToMedia( unresolved )

        def publish_callable( embed_media ):

            if generation != self._preview_generation:

                return # another page was selected (or the dialog closed)

            self._preview_resolving = False

            for ref in unresolved:

                self._preview_media_cache[ ref.raw ] = embed_media.get( ref.index )

            # re-render: 'file not found' chips appear for dead refs,
            # resolved refs keep their boxes and now load thumbnails

            self._RenderPagePreview( self._selected_page )

        from hydrus.client.gui import ClientGUIAsync

        job = ClientGUIAsync.AsyncQtJob( self, work_callable, publish_callable )

        job.start()


    def _QueuePreviewThumbnailLoads( self, generation ):
        """Async: one thumbnail job per resolved preview embed."""

        jobs = (
            ( ref.raw, TagWikiViewBlocks.BuildEmbedImageName( ref.index ), self._preview_media_cache[ ref.raw ] )
            for ref in self._preview_embeds
            if self._preview_media_cache.get( ref.raw ) is not None
        )

        HXTagWikiEmbeds.QueueThumbnailLoads(
            self,
            self._view_browser,
            jobs,
            self._preview_pixmaps,
            self._preview_thumb_in_flight,
            lambda: generation == self._preview_generation
        )


    def _PreviewAnchorClicked( self, url ):
        """Route the links of the preview document: tag links open the
        page dialog, embeds open the file in a new search page, web
        links open externally."""

        href = url.toString()

        tag = TagWikiViewBlocks.DecodeTagHref( href )

        if tag:

            self._OpenPageDialog( tag )

            return

        embed_index = TagWikiViewBlocks.ParseEmbedHref( href )

        if embed_index is not None:

            for ref in self._preview_embeds:

                if ref.index == embed_index:

                    media_result = self._preview_media_cache.get( ref.raw )

                    if media_result is not None:

                        self._OpenFileSearchPage( ( media_result.GetHash(), ) )

                    return

            return

        if href.startswith( 'http://' ) or href.startswith( 'https://' ):

            from hydrus.client.gui.executables import ClientGUIExecutableActions

            ClientGUIExecutableActions.OpenExternallyURLDefault( self, href )


    def _OpenFileSearchPage( self, initial_hashes ):
        """Open a search page focused on one embedded file."""

        try:

            location_context = ClientLocation.LocationContext.STATICCreateSimple( CC.COMBINED_LOCAL_FILE_DOMAINS_SERVICE_KEY )

            file_search_context = ClientSearchFileSearchContext.FileSearchContext( location_context = location_context )

            gui = CG.client_controller.gui

            if gui is not None and hasattr( gui, 'NewPageQueryFileSearchContext' ):

                gui.NewPageQueryFileSearchContext( file_search_context, initial_hashes = initial_hashes, page_name = 'tag wiki' )

            else:

                CG.client_controller.pub( 'new_page_query', location_context, initial_predicates = [], initial_hashes = initial_hashes )

        except Exception as e:

            ClientGUIDialogsMessage.ShowCritical( self, 'search failed', f'Could not open the search page: {e}' )

    def _TagWikiChanged( self, tag ):

        if not self.isVisible():

            return

        self._RefreshData()


    # --- actions ---

    def _OpenPageDialog( self, tag, tag_service_key = None ):

        from hx.ui import HXUIActions

        HXUIActions.LaunchTagWikiPage( self, tag, tag_service_key = tag_service_key )


    def _NewPage( self ):

        self._OpenPageDialog( '', None )

    def _OpenSelected( self ):

        pages = self._GetSelectedPages()

        if not pages:

            return

        page = pages[ 0 ]

        self._OpenPageDialog( page.tag, tag_service_key = page.tag_service_key )

    def _DeleteSelected( self ):

        pages = self._GetSelectedPages()

        if not pages:

            return

        message = f'Delete these {len( pages )} wiki page(s)?'

        if len( pages ) <= 12:

            message += '\n\n' + ', '.join( page.tag for page in pages[ : 12 ] )

        result = ClientGUIDialogsQuick.GetYesNo( self, message, yes_label = 'delete', no_label = 'forget it' )

        if result != QW.QDialog.DialogCode.Accepted:

            return

        self._tagwiki.DeletePages( [ ( page.tag, page.tag_service_key ) for page in pages ] )


    def _Export( self ):

        data = self._tagwiki.ExportAll()

        with ClientGUIDialogsFiles.FileDialog(
            self,
            'select where to export the tagwiki json',
            acceptMode = QW.QFileDialog.AcceptMode.AcceptSave,
            fileMode = QW.QFileDialog.FileMode.AnyFile,
            default_filename = 'tagwiki_export.json',
            wildcard = 'JSON (*.json)'
        ) as dlg:

            if dlg.exec() != QW.QDialog.DialogCode.Accepted:

                return

            path = dlg.GetPath()

        if path is None:

            return

        try:

            with open( path, 'w', encoding = 'utf-8' ) as f:

                json.dump( data, f, ensure_ascii = False, indent = 1, sort_keys = True )

        except Exception as e:

            ClientGUIDialogsMessage.ShowCritical( self, 'export failed', f'Could not write the file: {e}' )

            return

        num_pages = len( data.get( 'pages', [] ) )

        ClientGUIDialogsMessage.ShowInformation( self, f'Exported {num_pages} wiki page(s) to:\n{path}' )


    def _Import( self ):

        with ClientGUIDialogsFiles.FileDialog(
            self,
            'select the tagwiki json to import',
            wildcard = 'JSON (*.json)'
        ) as dlg:

            if dlg.exec() != QW.QDialog.DialogCode.Accepted:

                return

            path = dlg.GetPath()

        if path is None:

            return

        try:

            with open( path, 'r', encoding = 'utf-8' ) as f:

                data = json.load( f )

        except Exception as e:

            ClientGUIDialogsMessage.ShowCritical( self, 'import failed', f'Could not read the file: {e}' )

            return

        if not isinstance( data, dict ) or 'pages' not in data:

            ClientGUIDialogsMessage.ShowWarning( self, 'This file does not look like a tagwiki export json.' )

            return

        num_pages = len( data.get( 'pages', [] ) )

        result = ClientGUIDialogsQuick.GetYesNo(
            self,
            f'Import {num_pages} tagwiki page(s)? Existing pages for the same tag + tag domain are overwritten.',
            yes_label = 'import',
            no_label = 'forget it'
        )

        if result != QW.QDialog.DialogCode.Accepted:

            return

        def callback( import_result, error ):

            if error is not None:

                CG.client_controller.CallAfterQtSafe(
                    self,
                    ClientGUIDialogsMessage.ShowCritical,
                    self,
                    'import failed',
                    str( error )
                )

            else:

                CG.client_controller.CallAfterQtSafe(
                    self,
                    ClientGUIDialogsMessage.ShowInformation,
                    self,
                    'Imported {} page(s), {} bad row(s) skipped.'.format(
                        import_result.get( 'imported_pages', 0 ),
                        import_result.get( 'skipped_rows', 0 )
                    )
                )

        self._tagwiki.ImportData( data, callback = callback )


    def _PurgeOrphans( self ):

        existing_service_keys = { service_key for ( service_key, name ) in _GetLocalTagDomainRows() }

        result = ClientGUIDialogsQuick.GetYesNo(
            self,
            'Delete wiki pages bound to tag domains that no longer exist?\n\n'
            'This checks every stored tag domain key against the current local tag services (see services > manage services).',
            yes_label = 'purge',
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
                    'purge failed',
                    str( error )
                )

            else:

                CG.client_controller.CallAfterQtSafe(
                    self,
                    ClientGUIDialogsMessage.ShowInformation,
                    self,
                    f'Purged {num_deleted} orphaned page(s).'
                )

        self._tagwiki.PurgeOrphanPages( existing_service_keys, callback = callback )
