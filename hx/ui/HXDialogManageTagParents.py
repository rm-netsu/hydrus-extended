# Hydrus Extended — WTFPL

"""The tag parent relations editor (tree view + two-pane view).

Hydrus tag parents are (child, parent) pairs -- a child can have several
parents, so the data is a DAG. The dialog offers TWO presentations of
the same data, switchable with a radio box that remembers your choice:

* the **tree view** (0.4.0): the whole graph as one tree, laid out by
  `hx.ui.HXTagParentsTree`;
* the **two-pane view** (0.6.0): the old two-column layout -- every
  (child, parent) pair in a status/child/parent/note list, with a
  children | parents workspace underneath whose tags narrow the list to
  their whole up/down chains.

Tree view layout:

    grandparent1
        parent1
            child1
                childchild1
        parent2
        [parent1 + parent2]      <- every unique parent combination is
            child2                   its own branch node
        ~                        <- anonymous branch at the nearest common
            [child1 + child2]       ancestor of a combination's parents
                childchild2
            [childchild1 + childchild2]
                extra1

Every tag appears exactly once. Editing works in both views:

- tree view: context menu on a tag / branch, drag & drop, and the
  bottom quick-add row ('child -> parent') with multi-entry
  autocomplete and paste;
- two-pane view: 'add' cross-products the workspace children x parents,
  'delete' / the delete key detaches the selected rows, double-click
  loads a pair into the workspace, and the workspace inputs filter the
  pair list to the pertinent chains;
- import/export child-parent line pairs to/from clipboard and .txt in
  both views;
- pending / petitioned pairs are marked in the status column (a
  petitioned pair leaves the list until you re-add it, which rescinds).

The dialog is a normal manage dialog: OK commits everything through the
real hydrus content-update pipeline (identical to the old dialog),
cancel forgets.
"""

import itertools

from qtpy import QtCore as QC
from qtpy import QtGui as QG
from qtpy import QtWidgets as QW

from hydrus.core import HydrusConstants as HC
from hydrus.core import HydrusData
from hydrus.core import HydrusExceptions
from hydrus.core import HydrusLists
from hydrus.core import HydrusNumbers
from hydrus.core import HydrusTags
from hydrus.core import HydrusText

from hydrus.client import ClientConstants as CC
from hydrus.client import ClientGlobals as CG
from hydrus.client.gui import ClientGUIAsync
from hydrus.client.gui import ClientGUICore
from hydrus.client.gui import ClientGUIDialogsFiles
from hydrus.client.gui import ClientGUIDialogsMessage
from hydrus.client.gui import ClientGUIDialogsQuick
from hydrus.client.gui import ClientGUIFunctions
from hydrus.client.gui import ClientGUIMenus
from hydrus.client.gui import QtPorting as QP
from hydrus.client.gui.lists import ClientGUIListBook
from hydrus.client.gui.lists import ClientGUIListBoxes
from hydrus.client.gui.lists import ClientGUIListConstants as CGLC
from hydrus.client.gui.lists import ClientGUIListCtrl
from hydrus.client.gui.metadata import ClientGUITagActions
from hydrus.client.gui.panels import ClientGUIScrolledPanels
from hydrus.client.gui.search import ClientGUIACDropdown
from hydrus.client.gui.widgets import ClientGUICommon
from hydrus.client.gui.widgets import ClientGUIMenuButton
from hydrus.client.metadata import ClientContentUpdates
from hydrus.client.metadata import ClientTags

from hx.ui import HXTagParentsTree
from hx.ui import HXUISettings

ROLE_KIND = QC.Qt.ItemDataRole.UserRole
ROLE_TAG = ROLE_KIND + 1
ROLE_PARENTS = ROLE_KIND + 2

# past this many tags the tree starts collapsed instead of expanded
EXPAND_EVERYTHING_LIMIT = 2000

QUICK_LABEL_SHOWN = 6

# the two presentations of the same relations, switchable in the dialog

VIEW_MODE_TREE = 'tree'
VIEW_MODE_TWOPANE = 'twopane'
VIEW_MODE_SETTING = 'tagparents_view_mode_v1'


def _EventPos( event ) -> QC.QPoint:
    """QDropEvent position across Qt5/Qt6."""

    pos = event.position() if hasattr( event, 'position' ) else event.pos()

    return pos.toPoint() if hasattr( pos, 'toPoint' ) else pos


class _ParentsTreeWidget( QW.QTreeWidget ):
    """The relations tree; also lets you drag a tag onto another tag."""

    dropRequested = QC.Signal( str, object )  # dragged tag text, target item

    def __init__( self, parent ):

        super().__init__( parent )

        self.setColumnCount( 2 )
        self.setHeaderLabels( [ 'tag / branch', 'status' ] )
        self.setRootIsDecorated( True )
        self.setSelectionMode( QW.QAbstractItemView.SelectionMode.SingleSelection )
        self.setSelectionBehavior( QW.QAbstractItemView.SelectionBehavior.SelectRows )
        self.setUniformRowHeights( True )
        self.setAlternatingRowColors( True )
        self.setDragEnabled( True )
        self.setAcceptDrops( True )
        self.setDropIndicatorShown( True )
        self.setDragDropMode( QW.QAbstractItemView.DragDropMode.DragDrop )
        self.setDefaultDropAction( QC.Qt.DropAction.CopyAction )

        ( min_width, min_height ) = ClientGUIFunctions.ConvertTextToPixels( self, ( 76, 20 ) )

        self.setMinimumSize( min_width, min_height )

        ( tag_col_width, discard ) = ClientGUIFunctions.ConvertTextToPixels( self, ( 56, 20 ) )
        ( status_col_width, discard ) = ClientGUIFunctions.ConvertTextToPixels( self, ( 18, 20 ) )

        self.setColumnWidth( 0, tag_col_width )
        self.setColumnWidth( 1, status_col_width )


    def _CanDrop( self, event ) -> bool:

        if not event.mimeData().hasText():

            return False

        item = self.itemAt( _EventPos( event ) )

        return item is not None and item.data( 0, ROLE_KIND ) == HXTagParentsTree.KIND_TAG


    def startDrag( self, actions ):

        item = self.currentItem()

        if item is None or item.data( 0, ROLE_KIND ) != HXTagParentsTree.KIND_TAG:

            return

        mime = QC.QMimeData()
        mime.setText( item.data( 0, ROLE_TAG ) )

        drag = QG.QDrag( self )
        drag.setMimeData( mime )

        drag.exec( QC.Qt.DropAction.CopyAction )


    def dragEnterEvent( self, event ):

        if self._CanDrop( event ):

            event.acceptProposedAction()

        else:

            event.ignore()


    def dragMoveEvent( self, event ):

        if self._CanDrop( event ):

            event.acceptProposedAction()

        else:

            event.ignore()


    def dropEvent( self, event ):

        item = self.itemAt( _EventPos( event ) )

        if item is None or item.data( 0, ROLE_KIND ) != HXTagParentsTree.KIND_TAG:

            event.ignore()

            return

        tag = event.mimeData().text()

        event.acceptProposedAction()

        self.dropRequested.emit( tag, item )


class _ServicePage( QW.QWidget ):
    """One tag service's tree editor page."""

    def __init__( self, parent, service_key, tags = None ):

        super().__init__( parent )

        self._service_key = service_key
        self._service = CG.client_controller.services_manager.GetService( service_key )

        self._i_am_local_tag_service = self._service.GetServiceType() == HC.LOCAL_TAG

        self._parent_action_context = ClientGUITagActions.ParentActionContext( service_key )

        # session state

        self._all_pairs: list[ tuple[ str, str ] ] = []  # effective (child, parent)
        self._pair_statuses: dict[ tuple[ str, str ], tuple ] = {}
        self._tree_data: HXTagParentsTree.TagParentsTree | None = None

        self._got_first_publish = False
        self._initial_tags = [ tag for tag in ( tags or [] ) if tag ]
        self._initial_tags_done = len( self._initial_tags ) == 0

        self._quick_children: set[ str ] = set()
        self._quick_parents: set[ str ] = set()

        # status bars

        self._sync_status_st = ClientGUICommon.BetterStaticText( self, '' )
        self._sync_status_st.setWordWrap( True )

        self._count_st = ClientGUICommon.BetterStaticText( self, '' )
        self._count_st.setWordWrap( True )

        # the tree

        self._filter = QW.QLineEdit( self )
        self._filter.setPlaceholderText( 'filter tags - narrows the tree / the pair list' )
        self._filter.textChanged.connect( self._FilterChanged )

        self._tree = _ParentsTreeWidget( self )
        self._tree.setContextMenuPolicy( QC.Qt.ContextMenuPolicy.CustomContextMenu )
        self._tree.customContextMenuRequested.connect( self._ShowTreeMenu )
        self._tree.dropRequested.connect( self._HandleDrop )

        # toolbar

        self._expand_button = ClientGUICommon.BetterButton( self, 'expand all', self._ExpandAll )
        self._collapse_button = ClientGUICommon.BetterButton( self, 'collapse all', self._CollapseAll )
        self._import_button = ClientGUICommon.BetterButton( self, 'import', self._ShowImportMenu )
        self._export_button = ClientGUICommon.BetterButton( self, 'export', self._ShowExportMenu )

        # quick-add row

        self._quick_children_label = ClientGUICommon.BetterStaticText( self, 'children: (none)' )
        self._quick_parents_label = ClientGUICommon.BetterStaticText( self, 'parents: (none)' )

        self._quick_children_label.setWordWrap( False )
        self._quick_parents_label.setWordWrap( False )

        default_location_context = CG.client_controller.new_options.GetDefaultLocalLocationContext()

        self._child_input = ClientGUIACDropdown.AutoCompleteDropdownTagsWrite( self, self._EnterQuickChildren, default_location_context, service_key, show_paste_button = True )
        self._parent_input = ClientGUIACDropdown.AutoCompleteDropdownTagsWrite( self, self._EnterQuickParents, default_location_context, service_key, show_paste_button = True )

        self._child_input.tagsPasted.connect( self._PasteQuickChildren )
        self._parent_input.tagsPasted.connect( self._PasteQuickParents )

        self._add_button = ClientGUICommon.BetterButton( self, 'add relations', self._AddQuickPairs )

        # --- the two-pane view (the old two-column layout) ---

        # the workspace first (the pair list's 'add' button probes it)

        self._ws_children = ClientGUIListBoxes.ListBoxTagsStringsAddRemove( self, service_key, tag_display_type = ClientTags.TAG_DISPLAY_DISPLAY_ACTUAL, height_num_chars = 4 )
        self._ws_parents = ClientGUIListBoxes.ListBoxTagsStringsAddRemove( self, service_key, tag_display_type = ClientTags.TAG_DISPLAY_DISPLAY_ACTUAL, height_num_chars = 4 )

        preview_height = ClientGUIFunctions.ConvertTextToPixelHeight( self._ws_children, 6 )

        self._ws_children.setMinimumHeight( preview_height )
        self._ws_parents.setMinimumHeight( preview_height )

        self._ws_children_input = ClientGUIACDropdown.AutoCompleteDropdownTagsWrite( self, self._EnterWorkspaceChildren, default_location_context, service_key, show_paste_button = True )
        self._ws_parents_input = ClientGUIACDropdown.AutoCompleteDropdownTagsWrite( self, self._EnterWorkspaceParents, default_location_context, service_key, show_paste_button = True )

        self._ws_children_input.tagsPasted.connect( self._EnterWorkspaceChildrenOnlyAdd )
        self._ws_parents_input.tagsPasted.connect( self._EnterWorkspaceParentsOnlyAdd )

        self._ws_children.listBoxChanged.connect( self._PopulateTwoPane )
        self._ws_parents.listBoxChanged.connect( self._PopulateTwoPane )

        self._ws_wipe_button = ClientGUICommon.BetterButton( self, 'wipe workspace', self._WipeWorkspace )

        # the pair list itself

        self._pairs_listctrl_panel = ClientGUIListCtrl.BetterListCtrlPanel( self )

        pairs_model: ClientGUIListCtrl.HydrusListItemModel[ tuple[ str, str ] ] = ClientGUIListCtrl.HydrusListItemModel( self, CGLC.COLUMN_LIST_TAG_PARENTS.ID, self._ConvertPairToDisplayTuple, self._ConvertPairToSortTuple )

        self._pairs_list = ClientGUIListCtrl.BetterListCtrlTreeView(
            self._pairs_listctrl_panel,
            8,
            pairs_model,
            delete_key_callback = self._DeleteSelectedPairs,
            activation_callback = self._EditSelectedPair
        )

        self._pairs_listctrl_panel.SetListCtrl( self._pairs_list )

        self._pairs_listctrl_panel.AddButton( 'add', self._AddWorkspacePairs, enabled_check_func = self._CanAddFromWorkspace )
        self._pairs_listctrl_panel.AddButton( 'delete', self._DeleteSelectedPairs, enabled_only_on_selection = True )

        import_menu_items = []

        import_menu_items.append( ClientGUIMenuButton.MenuTemplateItemCall( 'from clipboard', 'Load parent pairs from text in your clipboard.', HydrusData.Call( self._ImportFromClipboard ) ) )
        import_menu_items.append( ClientGUIMenuButton.MenuTemplateItemCall( 'from .txt file', 'Load parent pairs from a .txt file.', HydrusData.Call( self._ImportFromTXT ) ) )

        self._pairs_listctrl_panel.AddMenuButton( 'import', import_menu_items )

        export_menu_items = []

        export_menu_items.append( ClientGUIMenuButton.MenuTemplateItemCall( 'to clipboard', 'Save the current relations to your clipboard.', HydrusData.Call( self._ExportToClipboard ) ) )
        export_menu_items.append( ClientGUIMenuButton.MenuTemplateItemCall( 'to .txt file', 'Save the current relations to a .txt file.', HydrusData.Call( self._ExportToTXT ) ) )

        self._pairs_listctrl_panel.AddMenuButton( 'export', export_menu_items )

        self._pairs_list.Sort()

        self._twopane_count_st = ClientGUICommon.BetterStaticText( self, '' )
        self._twopane_count_st.setWordWrap( False )

        # --- the view switch ---

        self._view_mode_radio = ClientGUICommon.BetterRadioBox(
            self,
            [
                ( 'tree view', VIEW_MODE_TREE, 'The whole parent-child graph as one tree (branch nodes for shared parents).' ),
                ( 'two-pane view', VIEW_MODE_TWOPANE, 'The old two-column layout: every child -> parent pair in a list, with a children/parents workspace underneath.' ),
            ]
        )

        self._view_mode_radio.radioBoxChanged.connect( self._ViewModeChanged )

        self._current_view_mode = VIEW_MODE_TREE

        # layout

        tree_button_row = QP.HBoxLayout()

        QP.AddToLayout( tree_button_row, self._expand_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( tree_button_row, self._collapse_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( tree_button_row, self._import_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( tree_button_row, self._export_button, CC.FLAGS_CENTER_PERPENDICULAR )

        tree_page = QW.QWidget( self )

        tree_vbox = QP.VBoxLayout()

        QP.AddToLayout( tree_vbox, self._tree, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( tree_vbox, tree_button_row, CC.FLAGS_ON_RIGHT )

        tree_page.setLayout( tree_vbox )

        children_vbox = QP.VBoxLayout()

        QP.AddToLayout( children_vbox, ClientGUICommon.BetterStaticText( self, 'set children' ), CC.FLAGS_CENTER )
        QP.AddToLayout( children_vbox, self._ws_children, CC.FLAGS_EXPAND_BOTH_WAYS )

        parents_vbox = QP.VBoxLayout()

        QP.AddToLayout( parents_vbox, ClientGUICommon.BetterStaticText( self, 'set parents' ), CC.FLAGS_CENTER )
        QP.AddToLayout( parents_vbox, self._ws_parents, CC.FLAGS_EXPAND_BOTH_WAYS )

        workspace_box = QP.HBoxLayout()

        QP.AddToLayout( workspace_box, children_vbox, CC.FLAGS_EXPAND_SIZER_BOTH_WAYS )
        QP.AddToLayout( workspace_box, parents_vbox, CC.FLAGS_EXPAND_SIZER_BOTH_WAYS )

        ws_inputs = QP.HBoxLayout()

        QP.AddToLayout( ws_inputs, self._ws_children_input, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( ws_inputs, self._ws_parents_input, CC.FLAGS_EXPAND_BOTH_WAYS )

        ws_button_row = QP.HBoxLayout()

        QP.AddToLayout( ws_button_row, self._ws_wipe_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( ws_button_row, self._twopane_count_st, CC.FLAGS_EXPAND_BOTH_WAYS )

        twopane_page = QW.QWidget( self )

        twopane_vbox = QP.VBoxLayout()

        QP.AddToLayout( twopane_vbox, self._pairs_listctrl_panel, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( twopane_vbox, workspace_box, CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )
        QP.AddToLayout( twopane_vbox, ws_inputs, CC.FLAGS_EXPAND_SIZER_BOTH_WAYS )
        QP.AddToLayout( twopane_vbox, ws_button_row, CC.FLAGS_EXPAND_PERPENDICULAR )

        twopane_page.setLayout( twopane_vbox )

        self._view_stack = QW.QStackedWidget( self )

        self._view_stack.addWidget( tree_page )
        self._view_stack.addWidget( twopane_page )

        quick_box = ClientGUICommon.StaticBox( self, 'add a relation (child -> parent)' )

        quick_grid = QW.QGridLayout()

        quick_grid.addWidget( ClientGUICommon.BetterStaticText( quick_box, 'children' ), 0, 0 )
        quick_grid.addWidget( self._quick_children_label, 0, 1 )
        quick_grid.addWidget( ClientGUICommon.BetterStaticText( quick_box, 'parents' ), 1, 0 )
        quick_grid.addWidget( self._quick_parents_label, 1, 1 )

        quick_inputs = QP.HBoxLayout()

        QP.AddToLayout( quick_inputs, self._child_input, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( quick_inputs, ClientGUICommon.BetterStaticText( quick_box, 'is a child of' ), CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( quick_inputs, self._parent_input, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( quick_inputs, self._add_button, CC.FLAGS_CENTER_PERPENDICULAR )

        quick_box.Add( quick_grid, CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )
        quick_box.Add( quick_inputs, CC.FLAGS_EXPAND_SIZER_BOTH_WAYS )

        self._quick_box = quick_box

        vbox = QP.VBoxLayout()

        QP.AddToLayout( vbox, self._sync_status_st, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( vbox, self._count_st, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( vbox, self._view_mode_radio, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( vbox, self._filter, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( vbox, self._view_stack, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( vbox, quick_box, CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )

        self.setLayout( vbox )

        #

        self._async_updater = self._InitialiseAsyncUpdater()

        self._parent_action_context.RegisterQtUpdateCall( self, self._async_updater.update )

        self._UpdateQuickLabels()

        self._StartInitialisation()

        # apply the remembered presentation (tree or two-pane)

        self._ApplyViewMode( self._GetSavedViewMode() )


        if self._initial_tags:

            # right-clicked 'manage parent relations' on some tag(s):
            # stage them as children so the user only enters parents

            self._quick_children.update( self._initial_tags )

            self._UpdateQuickLabels()


    # --- async data flow ---

    def _InitialiseAsyncUpdater( self ) -> ClientGUIAsync.AsyncQtUpdater:

        def loading_callable():

            self._count_st.setText( 'loading' + HC.UNICODE_ELLIPSIS )


        def work_callable( args ):

            # show_all fetches everything (current + pending + petitioned)
            # once and caches it; GetPairListCtrlInfo reads the live
            # session state under its lock

            pairs = self._parent_action_context.GetPertinentPairsForTags( set(), True, False, False )

            pair_statuses = { pair: self._parent_action_context.GetPairListCtrlInfo( pair ) for pair in pairs }

            return pair_statuses


        def publish_callable( result ):

            self._pair_statuses = result

            self._all_pairs = sorted(
                ( pair for ( pair, status ) in result.items() if not status[ 1 ] ),
                key = lambda p: ( HXTagParentsTree.TagSortKey( p[ 0 ] ), HXTagParentsTree.TagSortKey( p[ 1 ] ) )
            )

            self._tree_data = HXTagParentsTree.BuildTagParentsTree( self._all_pairs )

            self._PopulateTree()

            self._PopulateTwoPane()

            self._UpdateCountText()

            self._HandleInitialTags()

            if not self._got_first_publish:

                self._got_first_publish = True

                if self.isVisible():

                    self.SetTagBoxFocus()


        return ClientGUIAsync.AsyncQtUpdater( 'tag parents tree', self, loading_callable, work_callable, publish_callable )


    def _StartInitialisation( self ):
        """Port of the old dialog's sync-status check (condensed)."""

        def work_callable():

            ( master_service_keys_to_sibling_applicable_service_keys, master_service_keys_to_parent_applicable_service_keys ) = CG.client_controller.Read( 'tag_display_application' )

            service_keys_we_care_about = { s_k for ( s_k, s_ks ) in master_service_keys_to_parent_applicable_service_keys.items() if self._service_key in s_ks }

            service_keys_to_work_to_do = {}

            for s_k in service_keys_we_care_about:

                status = CG.client_controller.Read( 'tag_display_maintenance_status', s_k )

                service_keys_to_work_to_do[ s_k ] = status[ 'num_parents_to_sync' ] > 0

            return service_keys_to_work_to_do


        def publish_callable( result ):

            service_keys_to_work_to_do = result

            looking_good = True

            if len( service_keys_to_work_to_do ) == 0:

                looking_good = False

                status_text = 'No services currently apply these parents. Changes here will have no effect unless parent application is changed later.'

            else:

                synced_names = sorted( ( CG.client_controller.services_manager.GetNameSafe( s_k ) for ( s_k, work_to_do ) in service_keys_to_work_to_do.items() if not work_to_do ) )
                unsynced_names = sorted( ( CG.client_controller.services_manager.GetNameSafe( s_k ) for ( s_k, work_to_do ) in service_keys_to_work_to_do.items() if work_to_do ) )

                synced_string = ', '.join( ( f'"{name}"' for name in synced_names ) )
                unsynced_string = ', '.join( ( f'"{name}"' for name in unsynced_names ) )

                if len( unsynced_names ) == 0:

                    service_part = f'{synced_string} apply these parents and are fully synced.'

                else:

                    looking_good = False

                    if len( synced_names ) > 0:

                        service_part = f'{synced_string} apply these parents and are fully synced, but {unsynced_string} still have work to do.'

                    else:

                        service_part = f'{unsynced_string} apply these parents but still have sync work to do.'


                if CG.client_controller.new_options.GetBoolean( 'tag_display_maintenance_during_active' ):

                    maintenance_part = 'Parents are set to sync all the time in the background.'

                    changes_part = 'Changes from this dialog should be reflected soon after closing the dialog.' if looking_good else 'It may take some time for changes here to apply everywhere, though.'

                else:

                    looking_good = False

                    if CG.client_controller.new_options.GetBoolean( 'tag_display_maintenance_during_idle' ):

                        maintenance_part = 'Parents are set to sync only when you are not using the client.'
                        changes_part = 'It may take some time for changes here to apply.'

                    else:

                        maintenance_part = 'Parents are not set to sync.'
                        changes_part = 'Changes here will not apply unless sync is manually forced to run.'


                status_text = ' | '.join( ( service_part, maintenance_part, changes_part ) )


            if not self._i_am_local_tag_service:

                account = self._service.GetAccount()

                if account.IsUnknown():

                    looking_good = False

                    status_text = 'The account for this service is currently unsynced! It is uncertain if you have permission to upload parents! Please try to refresh the account in _services->review_.\n\n' + status_text

                elif not account.HasPermission( HC.CONTENT_TYPE_TAG_SIBLINGS, HC.PERMISSION_ACTION_PETITION ):

                    looking_good = False

                    status_text = 'The account for this service does not seem to have permission to upload parents! You can edit them here for now, but the pending menu will not try to upload any changes you make.\n\n' + status_text


            self._sync_status_st.setText( status_text )

            self._sync_status_st.setObjectName( 'HydrusValid' if looking_good else 'HydrusWarning' )

            self._sync_status_st.style().polish( self._sync_status_st )

            if not self._got_first_publish:

                self._async_updater.update()


        self._sync_status_st.setText( 'initialising sync data' + HC.UNICODE_ELLIPSIS )

        job = ClientGUIAsync.AsyncQtJob( self, work_callable, publish_callable )

        job.start()


    # --- tree rendering ---

    def _NodeMatches( self, node, filter_text: str ) -> bool:

        if filter_text == '':

            return True

        if node.kind == HXTagParentsTree.KIND_TAG:

            return filter_text in node.tag.lower()

        elif node.kind == HXTagParentsTree.KIND_BRANCH:

            return any( filter_text in parent.lower() for parent in node.parents )

        return False


    def _PopulateTree( self ):

        if self._tree_data is None:

            return

        filter_text = self._filter.text().strip().lower()

        expanded_labels = set()
        selected_label = None

        iterator = QW.QTreeWidgetItemIterator( self._tree )

        while iterator.value() is not None:

            item = iterator.value()

            if item.childCount() > 0 and item.isExpanded():

                expanded_labels.add( self._ItemLabel( item ) )

            if item.isSelected():

                selected_label = self._ItemLabel( item )

            iterator += 1

        self._tree.clear()

        expand_new = self._tree_data.num_tags <= EXPAND_EVERYTHING_LIMIT

        def add_nodes( parent_item, nodes ) -> bool:

            any_visible = False

            for node in nodes:

                item = self._MakeItem( node )

                children_visible = add_nodes( item, node.children ) if node.children else False

                if not ( self._NodeMatches( node, filter_text ) or children_visible ):

                    continue

                parent_item.addChild( item )

                any_visible = True

            return any_visible


        add_nodes( self._tree.invisibleRootItem(), self._tree_data.roots )

        # expansion is applied only after every item is in the tree:
        # setExpanded on a not-yet-inserted item does not stick

        if filter_text != '' or expand_new:

            self._tree.expandAll()

        else:

            def apply_expansion( items ):

                for item in items:

                    if item.childCount() > 0:

                        item.setExpanded( self._ItemLabel( item ) in expanded_labels )

                    apply_expansion( [ item.child( index ) for index in range( item.childCount() ) ] )


            apply_expansion( [ self._tree.topLevelItem( index ) for index in range( self._tree.topLevelItemCount() ) ] )

        if selected_label is not None:

            iterator = QW.QTreeWidgetItemIterator( self._tree )

            while iterator.value() is not None:

                item = iterator.value()

                if self._ItemLabel( item ) == selected_label:

                    self._tree.setCurrentItem( item )

                    break

                iterator += 1


    def _ItemLabel( self, item ) -> str:

        kind = item.data( 0, ROLE_KIND )

        if kind == HXTagParentsTree.KIND_TAG:

            return item.data( 0, ROLE_TAG )

        elif kind == HXTagParentsTree.KIND_BRANCH:

            return ' + '.join( item.data( 0, ROLE_PARENTS ) )

        return HXTagParentsTree.ANON_LABEL


    def _MakeItem( self, node ) -> QW.QTreeWidgetItem:

        if node.kind == HXTagParentsTree.KIND_TAG:

            tag = node.tag

            parents = self._tree_data.parents_of.get( tag, () )

            pending = any( self._pair_statuses.get( ( tag, parent ), ( False, False, '' ) )[ 0 ] for parent in parents )

            status_text = 'pending' if pending else ''

            if tag in self._tree_data.cycle_tags:

                status_text = 'cycle!'

            if parents:

                tooltip = f"'{tag}' -- parents: {', '.join( parents )}"

            else:

                tooltip = f"'{tag}' -- a root (no parents)."

            if pending:

                tooltip += '\nThis tag has relations pending upload.'

            if tag in self._tree_data.cycle_tags:

                tooltip += '\nThis tag is part of a parent cycle in the raw data (broken repository data?); it is shown as an extra root.'

            item = QW.QTreeWidgetItem( [ tag, status_text ] )

            item.setData( 0, ROLE_KIND, HXTagParentsTree.KIND_TAG )
            item.setData( 0, ROLE_TAG, tag )

            if pending:

                item.setForeground( 0, QG.QBrush( self._tree.palette().color( QG.QPalette.ColorRole.Link ) ) )
                item.setForeground( 1, QG.QBrush( self._tree.palette().color( QG.QPalette.ColorRole.Link ) ) )

            elif tag in self._tree_data.cycle_tags:

                item.setForeground( 0, QG.QBrush( self._tree.palette().color( QG.QPalette.ColorRole.LinkVisited ) ) )

        elif node.kind == HXTagParentsTree.KIND_BRANCH:

            parents = node.parents

            label = ' + '.join( parents )

            status_text = f'{len( node.children )} children' if len( node.children ) != 1 else '1 child'

            child_tags = [ child.tag for child in node.children if child.kind == HXTagParentsTree.KIND_TAG ]

            tooltip = 'Children whose exact combination of parents is:\n' + '\n'.join( ( f'  {parent}' for parent in parents ) )

            if child_tags:

                tooltip += '\nChildren: ' + ', '.join( child_tags )

            item = QW.QTreeWidgetItem( [ label, status_text ] )

            item.setData( 0, ROLE_KIND, HXTagParentsTree.KIND_BRANCH )
            item.setData( 0, ROLE_PARENTS, parents )

            item.setForeground( 0, QG.QBrush( self._tree.palette().color( QG.QPalette.ColorRole.PlaceholderText ) ) )

        else:

            tooltip = 'Anonymous branch -- the parents of the branches below converge at this tag\'s position (their nearest common ancestor), but they are not its direct children.'

            item = QW.QTreeWidgetItem( [ HXTagParentsTree.ANON_LABEL, 'nearest common ancestor' ] )

            item.setData( 0, ROLE_KIND, HXTagParentsTree.KIND_ANON )

            item.setForeground( 0, QG.QBrush( self._tree.palette().color( QG.QPalette.ColorRole.PlaceholderText ) ) )

        tooltip = ClientGUIFunctions.WrapToolTip( tooltip )

        item.setToolTip( 0, tooltip )
        item.setToolTip( 1, tooltip )

        return item


    def _UpdateCountText( self ):

        if self._tree_data is None:

            return

        num_pending = sum( 1 for status in self._pair_statuses.values() if status[ 0 ] )
        num_petitioned = sum( 1 for status in self._pair_statuses.values() if status[ 1 ] )

        text = f'{HydrusNumbers.ToHumanInt( self._tree_data.num_tags )} tags, {HydrusNumbers.ToHumanInt( self._tree_data.num_pairs )} relations, {HydrusNumbers.ToHumanInt( self._tree_data.num_branches )} branches.'

        if num_pending > 0 or num_petitioned > 0:

            text += f' This session: {HydrusNumbers.ToHumanInt( num_pending )} to add, {HydrusNumbers.ToHumanInt( num_petitioned )} to remove.'

        if self._tree_data.cycle_tags:

            text += f' (!) {HydrusNumbers.ToHumanInt( len( self._tree_data.cycle_tags ) )} tags are stuck in parent cycles.'

        if self._tree_data.self_loop_tags:

            text += f' (!) {HydrusNumbers.ToHumanInt( len( self._tree_data.self_loop_tags ) )} self-loop pairs were skipped.'

        if self._tree_data.num_pairs == 0:

            text = 'No parent relations on this service yet. Add one below (child -> parent), or import some.'

        self._count_st.setText( text )


    def _HandleInitialTags( self ):

        if self._initial_tags_done:

            return

        self._initial_tags_done = True

        first_tag = self._initial_tags[ 0 ]

        if self._current_view_mode == VIEW_MODE_TWOPANE:

            # same idea as the tree staging, two-pane style: narrow the
            # pair list to the tag's chains and stage it as a workspace
            # child so the user only enters its parents

            if first_tag in self._tree_data.tag_to_node:

                self._filter.setText( first_tag )

                self._ws_children.SetTags( [ first_tag ] )

            else:

                self._ws_children.SetTags( [ first_tag ] )

                self._count_st.setText( f"No relations for '{first_tag}' yet -- it is staged as a child in the workspace; enter its parents.\n\n" + self._count_st.text() )

            self._PopulateTwoPane()

            return

        if first_tag in self._tree_data.tag_to_node:

            # narrow the view to this tag's subtree and select it

            self._filter.setText( first_tag )

            self._SelectTag( first_tag )

        else:

            self._count_st.setText( f"No relations for '{first_tag}' yet -- it is staged as a child below; enter its parents.\n\n" + self._count_st.text() )


    def _SelectTag( self, tag: str ) -> bool:

        iterator = QW.QTreeWidgetItemIterator( self._tree )

        while iterator.value() is not None:

            item = iterator.value()

            if item.data( 0, ROLE_KIND ) == HXTagParentsTree.KIND_TAG and item.data( 0, ROLE_TAG ) == tag:

                # expand the ancestors so the tag is reachable

                parent = item.parent()

                while parent is not None:

                    parent.setExpanded( True )

                    parent = parent.parent()

                self._tree.setCurrentItem( item )

                self._tree.scrollToItem( item, QW.QAbstractItemView.ScrollHint.PositionAtCenter )

                return True

            iterator += 1

        return False


    # --- view switching ---

    def _FilterChanged( self ):

        """The shared filter line narrows whichever view is active."""

        if self._current_view_mode == VIEW_MODE_TWOPANE:

            self._PopulateTwoPane()

        else:

            self._PopulateTree()


    def _ViewModeChanged( self ):

        mode = self._view_mode_radio.GetValue()

        if mode != self._current_view_mode:

            self._ApplyViewMode( mode )


    def _ApplyViewMode( self, mode ) -> None:

        """Show one of the two presentations; remember the choice."""

        self._current_view_mode = mode

        self._view_mode_radio.SetValue( mode )

        if mode == VIEW_MODE_TWOPANE:

            self._view_stack.setCurrentIndex( 1 )

            self._quick_box.hide()

            self._PopulateTwoPane()

        else:

            self._view_stack.setCurrentIndex( 0 )

            self._quick_box.show()

            self._PopulateTree()

        try:

            HXUISettings.SetUISetting( VIEW_MODE_SETTING, mode )

        except Exception:

            pass # a settings write must never break the dialog


    def _GetSavedViewMode( self ) -> str:

        try:

            saved = HXUISettings.GetUISetting( VIEW_MODE_SETTING, VIEW_MODE_TREE )

            if saved in ( VIEW_MODE_TREE, VIEW_MODE_TWOPANE ):

                return saved

        except Exception:

            pass

        return VIEW_MODE_TREE


    # --- the two-pane view ---

    def _GetPairStatus( self, pair ) -> tuple:

        return self._pair_statuses.get( pair, ( False, False, '' ) )


    def _ConvertPairToDisplayTuple( self, pair: tuple[ str, str ] ) -> tuple:

        ( child, parent ) = pair

        ( in_pending, in_petitioned, reason ) = self._GetPairStatus( pair )

        if in_pending:

            status = HC.CONTENT_STATUS_PENDING

        elif in_petitioned:

            status = HC.CONTENT_STATUS_PETITIONED

        else:

            status = HC.CONTENT_STATUS_CURRENT

            reason = ''

        pretty_status = HydrusData.status_to_prefix.get( status, '(?) ' )

        return ( pretty_status, child, parent, reason )


    def _ConvertPairToSortTuple( self, pair: tuple[ str, str ] ) -> tuple:

        ( child, parent ) = pair

        ( in_pending, in_petitioned, reason ) = self._GetPairStatus( pair )

        status = 1 if in_pending else ( 2 if in_petitioned else 0 )

        return ( status, HXTagParentsTree.TagSortKey( child ), HXTagParentsTree.TagSortKey( parent ), reason )


    def _GetTwoPanePairs( self ) -> list:

        """The pairs the two-pane list shows: all of them, narrowed by the
        workspace tags (their whole up/down chains) and the filter text."""

        if self._tree_data is None:

            return []

        pairs = list( self._all_pairs )

        seed_tags = set( self._ws_children.GetTags() )

        seed_tags.update( self._ws_parents.GetTags() )

        if seed_tags:

            pertinent = HXTagParentsTree.ComputePertinentPairs( self._all_pairs, seed_tags )

            pairs = [ pair for pair in pairs if pair in pertinent ]

        filter_text = self._filter.text().strip().lower()

        if filter_text:

            pairs = [ pair for pair in pairs if filter_text in pair[ 0 ].lower() or filter_text in pair[ 1 ].lower() ]

        return pairs


    def _PopulateTwoPane( self ) -> None:

        if self._tree_data is None:

            return

        pairs = self._GetTwoPanePairs()

        self._pairs_list.SetData( pairs )

        num_all = len( self._all_pairs )

        if len( pairs ) == num_all:

            text = f'showing all {HydrusNumbers.ToHumanInt( num_all )} pairs'

        else:

            text = f'showing {HydrusNumbers.ToHumanInt( len( pairs ) )} of {HydrusNumbers.ToHumanInt( num_all )} pairs'

        seed_tags = set( self._ws_children.GetTags() ) | set( self._ws_parents.GetTags() )

        if seed_tags:

            text += ' -- chains of: ' + ', '.join( sorted( seed_tags, key = HXTagParentsTree.TagSortKey )[ : 6 ] )

        self._twopane_count_st.setText( text )


    def _EnterWorkspaceChildren( self, tags ) -> None:

        tags = { tag for tag in tags if tag }

        if tags:

            self._ws_parents.RemoveTags( tags )

            self._ws_children.EnterTags( tags )


    def _EnterWorkspaceChildrenOnlyAdd( self, tags ) -> None:

        current = self._ws_children.GetTags()

        self._EnterWorkspaceChildren( [ tag for tag in tags if tag not in current ] )


    def _EnterWorkspaceParents( self, tags ) -> None:

        tags = { tag for tag in tags if tag }

        if tags:

            self._ws_children.RemoveTags( tags )

            self._ws_parents.EnterTags( tags )


    def _EnterWorkspaceParentsOnlyAdd( self, tags ) -> None:

        current = self._ws_parents.GetTags()

        self._EnterWorkspaceParents( [ tag for tag in tags if tag not in current ] )


    def _CanAddFromWorkspace( self ) -> bool:

        return len( self._ws_children.GetTags() ) > 0 and len( self._ws_parents.GetTags() ) > 0


    def _AddWorkspacePairs( self ) -> None:

        """The two-pane 'add' button: cross product of the workspace
        children x parents, exactly like the old dialog."""

        children = self._ws_children.GetTags()

        parents = self._ws_parents.GetTags()

        if children and parents:

            pairs = list( itertools.product( children, parents ) )

            self._parent_action_context.EnterPairs( self, pairs, only_add = True )

            self._WipeWorkspace()


    def _WipeWorkspace( self ) -> None:

        self._ws_children.SetTags( [] )

        self._ws_parents.SetTags( [] )

        self._PopulateTwoPane()


    def _DeleteSelectedPairs( self ) -> None:

        """'delete' button / delete key on selected pair rows: detach
        those (child, parent) relations."""

        pairs = self._pairs_list.GetData( only_selected = True )

        if pairs:

            self._parent_action_context.EnterPairs( self, pairs )


    def _EditSelectedPair( self ) -> None:

        """Double-click / enter on a pair row: load it into the workspace
        (the list then narrows to its chains, ready for editing)."""

        pairs = self._pairs_list.GetData( only_selected = True )

        if pairs:

            ( child, parent ) = sorted( pairs )[ 0 ]

            self._ws_children.SetTags( [ child ] )

            self._ws_parents.SetTags( [ parent ] )

            self._PopulateTwoPane()


    # --- quick add row ---

    def _EnterQuickChildren( self, tags ):

        tags = { tag for tag in tags if tag }

        if tags:

            self._quick_parents.difference_update( tags )

            self._quick_children.update( tags )

            self._UpdateQuickLabels()


    def _PasteQuickChildren( self, tags ):

        current = set( self._quick_children )

        self._EnterQuickChildren( [ tag for tag in tags if tag not in current ] )


    def _EnterQuickParents( self, tags ):

        tags = { tag for tag in tags if tag }

        if tags:

            self._quick_children.difference_update( tags )

            self._quick_parents.update( tags )

            self._UpdateQuickLabels()


    def _PasteQuickParents( self, tags ):

        current = set( self._quick_parents )

        self._EnterQuickParents( [ tag for tag in tags if tag not in current ] )


    def _ArmQuickChildren( self, children ):
        """Stage `children` and send the user to the parents box."""

        self._quick_children = { tag for tag in children if tag }

        self._UpdateQuickLabels()

        ClientGUIFunctions.SetFocusLater( self._parent_input )


    def _ArmQuickParents( self, parents ):
        """Stage `parents` and send the user to the children box."""

        self._quick_parents = { tag for tag in parents if tag }

        self._UpdateQuickLabels()

        ClientGUIFunctions.SetFocusLater( self._child_input )


    def _UpdateQuickLabels( self ):

        self._quick_children_label.setText( 'children: ' + self._QuickSlotText( self._quick_children ) )
        self._quick_parents_label.setText( 'parents: ' + self._QuickSlotText( self._quick_parents ) )

        self._add_button.setEnabled( len( self._quick_children ) > 0 and len( self._quick_parents ) > 0 )


    def _QuickSlotText( self, tags ) -> str:

        if len( tags ) == 0:

            return '(none)'

        sorted_tags = sorted( tags, key = HXTagParentsTree.TagSortKey )

        shown = ', '.join( sorted_tags[ : QUICK_LABEL_SHOWN ] )

        if len( sorted_tags ) > QUICK_LABEL_SHOWN:

            shown += f', +{len( sorted_tags ) - QUICK_LABEL_SHOWN } more'

        return shown


    def _AddQuickPairs( self ):

        if len( self._quick_children ) == 0 or len( self._quick_parents ) == 0:

            return

        pairs = list( itertools.product( sorted( self._quick_children ), sorted( self._quick_parents ) ) )

        self._quick_children.clear()
        self._quick_parents.clear()

        self._UpdateQuickLabels()

        self._parent_action_context.EnterPairs( self, pairs, only_add = True )


    # --- context menus ---

    def _ShowTreeMenu( self, pos ):

        item = self._tree.itemAt( pos )

        menu = ClientGUIMenus.GenerateMenu( self )

        if item is not None:

            kind = item.data( 0, ROLE_KIND )

            if kind == HXTagParentsTree.KIND_TAG:

                self._AddTagMenuItems( menu, item )

            elif kind == HXTagParentsTree.KIND_BRANCH:

                self._AddBranchMenuItems( menu, item )


        ClientGUIMenus.AppendSeparator( menu )

        ClientGUIMenus.AppendMenuItem( menu, 'expand all', 'Expand every node of the tree.', self._ExpandAll )
        ClientGUIMenus.AppendMenuItem( menu, 'collapse all', 'Collapse every node of the tree.', self._CollapseAll )

        ClientGUICore.core.PopupMenu( self, menu )


    def _AddTagMenuItems( self, menu, item ):

        tag = item.data( 0, ROLE_TAG )

        parents = self._tree_data.parents_of.get( tag, () ) if self._tree_data is not None else ()

        ClientGUIMenus.AppendMenuItem( menu, 'add child tag' + HC.UNICODE_ELLIPSIS, f"Stage '{tag}' as a parent and enter its children in the row below.", self._ArmQuickParents, ( tag, ) )
        ClientGUIMenus.AppendMenuItem( menu, 'add parent tag' + HC.UNICODE_ELLIPSIS, f"Stage '{tag}' as a child and enter its parents in the row below.", self._ArmQuickChildren, ( tag, ) )

        if parents:

            ClientGUIMenus.AppendSeparator( menu )

            if len( parents ) == 1:

                ClientGUIMenus.AppendMenuItem( menu, f'detach from {parents[ 0 ]}', f"Remove the relation '{tag} -> {parents[ 0 ]}'.", self._Detach, tag, parents[ 0 ] )

            else:

                detach_menu = ClientGUIMenus.GenerateMenu( menu )

                for parent in parents:

                    ClientGUIMenus.AppendMenuItem( detach_menu, f'from {parent}', f"Remove the relation '{tag} -> {parent}'.", self._Detach, tag, parent )

                ClientGUIMenus.AppendSeparator( detach_menu )

                ClientGUIMenus.AppendMenuItem( detach_menu, 'from all parents', 'Remove every parent relation of this tag.', self._DetachFromAll, tag )

                ClientGUIMenus.AppendMenu( menu, detach_menu, 'detach' )

        ClientGUIMenus.AppendSeparator( menu )

        ClientGUIMenus.AppendMenuItem( menu, 'open tag wiki' + HC.UNICODE_ELLIPSIS, f"Open the TagWiki page for '{tag}'.", self._OpenTagWiki, tag )
        ClientGUIMenus.AppendMenuItem( menu, 'open a search page for this tag', 'Start a new search page for this tag (same tag service).', self._OpenSearchPage, tag )
        ClientGUIMenus.AppendMenuItem( menu, 'copy tag', 'Copy this tag to the clipboard.', self._CopyTag, tag )


    def _AddBranchMenuItems( self, menu, item ):

        parents = item.data( 0, ROLE_PARENTS )

        child_tags = []

        for index in range( item.childCount() ):

            child = item.child( index )

            if child.data( 0, ROLE_KIND ) == HXTagParentsTree.KIND_TAG:

                child_tags.append( child.data( 0, ROLE_TAG ) )

        combo_text = ' + '.join( parents )

        ClientGUIMenus.AppendMenuItem( menu, 'add child to this combination' + HC.UNICODE_ELLIPSIS, f"Stage the parents {combo_text} and enter their common children in the row below.", self._ArmQuickParents, parents )

        if child_tags:

            ClientGUIMenus.AppendSeparator( menu )

            strip_menu = ClientGUIMenus.GenerateMenu( menu )

            for parent in parents:

                pairs = [ ( child_tag, parent ) for child_tag in child_tags ]

                ClientGUIMenus.AppendMenuItem( strip_menu, f'remove {parent}', f'Remove {parent} from the combination -- the children keep their remaining parents.', self._EnterPairsOnlyRemove, pairs )

            ClientGUIMenus.AppendMenu( menu, strip_menu, 'remove one parent from the combination' )

            all_pairs = [ ( child_tag, parent ) for ( child_tag, parent ) in itertools.product( child_tags, parents ) ]

            ClientGUIMenus.AppendMenuItem( menu, 'detach all children from this combination', 'Remove every relation between these children and these parents.', self._EnterPairsOnlyRemove, all_pairs )


    # --- drag and drop ---

    def _HandleDrop( self, dragged_tag, target_item ):

        if target_item is None or target_item.data( 0, ROLE_KIND ) != HXTagParentsTree.KIND_TAG:

            return

        target_tag = target_item.data( 0, ROLE_TAG )

        if not dragged_tag or dragged_tag == target_tag:

            return

        menu = ClientGUIMenus.GenerateMenu( self )

        ClientGUIMenus.AppendMenuItem( menu, f'make {dragged_tag} a child of {target_tag}', f'Add the relation {dragged_tag} -> {target_tag}.', self._DropAddRelation, dragged_tag, target_tag )
        ClientGUIMenus.AppendMenuItem( menu, f'make {dragged_tag} a parent of {target_tag}', f'Add the relation {target_tag} -> {dragged_tag}.', self._DropAddRelation, target_tag, dragged_tag )
        ClientGUIMenus.AppendMenuItem( menu, f'move {dragged_tag} under {target_tag} (replace its parents)', f'Re-parent {dragged_tag} onto {target_tag}, removing its current parents.', self._DropMoveUnder, dragged_tag, target_tag )

        ClientGUICore.core.PopupMenu( self, menu )


    def _DropAddRelation( self, child, parent ):

        self._parent_action_context.EnterPairs( self, [ ( child, parent ) ], only_add = True )


    def _DropMoveUnder( self, child, new_parent ):

        pairs = [ ( child, new_parent ) ]

        if self._tree_data is not None:

            for old_parent in self._tree_data.parents_of.get( child, () ):

                if old_parent != new_parent:

                    pairs.append( ( child, old_parent ) )

        self._parent_action_context.EnterPairs( self, pairs )


    # --- edit actions ---

    def _Detach( self, child, parent ):

        self._parent_action_context.EnterPairs( self, [ ( child, parent ) ] )


    def _DetachFromAll( self, child ):

        if self._tree_data is None:

            return

        pairs = [ ( child, parent ) for parent in self._tree_data.parents_of.get( child, () ) ]

        if pairs:

            self._parent_action_context.EnterPairs( self, pairs )


    def _EnterPairsOnlyRemove( self, pairs ):

        self._parent_action_context.EnterPairs( self, pairs )


    def _OpenTagWiki( self, tag ):

        from hx.ui import HXUIActions

        HXUIActions.LaunchTagWikiPage( self, tag )


    def _OpenSearchPage( self, tag ):

        try:

            from hydrus.client import ClientLocation
            from hydrus.client.search import ClientSearchFileSearchContext
            from hydrus.client.search import ClientSearchPredicate
            from hydrus.client.search import ClientSearchTagContext

            predicates = [ ClientSearchPredicate.Predicate( ClientSearchPredicate.PREDICATE_TYPE_TAG, value = tag, inclusive = True ) ]

            location_context = ClientLocation.LocationContext.STATICCreateSimple( CC.COMBINED_LOCAL_FILE_DOMAINS_SERVICE_KEY )

            tag_context = ClientSearchTagContext.TagContext( service_key = self._service_key )

            file_search_context = ClientSearchFileSearchContext.FileSearchContext(
                location_context = location_context,
                tag_context = tag_context,
                predicates = predicates
            )

            gui = CG.client_controller.gui

            if gui is not None and hasattr( gui, 'NewPageQueryFileSearchContext' ):

                gui.NewPageQueryFileSearchContext( file_search_context, page_name = 'tag parents' )

            else:

                CG.client_controller.pub( 'new_page_query', location_context, initial_predicates = predicates )

        except Exception as e:

            ClientGUIDialogsMessage.ShowCritical( self, 'search failed', f'Could not open the search page: {e}' )


    def _CopyTag( self, tag ):

        CG.client_controller.pub( 'clipboard', 'text', tag )


    # --- expand / collapse ---

    def _ExpandAll( self ):

        self._tree.expandAll()


    def _CollapseAll( self ):

        self._tree.collapseAll()


    # --- import / export (same child-parent line-pair format as before) ---

    def _ShowImportMenu( self ):

        menu = ClientGUIMenus.GenerateMenu( self )

        ClientGUIMenus.AppendMenuItem( menu, 'from clipboard', 'Load parent pairs from text in your clipboard.', self._ImportFromClipboard )
        ClientGUIMenus.AppendMenuItem( menu, 'from .txt file', 'Load parent pairs from a .txt file.', self._ImportFromTXT )

        ClientGUICore.core.PopupMenu( self, menu )


    def _ShowExportMenu( self ):

        menu = ClientGUIMenus.GenerateMenu( self )

        ClientGUIMenus.AppendMenuItem( menu, 'to clipboard', 'Save the current relations to your clipboard.', self._ExportToClipboard )
        ClientGUIMenus.AppendMenuItem( menu, 'to .txt file', 'Save the current relations to a .txt file.', self._ExportToTXT )

        ClientGUICore.core.PopupMenu( self, menu )


    def _DeserialiseImportString( self, import_string ):

        tags = HydrusText.DeserialiseNewlinedTexts( import_string )

        if len( tags ) % 2 == 1:

            ClientGUIDialogsMessage.ShowInformation( self, 'Uneven number of tags in clipboard!' )

        pairs = []

        for i in range( len( tags ) // 2 ):

            try:

                pair = (
                    HydrusTags.CleanTag( tags[ 2 * i ] ),
                    HydrusTags.CleanTag( tags[ ( 2 * i ) + 1 ] )
                )

            except Exception:

                continue

            pairs.append( pair )

        return HydrusLists.DedupeList( pairs )


    def _ImportFromClipboard( self ):

        try:

            raw_text = CG.client_controller.GetClipboardText()

        except HydrusExceptions.DataMissing as e:

            ClientGUIDialogsMessage.ShowCritical( self, 'Problem importing!', str( e ) )

            return

        try:

            pairs = self._DeserialiseImportString( raw_text )

            self._parent_action_context.EnterPairs( self, pairs, only_add = True )

        except Exception as e:

            ClientGUIDialogsQuick.PresentClipboardParseError( self, raw_text, 'Lines of child-parent line-pairs', e )


    def _ImportFromTXT( self ):

        with ClientGUIDialogsFiles.FileDialog( self, 'Select the file to import.', acceptMode = QW.QFileDialog.AcceptMode.AcceptOpen ) as dlg:

            if dlg.exec() != QW.QDialog.DialogCode.Accepted:

                return

            else:

                path = dlg.GetPath()

        with open( path, 'r', encoding = 'utf-8' ) as f:

            import_string = f.read()

        pairs = self._DeserialiseImportString( import_string )

        self._parent_action_context.EnterPairs( self, pairs, only_add = True )


    def _GetExportString( self ):

        tags = []

        for ( child, parent ) in self._all_pairs:

            tags.append( child )
            tags.append( parent )

        return '\n'.join( tags )


    def _ExportToClipboard( self ):

        CG.client_controller.pub( 'clipboard', 'text', self._GetExportString() )


    def _ExportToTXT( self ):

        with ClientGUIDialogsFiles.FileDialog( self, 'Set the export path.', default_filename = 'parents.txt', acceptMode = QW.QFileDialog.AcceptMode.AcceptSave, fileMode = QW.QFileDialog.FileMode.AnyFile ) as dlg:

            if dlg.exec() == QW.QDialog.DialogCode.Accepted:

                with open( dlg.GetPath(), 'w', encoding = 'utf-8' ) as f:

                    f.write( self._GetExportString() )


    # --- manage panel plumbing ---

    def GetServiceKey( self ):

        return self._service_key


    def GetContentUpdates( self ):

        return ( self._service_key, self._parent_action_context.GetContentUpdates() )


    def HasUncommittedPair( self ):

        if len( self._quick_children ) > 0 or len( self._quick_parents ) > 0:

            return True

        # the two-pane workspace counts as uncommitted when both sides
        # are staged (the same rule the old dialog used)

        return len( self._ws_children.GetTags() ) > 0 and len( self._ws_parents.GetTags() ) > 0


    def SetTagBoxFocus( self ):

        if self._current_view_mode == VIEW_MODE_TWOPANE:

            if len( self._ws_children.GetTags() ) == 0:

                self._ws_children_input.setFocus( QC.Qt.FocusReason.OtherFocusReason )

            else:

                self._ws_parents_input.setFocus( QC.Qt.FocusReason.OtherFocusReason )

            return

        if len( self._quick_children ) == 0:

            self._child_input.setFocus( QC.Qt.FocusReason.OtherFocusReason )

        else:

            self._parent_input.setFocus( QC.Qt.FocusReason.OtherFocusReason )



class ManageTagParentsTree( ClientGUIScrolledPanels.ManagePanel ):
    """The replacement 'manage tag parents' panel: one tree page per tag service."""

    def __init__( self, parent, tags = None ):

        super().__init__( parent )

        if CG.client_controller.new_options.GetBoolean( 'use_listbook_for_tag_service_panels' ):

            self._tag_services = ClientGUIListBook.ListBook( self )

        else:

            self._tag_services = ClientGUICommon.BetterNotebook( self )

        default_tag_service_key = CG.client_controller.new_options.GetKey( 'default_tag_service_tab' )

        services = list( CG.client_controller.services_manager.GetServices( ( HC.LOCAL_TAG, ) ) )

        services.extend( CG.client_controller.services_manager.GetServices( ( HC.TAG_REPOSITORY, ) ) )

        for service in services:

            name = service.GetName()
            service_key = service.GetServiceKey()

            page = _ServicePage( self._tag_services, service_key, tags )

            self._tag_services.addTab( page, name )

            if service_key == default_tag_service_key:

                CG.client_controller.CallAfterQtSafe( self._tag_services, self._tag_services.setCurrentWidget, page )

        vbox = QP.VBoxLayout()

        QP.AddToLayout( vbox, self._tag_services, CC.FLAGS_EXPAND_BOTH_WAYS )

        self.widget().setLayout( vbox )

        self._tag_services.currentChanged.connect( self._SaveDefaultTagServiceKey )


    def _SaveDefaultTagServiceKey( self ):

        if CG.client_controller.new_options.GetBoolean( 'save_default_tag_service_tab_on_change' ):

            current_page = self._tag_services.currentWidget()

            if current_page is not None:

                CG.client_controller.new_options.SetKey( 'default_tag_service_tab', current_page.GetServiceKey() )


    def _SetSearchFocus( self ):

        current_page = self._tag_services.currentWidget()

        if current_page is not None:

            current_page.SetTagBoxFocus()


    def CommitChanges( self ):

        content_update_package = ClientContentUpdates.ContentUpdatePackage()

        for page in self._tag_services.GetPages():

            ( service_key, content_updates ) = page.GetContentUpdates()

            content_update_package.AddContentUpdates( service_key, content_updates )

        if content_update_package.HasContent():

            CG.client_controller.Write( 'content_updates', content_update_package )


    def UserIsOKToOK( self ):

        for page in self._tag_services.GetPages():

            if page.HasUncommittedPair():

                message = 'Are you sure you want to OK? You still have tags staged in a quick-add row (they have not been entered as relations).'

                result = ClientGUIDialogsQuick.GetYesNo( self, message )

                if result != QW.QDialog.DialogCode.Accepted:

                    return False

                return True

        return True
