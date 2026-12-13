# Hydrus Extended — WTFPL

"""The global TagWiki browser dialog.

Left: every wiki page for the selected local tag domain (or all
domains), filterable by substring over tag / title / other names / body.
Right: the selected page rendered as markdown.
Buttons: create, open, delete, export/import JSON, and purge pages whose
tag domain no longer exists.
"""

import json

from qtpy import QtCore as QC
from qtpy import QtWidgets as QW

from hydrus.core import HydrusConstants as HC
from hydrus.client import ClientConstants as CC
from hydrus.client import ClientGlobals as CG
from hydrus.client.gui import ClientGUIDialogsFiles
from hydrus.client.gui import ClientGUIDialogsMessage
from hydrus.client.gui import ClientGUIDialogsQuick
from hydrus.client.gui import ClientGUIFunctions
from hydrus.client.gui import QtPorting as QP
from hydrus.client.gui.panels import ClientGUIScrolledPanels
from hydrus.client.gui.widgets import ClientGUICommon

from hx import HXBootstrap

TREE_ROLE_PAGE_INDEX = QC.Qt.ItemDataRole.UserRole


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

        self._tree = QW.QTreeWidget( self )
        self._tree.setColumnCount( 3 )
        self._tree.setHeaderLabels( [ 'tag', 'title', 'modified' ] )
        self._tree.setRootIsDecorated( False )
        self._tree.setSelectionMode( QW.QAbstractItemView.SelectionMode.ExtendedSelection )
        self._tree.itemSelectionChanged.connect( self._SelectionChanged )
        self._tree.itemDoubleClicked.connect( lambda item, column: self._OpenSelected() )

        ( min_width, min_height ) = ClientGUIFunctions.ConvertTextToPixels( self._tree, ( 48, 20 ) )

        self._tree.setMinimumSize( min_width, min_height )

        self._view_header = ClientGUICommon.BetterStaticText( self, '' )
        self._view_header.setWordWrap( True )

        self._view_browser = QW.QTextBrowser( self )
        self._view_browser.setOpenExternalLinks( True )
        self._view_browser.setReadOnly( True )

        ( min_width, min_height ) = ClientGUIFunctions.ConvertTextToPixels( self._view_browser, ( 56, 20 ) )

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

        for ( index, page ) in enumerate( self._pages ):

            haystack_parts = [ page.tag, page.title, ' '.join( page.other_names ), page.body ]

            if filter_text:

                haystack = '\n'.join( haystack_parts ).lower()

                if filter_text not in haystack:

                    continue

            try:

                from hydrus.core import HydrusTime

                modified = HydrusTime.TimestampToPrettyTime( page.modified )

            except Exception:

                modified = str( page.modified )

            item = QW.QTreeWidgetItem( [ page.tag, page.title, modified ] )

            item.setData( 0, TREE_ROLE_PAGE_INDEX, index )

            tooltip = f'{page.tag}\n{page.title}' if page.title else page.tag

            item.setToolTip( 0, ClientGUIFunctions.WrapToolTip( tooltip ) )

            self._tree.addTopLevelItem( item )

        self._selected_page = None

        self._view_header.setText( '' )

        self._view_browser.setMarkdown( '*select a page to preview it here*' )


    def _GetSelectedPages( self ) -> list:

        pages = []

        for item in self._tree.selectedItems():

            index = item.data( 0, TREE_ROLE_PAGE_INDEX )

            if index is not None and 0 <= index < len( self._pages ):

                pages.append( self._pages[ index ] )

        return pages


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

        if page.body.strip():

            self._view_browser.setMarkdown( page.body )

        else:

            self._view_browser.setMarkdown( '*this page has no body yet*' )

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
