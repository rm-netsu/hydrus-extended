# Hydrus Extended — WTFPL

"""The 'manage key-value metadata' dialog (for the current media selection).

Left: a hierarchical tree of the keys present on the selection (filterable)
with the current value shown right next to every key.

Right: a type-specific value editor (spinner / datetime picker / uuid
generator / ... depending on the chosen type) with a live parse preview.
Picking a key loads its current value into the editor.

Single file: the tree reads like a table of everything this file has set,
'set value' / 'remove value' write just this file.

Multiple files: the tree shows per-key coverage counts and value summaries
(one shared value or 'n distinct values'), 'set for all n files' /
'remove from all n files' write every selected file at once.

Copy and paste (0.7.0) move keys and values through the clipboard:
'copy' takes the selected key, 'copy all' every key the selection
agrees on one value for (keys with mixed values are skipped and
reported), 'paste' reads both the copy format (exact types) and plain
'key: value' lines and writes them to every selected file.

The dialog has no ok/cancel -- changes are applied immediately and the
tree refreshes itself from kvmeta change events. Close it whenever you like.
"""

from qtpy import QtCore as QC
from qtpy import QtWidgets as QW

from hydrus.client import ClientConstants as CC
from hydrus.client import ClientGlobals as CG
from hydrus.client.gui import ClientGUIDialogsMessage
from hydrus.client.gui import ClientGUIDialogsQuick
from hydrus.client.gui import ClientGUIFunctions
from hydrus.client.gui import QtPorting as QP
from hydrus.client.gui.panels import ClientGUIScrolledPanels
from hydrus.client.gui.widgets import ClientGUICommon

from hx import HXBootstrap
from hx.services.kvmeta import KVClipboard
from hx.services.kvmeta import KVTypes
from hx.ui import HXKVValueEditors

TREE_ROLE_FULL_KEY = QC.Qt.ItemDataRole.UserRole


class ManageKVMetaPanel( ClientGUIScrolledPanels.ResizingScrolledPanel ):

    def __init__( self, parent, kvmeta_service, hashes ):

        super().__init__( parent )

        self._kvmeta = kvmeta_service
        self._hashes = set( hashes )

        self._single_file = len( self._hashes ) == 1

        # key -> { 'file_count': int, 'distinct': [(display, count)],
        #          'types': set, 'value_counts': {}, 'sample_by_display': { display: KVValue } }
        self._key_stats: dict[ str, dict ] = {}
        self._current_key: str | None = None
        self._updating_editor = False

        # every key this dialog has ever shown; removed keys linger as
        # '(not set)' rows instead of vanishing (and yanking the selection
        # out from under the user) -- see _RefreshData
        self._known_keys: set[ str ] = set()

        manager = HXBootstrap.GetManager()
        manager.AddKVMetaListener( self._KVMetaChanged )

        #

        self._info_label = ClientGUICommon.BetterStaticText( self, '' )
        self._info_label.setWordWrap( True )

        self._filter = QW.QLineEdit( self )
        self._filter.setPlaceholderText( 'filter keys' )
        self._filter.textChanged.connect( self._PopulateTree )

        self._tree = QW.QTreeWidget( self )
        self._tree.setColumnCount( 2 )
        self._tree.setHeaderLabels( [ 'key', 'value' ] )
        self._tree.setSelectionMode( QW.QAbstractItemView.SelectionMode.SingleSelection )
        self._tree.itemSelectionChanged.connect( self._SelectionChanged )

        ( min_width, min_height ) = ClientGUIFunctions.ConvertTextToPixels( self._tree, ( 52, 20 ) )

        self._tree.setMinimumSize( min_width, min_height )

        ( key_col_width, discard ) = ClientGUIFunctions.ConvertTextToPixels( self._tree, ( 30, 20 ) )

        self._tree.setColumnWidth( 0, key_col_width )

        self._add_key_button = ClientGUICommon.BetterButton( self, 'add key', self._AddKey )
        self._add_key_button.setToolTip( ClientGUIFunctions.WrapToolTip( 'Add a new key; pick its type in the value editor on the right.' ) )
        self._refresh_button = ClientGUICommon.BetterButton( self, 'refresh', self._RefreshData )

        self._copy_button = ClientGUICommon.BetterButton( self, 'copy', self._CopySelected )
        self._copy_button.setToolTip( ClientGUIFunctions.WrapToolTip( 'Copy the selected key and its value to the clipboard (the exact, typed format).' ) )
        self._copy_all_button = ClientGUICommon.BetterButton( self, 'copy all', self._CopyAll )
        self._copy_all_button.setToolTip( ClientGUIFunctions.WrapToolTip( 'Copy every key the selection agrees on one value for. Keys with mixed values across the files are skipped.' ) )
        self._paste_button = ClientGUICommon.BetterButton( self, 'paste', self._PasteClicked )
        self._paste_button.setToolTip( ClientGUIFunctions.WrapToolTip( 'Paste keys and values from the clipboard (the copy format, or plain "key: value" lines) onto every selected file.' ) )

        #

        self._current_key_label = ClientGUICommon.BetterStaticText( self, 'no key selected' )
        self._current_key_label.setWordWrap( True )

        self._type_choice = ClientGUICommon.BetterChoice( self )

        for type_name in KVTypes.GetTypeNames():

            self._type_choice.addItem( type_name, KVTypes.NAME_TYPE_LOOKUP[ type_name ] )

        self._type_choice.currentIndexChanged.connect( self._TypeChanged )

        self._editor_stack = HXKVValueEditors.KVValueEditorStack( self )
        self._editor_stack.setEnabled( False )
        self._editor_stack.valueEdited.connect( self._UpdatePreview )

        ( min_width, min_height ) = ClientGUIFunctions.ConvertTextToPixels( self._editor_stack, ( 40, 5 ) )

        self._editor_stack.setMinimumSize( min_width, min_height )

        self._preview_label = ClientGUICommon.BetterStaticText( self, '' )
        self._preview_label.setWordWrap( True )

        self._selection_value_info = ClientGUICommon.BetterStaticText( self, '' )
        self._selection_value_info.setWordWrap( True )

        if self._single_file:

            set_label = 'set value'
            remove_label = 'remove value'
            set_tooltip = 'Write this value to the selected file.'

        else:

            num_files = len( self._hashes )

            set_label = f'set for all {num_files} files'
            remove_label = f'remove from all {num_files} files'
            set_tooltip = 'Write this value to every selected file, overwriting what is there now.'

        self._set_button = ClientGUICommon.BetterButton( self, set_label, self._SetClicked )
        self._set_button.setToolTip( ClientGUIFunctions.WrapToolTip( set_tooltip ) )
        self._remove_button = ClientGUICommon.BetterButton( self, remove_label, self._RemoveClicked )

        #

        key_help = ClientGUICommon.BetterStaticText( self, 'keys are hierarchical, dotted, lowercase: domain.sub-domain.property.specific' )
        key_help.setWordWrap( True )

        #

        keys_box = ClientGUICommon.StaticBox( self, 'keys on selection' )

        keys_col = QP.VBoxLayout()

        QP.AddToLayout( keys_col, self._filter, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( keys_col, self._tree, CC.FLAGS_EXPAND_BOTH_WAYS )

        keys_row = QP.HBoxLayout()

        QP.AddToLayout( keys_row, self._add_key_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( keys_row, self._refresh_button, CC.FLAGS_CENTER_PERPENDICULAR )

        QP.AddToLayout( keys_col, keys_row, CC.FLAGS_ON_RIGHT )

        keys_clipboard_row = QP.HBoxLayout()

        QP.AddToLayout( keys_clipboard_row, self._copy_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( keys_clipboard_row, self._copy_all_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( keys_clipboard_row, self._paste_button, CC.FLAGS_CENTER_PERPENDICULAR )

        QP.AddToLayout( keys_col, keys_clipboard_row, CC.FLAGS_ON_RIGHT )

        keys_box.Add( keys_col, CC.FLAGS_EXPAND_BOTH_WAYS )

        #

        editor_box = ClientGUICommon.StaticBox( self, 'value' )

        editor_grid = QW.QGridLayout()

        editor_grid.addWidget( ClientGUICommon.BetterStaticText( editor_box, 'key' ), 0, 0 )
        editor_grid.addWidget( self._current_key_label, 0, 1 )
        editor_grid.addWidget( ClientGUICommon.BetterStaticText( editor_box, 'type' ), 1, 0 )
        editor_grid.addWidget( self._type_choice, 1, 1 )
        editor_grid.addWidget( ClientGUICommon.BetterStaticText( editor_box, 'value' ), 2, 0 )
        editor_grid.addWidget( self._editor_stack, 2, 1 )
        editor_grid.addWidget( self._preview_label, 3, 1 )

        editor_grid.setRowStretch( 2, 1 )

        editor_box.Add( editor_grid, CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )

        editor_box.Add( self._selection_value_info, CC.FLAGS_EXPAND_PERPENDICULAR )

        editor_button_row = QP.HBoxLayout()

        QP.AddToLayout( editor_button_row, self._set_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( editor_button_row, self._remove_button, CC.FLAGS_CENTER_PERPENDICULAR )

        editor_box.Add( editor_button_row, CC.FLAGS_ON_RIGHT )

        #

        vbox = QP.VBoxLayout()

        QP.AddToLayout( vbox, self._info_label, CC.FLAGS_EXPAND_PERPENDICULAR )

        hbox = QP.HBoxLayout()

        QP.AddToLayout( hbox, keys_box, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( hbox, editor_box, CC.FLAGS_EXPAND_BOTH_WAYS )

        QP.AddToLayout( vbox, hbox, CC.FLAGS_EXPAND_SIZER_BOTH_WAYS )

        QP.AddToLayout( vbox, key_help, CC.FLAGS_EXPAND_PERPENDICULAR )

        self.widget().setLayout( vbox )

        #

        self._RefreshData()

        ClientGUIFunctions.SetFocusLater( self._tree )


    def CleanBeforeDestroy( self ):

        manager = HXBootstrap.GetManager()

        if manager is not None:

            manager.RemoveKVMetaListener( self._KVMetaChanged )


    # --- data ---

    def _RefreshData( self ):

        hashes_to_values = self._kvmeta.GetAllForHashes( self._hashes )

        key_stats: dict[ str, dict ] = {}

        for ( hash_bytes, values ) in hashes_to_values.items():

            for ( key, kv_value ) in values.items():

                stats = key_stats.setdefault( key, { 'file_count' : 0, 'value_counts' : {}, 'types' : set(), 'sample_by_display' : {} } )

                stats[ 'file_count' ] += 1
                stats[ 'types' ].add( kv_value.value_type )

                display = kv_value.ToDisplayString()

                stats[ 'value_counts' ][ display ] = stats[ 'value_counts' ].get( display, 0 ) + 1

                stats[ 'sample_by_display' ].setdefault( display, kv_value )

        for stats in key_stats.values():

            stats[ 'distinct' ] = sorted( stats[ 'value_counts' ].items(), key = lambda item: -item[ 1 ] )

        for key in self._known_keys:

            if key not in key_stats:

                key_stats[ key ] = { 'file_count' : 0, 'distinct' : [], 'types' : set(), 'value_counts' : {}, 'sample_by_display' : {} }

        self._known_keys.update( key_stats.keys() )

        self._key_stats = key_stats

        num_present = sum( 1 for stats in key_stats.values() if stats[ 'file_count' ] > 0 )

        if self._single_file:

            self._info_label.setText( f'1 file selected, {num_present} key(s) present. pick a key to load its current value into the editor.' )

        else:

            self._info_label.setText( f'{len( self._hashes )} files in this selection, {num_present} key(s) present. set/remove writes every selected file.' )

        self._PopulateTree()

        self._UpdateEditor()


    def _PopulateTree( self ):

        filter_text = self._filter.text().strip().lower()

        previously_selected = self._current_key

        self._tree.clear()

        root = self._tree.invisibleRootItem()

        node_for_prefix: dict[ str, QW.QTreeWidgetItem ] = {}

        single = self._single_file
        num_hashes = len( self._hashes )

        for key in sorted( self._key_stats.keys() ):

            if filter_text and filter_text not in key:

                continue

            segments = key.split( '.' )

            for depth in range( 1, len( segments ) ):

                prefix = '.'.join( segments[ : depth ] )

                if prefix not in node_for_prefix:

                    node = QW.QTreeWidgetItem( [ segments[ depth - 1 ] ] )

                    parent = node_for_prefix.get( '.'.join( segments[ : depth - 1 ] ), root )

                    parent.addChild( node )

                    node_for_prefix[ prefix ] = node

            stats = self._key_stats[ key ]

            distinct = stats[ 'distinct' ]

            if single:

                leaf_label = segments[ -1 ]

                value_display = distinct[ 0 ][ 0 ] if distinct else '(not set)'

                tooltip = f'{key} = {value_display}' if distinct else f'{key} -- not set on this file'

            else:

                leaf_label = f"{segments[ -1 ]} ({stats[ 'file_count' ]})"

                if not distinct:

                    value_display = '(not set)'

                elif len( distinct ) == 1:

                    value_display = distinct[ 0 ][ 0 ]

                else:

                    value_display = f"{len( distinct )} distinct values"

                tooltip = f"{key} -- {stats[ 'file_count' ]} of {num_hashes} file(s), {len( distinct )} distinct value(s)"

            leaf = QW.QTreeWidgetItem( [ leaf_label, value_display ] )

            leaf.setData( 0, TREE_ROLE_FULL_KEY, key )

            leaf.setToolTip( 0, ClientGUIFunctions.WrapToolTip( tooltip ) )
            leaf.setToolTip( 1, ClientGUIFunctions.WrapToolTip( tooltip ) )

            parent = node_for_prefix.get( '.'.join( segments[ : -1 ] ), root )

            parent.addChild( leaf )

        self._tree.expandAll()

        if previously_selected is not None:

            self._SelectKey( previously_selected )


    def _SelectKey( self, key: str ):

        iterator = QW.QTreeWidgetItemIterator( self._tree )

        while iterator.value() is not None:

            item = iterator.value()

            if item.data( 0, TREE_ROLE_FULL_KEY ) == key:

                # setCurrentItem, not setSelected: setSelected accumulates
                # (the old selection stays and _GetSelectedKey keeps
                # returning it), while setCurrentItem properly replaces

                self._tree.setCurrentItem( item )

                self._tree.scrollToItem( item, QW.QAbstractItemView.ScrollHint.PositionAtCenter )

                return

            iterator += 1

        self._current_key = None

        self._UpdateEditor()


    def _GetSelectedKey( self ):

        selected = self._tree.selectedItems()

        if not selected:

            return None

        key = selected[ 0 ].data( 0, TREE_ROLE_FULL_KEY )

        if key is None:

            return None

        return key


    # --- editor ---

    def _SelectionChanged( self ):

        self._current_key = self._GetSelectedKey()

        self._UpdateEditor()


    def _TypeChanged( self, index ):

        if self._updating_editor:

            return

        value_type = self._type_choice.currentData()

        if value_type is None:

            return

        self._editor_stack.SetType( value_type )

        # the editors keep their text while hidden, so a value typed for
        # another type/key would leak back -- switching type starts clean

        self._editor_stack.Clear()

        self._UpdatePreview()


    def _UpdateEditor( self ):

        key = self._current_key

        editor_enabled = key is not None

        self._current_key_label.setText( key if editor_enabled else 'no key selected' )

        self._type_choice.setEnabled( editor_enabled )
        self._editor_stack.setEnabled( editor_enabled )
        self._set_button.setEnabled( editor_enabled )
        self._remove_button.setEnabled( editor_enabled )

        if not editor_enabled:

            self._preview_label.setText( '' )
            self._selection_value_info.setText( '' )

            return

        self._updating_editor = True

        try:

            stats = self._key_stats.get( key )

            prefill: KVTypes.KVValue | None = None

            if stats is not None and stats[ 'file_count' ] > 0:

                distinct = stats[ 'distinct' ]

                if self._single_file:

                    # the one file's actual value

                    prefill = stats[ 'sample_by_display' ].get( distinct[ 0 ][ 0 ] )

                elif len( distinct ) == 1:

                    # every file that has the key shares one value -- offer it

                    prefill = stats[ 'sample_by_display' ].get( distinct[ 0 ][ 0 ] )

            if prefill is not None:

                self._type_choice.SetValue( prefill.value_type )

                self._editor_stack.SetType( prefill.value_type )
                self._editor_stack.SetValue( prefill )

            else:

                if stats is not None and stats[ 'types' ]:

                    self._type_choice.SetValue( sorted( stats[ 'types' ], key = int )[ 0 ] )

                    self._editor_stack.SetType( self._type_choice.currentData() )

                self._editor_stack.Clear()

            self._selection_value_info.setText( self._GetSelectionInfoText( key, stats ) )

        finally:

            self._updating_editor = False

        self._UpdatePreview()


    def _GetSelectionInfoText( self, key, stats ):

        num_hashes = len( self._hashes )

        if stats is None or stats[ 'file_count' ] == 0:

            return 'no file in this selection has this key yet'

        file_count = stats[ 'file_count' ]
        distinct = stats[ 'distinct' ]

        if self._single_file:

            info = f'this file: {distinct[ 0 ][ 0 ]}'

        elif len( distinct ) == 1:

            ( display, count ) = distinct[ 0 ]

            info = f'{file_count} of {num_hashes} selected file(s) have this key, all set to: {display}'

        else:

            summary = ', '.join( f'{display} x{count}' for ( display, count ) in distinct[ : 6 ] )

            if len( distinct ) > 6:

                summary += ', ...'

            info = f'{file_count} of {num_hashes} selected file(s) have this key; distinct values: {summary}'

        if len( stats[ 'types' ] ) > 1:

            info += ' (mixed value types!)'

        return info


    def _UpdatePreview( self ):

        if self._current_key is None:

            self._preview_label.setText( '' )

            return

        try:

            kv_value = self._editor_stack.GetValue()

            self._preview_label.setText( f'parsed ok: {kv_value.ToDisplayString()}' )

        except KVTypes.KVValueTypeError as e:

            if self._editor_stack.IsEmpty():

                self._preview_label.setText( '' )

            else:

                self._preview_label.setText( f'cannot parse: {e}' )

        except Exception as e:

            self._preview_label.setText( f'cannot parse: {e}' )


    # --- actions ---

    def _SetClicked( self ):

        key = self._current_key

        if key is None:

            return

        try:

            kv_value = self._editor_stack.GetValue()

        except KVTypes.KVValueTypeError as e:

            ClientGUIDialogsMessage.ShowWarning( self, f'Cannot set value: {e}' )

            return

        except Exception as e:

            ClientGUIDialogsMessage.ShowWarning( self, f'Cannot set value: {e}' )

            return

        self._kvmeta.SetValues( self._hashes, key, kv_value )


    def _RemoveClicked( self ):

        key = self._current_key

        if key is None:

            return

        if not self._single_file:

            result = ClientGUIDialogsQuick.GetYesNo(
                self,
                f'Remove \'{key}\' from all {len( self._hashes )} selected files?',
                yes_label = 'remove',
                no_label = 'forget it'
            )

            if result != QW.QDialog.DialogCode.Accepted:

                return

        self._kvmeta.RemoveValues( self._hashes, key )


    def _AddKey( self ):

        try:

            key_text = ClientGUIDialogsQuick.EnterText( self, 'Enter the new key:', default = '', allow_blank = False, min_char_width = 48 )

        except Exception:

            return

        try:

            key = KVTypes.ValidateAndNormaliseKey( key_text )

        except KVTypes.KVKeyError as e:

            ClientGUIDialogsMessage.ShowWarning( self, str( e ) )

            return

        if key not in self._key_stats:

            self._key_stats[ key ] = { 'file_count' : 0, 'distinct' : [], 'types' : set(), 'value_counts' : {}, 'sample_by_display' : {} }

        self._known_keys.add( key )

        self._PopulateTree()

        self._SelectKey( key )

        ClientGUIFunctions.SetFocusLater( self._editor_stack.currentWidget() )


    # --- clipboard: copy / paste keys and values (0.7.0) ---

    def _GetCopyableValueFor( self, key ):
        """The one value a copy can take for `key`, or None.

        Single file: its value. Several files: the value when every file
        that has the key agrees on it; None when the values are mixed
        (a copy must never silently pick one file's value) or when no
        file in the selection has the key at all.
        """

        stats = self._key_stats.get( key )

        if stats is None or stats[ 'file_count' ] == 0:

            return None

        distinct = stats[ 'distinct' ]

        if self._single_file or len( distinct ) == 1:

            return stats[ 'sample_by_display' ].get( distinct[ 0 ][ 0 ] )

        return None


    def _CopyEntriesToClipboard( self, entries, skipped_mixed: list ) -> None:

        text = KVClipboard.EntriesToText( entries )

        CG.client_controller.pub( 'clipboard', 'text', text )

        message = f'{len( entries )} key(s) with values copied to the clipboard.'

        if skipped_mixed:

            preview = ', '.join( skipped_mixed[ : 8 ] )

            if len( skipped_mixed ) > 8:

                preview += f', ... (+{len( skipped_mixed ) - 8} more)'

            message += f'\n{len( skipped_mixed )} key(s) were skipped (the selection has several distinct values for them): {preview}'

        ClientGUIDialogsMessage.ShowInformation( self, message )


    def _CopySelected( self ):
        """Copy the selected key and its value."""

        key = self._current_key

        if key is None:

            ClientGUIDialogsMessage.ShowInformation( self, 'Pick a key first.' )

            return

        kv_value = self._GetCopyableValueFor( key )

        if kv_value is None:

            stats = self._key_stats.get( key )

            if stats is not None and stats[ 'file_count' ] > 0:

                ClientGUIDialogsMessage.ShowInformation(
                    self,
                    f'The selection has several distinct values for \'{key}\' -- copy from a single file, or use \'copy all\' (it skips mixed keys).'
                )

            else:

                ClientGUIDialogsMessage.ShowInformation( self, f'No file in this selection has a value for \'{key}\' -- nothing to copy.' )

            return

        self._CopyEntriesToClipboard( [ ( key, kv_value ) ], [] )


    def _CopyAll( self ):
        """Bulk copy: every key the selection agrees on one value for."""

        entries = []
        skipped_mixed = []

        for key in sorted( self._key_stats.keys() ):

            kv_value = self._GetCopyableValueFor( key )

            if kv_value is not None:

                entries.append( ( key, kv_value ) )

            elif self._key_stats[ key ][ 'file_count' ] > 0:

                skipped_mixed.append( key )

        if not entries:

            ClientGUIDialogsMessage.ShowInformation( self, 'No copyable key/value pairs on this selection.' )

            return

        self._CopyEntriesToClipboard( entries, skipped_mixed )


    def _PasteClicked( self ):
        """Paste keys and values onto every selected file."""

        try:

            clipboard_text = CG.client_controller.GetClipboardText()

        except Exception as e:

            ClientGUIDialogsMessage.ShowWarning( self, f'Could not read the clipboard: {e}' )

            return

        ( entries, problems ) = KVClipboard.TextToEntries( clipboard_text )

        if not entries:

            problem_text = '\n'.join( problems[ : 8 ] ) if problems else 'the clipboard holds no kvmeta data'

            ClientGUIDialogsMessage.ShowWarning( self, f'Nothing to paste.\n\n{problem_text}' )

            return

        num_files = len( self._hashes )

        message = f'Paste {len( entries )} key(s) onto {num_files} selected file(s)?\nExisting values for those keys are overwritten.'

        if problems:

            problem_text = '\n'.join( problems[ : 8 ] )

            if len( problems ) > 8:

                problem_text += f'\n... (+{len( problems ) - 8} more)'

            message += f'\n\n{len( problems )} clipboard line(s) could not be read and will be skipped:\n{problem_text}'

        result = ClientGUIDialogsQuick.GetYesNo( self, message, yes_label = 'paste', no_label = 'forget it' )

        if result != QW.QDialog.DialogCode.Accepted:

            return

        for ( key, kv_value ) in entries:

            self._kvmeta.SetValues( self._hashes, key, kv_value )

        ClientGUIDialogsMessage.ShowInformation( self, f'Pasted {len( entries )} key(s) onto {num_files} file(s).' )


    # --- events from the db worker (marshaled to the gui thread) ---

    def _KVMetaChanged( self, hashes ):

        if not self.isVisible():

            return

        if hashes is not None and not self._hashes.intersection( hashes ):

            return

        self._RefreshData()
