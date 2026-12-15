# Hydrus Extended — WTFPL

"""The global KVMeta browser dialog.

A filterable, flat table of every key in the kvmeta database with file
counts and distinct value counts, plus maintenance actions: delete keys,
inspect distinct values, copy key names (selected, or all visible under
the filter) and file hashes, export/import JSON, purge entries whose
files the client no longer knows about.

The keys-and-values copy/paste itself lives in the manage dialog (it
writes to a file selection); this browser's clipboard is key names.
"""

import json
import os

from qtpy import QtCore as QC
from qtpy import QtWidgets as QW

from hydrus.client import ClientConstants as CC
from hydrus.client import ClientGlobals as CG
from hydrus.client.gui import ClientGUIDialogsFiles
from hydrus.client.gui import ClientGUIDialogsMessage
from hydrus.client.gui import ClientGUIDialogsQuick
from hydrus.client.gui import ClientGUIFunctions
from hydrus.client.gui import ClientGUITopLevelWindowsPanels
from hydrus.client.gui import QtPorting as QP
from hydrus.client.gui.panels import ClientGUIScrolledPanels
from hydrus.client.gui.widgets import ClientGUICommon

from hx import HXBootstrap
from hx.services.kvmeta import KVTypes
from hx.ui import HXUISettings

TREE_ROLE_FULL_KEY = QC.Qt.ItemDataRole.UserRole


class KVMetaBrowserPanel( ClientGUIScrolledPanels.ResizingScrolledPanel ):

    def __init__( self, parent, kvmeta_service ):

        super().__init__( parent )

        self._kvmeta = kvmeta_service
        self._key_stats: list = []

        manager = HXBootstrap.GetManager()
        manager.AddKVMetaListener( self._KVMetaChanged )

        #

        self._filter = QW.QLineEdit( self )
        self._filter.setPlaceholderText( 'filter keys (substring)' )
        self._filter.textChanged.connect( self._PopulateList )

        self._tree = QW.QTreeWidget( self )
        self._tree.setColumnCount( 4 )
        self._tree.setHeaderLabels( [ 'key', 'type', 'files', 'distinct values' ] )
        self._tree.setRootIsDecorated( False )
        self._tree.setSelectionMode( QW.QAbstractItemView.SelectionMode.ExtendedSelection )
        self._tree.itemDoubleClicked.connect( lambda item, column: self._ShowValues() )

        ( min_width, min_height ) = ClientGUIFunctions.ConvertTextToPixels( self._tree, ( 96, 20 ) )

        self._tree.setMinimumSize( min_width, min_height )

        # 0.8.0: remembered column widths (per-key ui settings rows)

        HXUISettings.RestoreColumnWidths( self._tree, 'kvmeta_browser_column_widths_v1' )

        self._stats_label = ClientGUICommon.BetterStaticText( self, '' )
        self._stats_label.setWordWrap( True )

        self._refresh_button = ClientGUICommon.BetterButton( self, 'refresh', self._RefreshData )
        self._values_button = ClientGUICommon.BetterButton( self, 'show values', self._ShowValues )
        self._delete_button = ClientGUICommon.BetterButton( self, 'delete selected keys', self._DeleteSelected )
        self._copy_hashes_button = ClientGUICommon.BetterButton( self, 'copy hashes', self._CopyHashes )
        self._copy_keys_button = ClientGUICommon.BetterButton( self, 'copy keys', self._CopyKeys )
        self._export_button = ClientGUICommon.BetterButton( self, 'export json', self._Export )
        self._import_button = ClientGUICommon.BetterButton( self, 'import json', self._Import )
        self._purge_button = ClientGUICommon.BetterButton( self, 'purge orphaned entries', self._PurgeOrphans )

        #

        top_row = QP.HBoxLayout()

        QP.AddToLayout( top_row, self._filter, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( top_row, self._refresh_button, CC.FLAGS_CENTER_PERPENDICULAR )

        button_row_1 = QP.HBoxLayout()

        QP.AddToLayout( button_row_1, self._values_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( button_row_1, self._delete_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( button_row_1, self._copy_hashes_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( button_row_1, self._copy_keys_button, CC.FLAGS_CENTER_PERPENDICULAR )

        button_row_2 = QP.HBoxLayout()

        QP.AddToLayout( button_row_2, self._export_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( button_row_2, self._import_button, CC.FLAGS_CENTER_PERPENDICULAR )
        QP.AddToLayout( button_row_2, self._purge_button, CC.FLAGS_CENTER_PERPENDICULAR )

        vbox = QP.VBoxLayout()

        QP.AddToLayout( vbox, top_row, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( vbox, self._tree, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( vbox, button_row_1, CC.FLAGS_ON_RIGHT )
        QP.AddToLayout( vbox, button_row_2, CC.FLAGS_ON_RIGHT )
        QP.AddToLayout( vbox, self._stats_label, CC.FLAGS_EXPAND_PERPENDICULAR )

        self.widget().setLayout( vbox )

        #

        self._RefreshData()


    def CleanBeforeDestroy( self ):

        manager = HXBootstrap.GetManager()

        if manager is not None:

            manager.RemoveKVMetaListener( self._KVMetaChanged )

        # 0.8.0: the column widths the user leaves are remembered

        updates = {}

        HXUISettings.SaveColumnWidths( self._tree, 'kvmeta_browser_column_widths_v1', updates )

        HXUISettings.UpdateUISettings( updates )


    # --- data ---

    def _RefreshData( self ):

        self._key_stats = self._kvmeta.GetKeyStats()

        stats = self._kvmeta.GetStats()

        self._stats_label.setText(
            'kvmeta 0.1.0 -- {} key(s), {} file(s) with metadata, {} entr(y/ies) total. '
            'note: *.ext-service.db files are not part of hydrus\' own backups; export json or back them up yourself.'.format(
                stats[ 'num_keys' ], stats[ 'num_files' ], stats[ 'num_entries' ]
            )
        )

        self._PopulateList()


    def _PopulateList( self ):

        filter_text = self._filter.text().strip().lower()

        self._tree.clear()

        for stats in self._key_stats:

            key = stats.key

            if filter_text and filter_text not in key:

                continue

            type_names = ', '.join( sorted( KVTypes.TYPE_NAME_LOOKUP[ t ] for t in stats.types ) )

            item = QW.QTreeWidgetItem( [ key, type_names, str( stats.file_count ), str( stats.distinct_values ) ] )

            item.setData( 0, TREE_ROLE_FULL_KEY, key )

            self._tree.addTopLevelItem( item )


    def _GetSelectedKeys( self ) -> list:

        keys = []

        for item in self._tree.selectedItems():

            key = item.data( 0, TREE_ROLE_FULL_KEY )

            if key is not None:

                keys.append( key )

        return keys


    # --- actions ---

    def _ShowValues( self ):

        keys = self._GetSelectedKeys()

        if not keys:

            return

        key = keys[ 0 ]

        rows = self._kvmeta.GetDistinctValues( key )

        lines = [ f'{row.kv_value.ToDisplayString()}  x{row.count}' for row in rows[ : 512 ] ]

        if len( rows ) > 512:

            lines.append( f'... and {len( rows ) - 512} more' )

        HXShowText( self, f'distinct values for {key}', f'{len( rows )} distinct value(s):\n\n' + '\n'.join( lines ) )


    def _DeleteSelected( self ):

        keys = self._GetSelectedKeys()

        if not keys:

            return

        message = f'Delete these {len( keys )} key(s) and all their values from every file?'

        if len( keys ) <= 12:

            message += '\n\n' + ', '.join( keys[ : 12 ] )

        result = ClientGUIDialogsQuick.GetYesNo( self, message, yes_label = 'delete', no_label = 'forget it' )

        if result != QW.QDialog.DialogCode.Accepted:

            return

        self._kvmeta.RemoveKeysEverywhere( keys )


    def _CopyKeys( self ):
        """Copy key names to the clipboard: the selected keys, or every
        key currently visible under the filter (bulk) when nothing is
        selected."""

        keys = self._GetSelectedKeys()

        scope = 'selected'

        if not keys:

            filter_text = self._filter.text().strip().lower()

            keys = [
                stats.key for stats in self._key_stats
                if not filter_text or filter_text in stats.key
            ]

            scope = 'all visible'

        if not keys:

            ClientGUIDialogsMessage.ShowInformation( self, 'No keys to copy.' )

            return

        CG.client_controller.pub( 'clipboard', 'text', '\n'.join( sorted( keys ) ) )

        ClientGUIDialogsMessage.ShowInformation( self, f'{len( keys )} key name(s) ({scope}) copied to the clipboard.' )


    def _CopyHashes( self ):

        keys = self._GetSelectedKeys()

        if not keys:

            return

        hashes = set()

        for key in keys:

            hashes.update( self._kvmeta.FindHashes( key, 'exists' ) )

        if not hashes:

            ClientGUIDialogsMessage.ShowInformation( self, 'No files found for this key.' )

            return

        text = '\n'.join( hash_bytes.hex() for hash_bytes in sorted( hashes ) )

        CG.client_controller.pub( 'clipboard', 'text', text )

        ClientGUIDialogsMessage.ShowInformation( self, f'{len( hashes )} sha256 hashes (hex) copied to the clipboard.' )


    def _Export( self ):

        data = self._kvmeta.ExportAll()

        with ClientGUIDialogsFiles.FileDialog(
            self,
            'select where to export the kvmeta json',
            acceptMode = QW.QFileDialog.AcceptMode.AcceptSave,
            fileMode = QW.QFileDialog.FileMode.AnyFile,
            default_filename = 'kvmeta_export.json',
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

        num_files = len( data )
        num_entries = sum( len( entries ) for entries in data.values() )

        ClientGUIDialogsMessage.ShowInformation( self, f'Exported {num_entries} value(s) across {num_files} file(s) to:\n{path}' )


    def _Import( self ):

        with ClientGUIDialogsFiles.FileDialog(
            self,
            'select the kvmeta json to import',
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

        if not isinstance( data, dict ):

            ClientGUIDialogsMessage.ShowWarning( self, 'This file does not look like kvmeta export json.' )

            return

        num_files = len( data )

        result = ClientGUIDialogsQuick.GetYesNo(
            self,
            f'Import kvmeta data for {num_files} file(s)? Existing values for the same file+key are overwritten.',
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
                    'Imported {} value(s) across {} file(s).'.format(
                        import_result.get( 'imported_entries', 0 ),
                        import_result.get( 'imported_files', 0 )
                    )
                )

        self._kvmeta.ImportData( data, callback = callback )


    def _PurgeOrphans( self ):

        manager = HXBootstrap.GetManager()

        result = ClientGUIDialogsQuick.GetYesNo(
            self,
            'Delete kvmeta entries for files the client no longer knows about?\n\n'
            'This checks every stored hash against the hydrus database. Files that are simply deleted-to-trash keep their metadata.',
            yes_label = 'purge',
            no_label = 'forget it'
        )

        if result != QW.QDialog.DialogCode.Accepted:

            return

        with ClientGUICommon.BusyCursor():

            known_hashes = manager.GetKnownClientHashes()

        if not known_hashes:

            ClientGUIDialogsMessage.ShowInformation( self, 'Nothing to check against (or no stored hashes).' )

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
                    f'Purged {num_deleted} orphaned entr(ies).'
                )

        self._kvmeta.PurgeOrphanEntries( known_hashes, callback = callback )


    # --- events from the db worker (marshaled to the gui thread) ---

    def _KVMetaChanged( self, hashes ):

        if not self.isVisible():

            return

        self._RefreshData()


def HXShowText( win, title: str, text: str ):

    from hx.ui import HXUIActions

    HXUIActions.ShowTextDialog( win, title, 'hx_show_text_dialog', text )
