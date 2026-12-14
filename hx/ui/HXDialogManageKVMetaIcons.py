# Hydrus Extended — WTFPL

"""The 'manage kvmeta icon rules' dialog (menubar: extended -> kvmeta icon rules).

A rule is a kvmeta match plus an svg icon; every thumbnail whose stored
kvmeta value matches the rule draws that icon in its top-right overlay
row, under the rating rows (see hx.ui.HXKVMetaIcons).

Left: the ordered rules list (rules are evaluated top to bottom; every
matching rule's icon is drawn in one row). Right: the editor for the
selected rule --

- name: only a label for this list;
- match: the `hx.kvmeta:` predicate grammar without the prefix
  ('source.is-low-quality=true', 'rating.score>=8', 'meta.flag', ...),
  validated live against the real parser;
- shape: one of the stock shapes or 'custom svg...';
- svg: the icon itself, rendered live at 16/24/32 px next to the editor.

ok commits the whole list through HXKVMetaIcons.SetRules (a rule that
fails validation vetoes the close with a message instead of silently
vanishing); cancel forgets. The splitter position is remembered
between sessions.
"""

from qtpy import QtCore as QC
from qtpy import QtGui as QG
from qtpy import QtWidgets as QW

from hydrus.core import HydrusExceptions

from hydrus.client import ClientConstants as CC
from hydrus.client.gui import ClientGUIFunctions
from hydrus.client.gui import QtPorting as QP
from hydrus.client.gui.panels import ClientGUIScrolledPanels
from hydrus.client.gui.widgets import ClientGUICommon

from hx.ui import HXKVMetaIcons
from hx.ui import HXUISettings

CUSTOM_SHAPE = 'custom svg...'

PREVIEW_SIZES = ( 16, 24, 32 )

SPLITTER_KEY = 'kvmeta_icons_splitter'
SPLITTER_DEFAULT = [ 320, 420 ]

_INTRO_TEXT = 'A rule draws its icon on every thumbnail whose stored kvmeta value matches it (same grammar as an inclusive hx.kvmeta: search -- e.g. source.is-low-quality=true, rating.score>=8, meta.flag). All matching rules are drawn as one row under the thumbnail rating rows.'
_MATCH_HELP_TEXT = 'match help: a bare key matches any value (meta.flag), or compare with =, !=, <, <=, >, >= against one value (source.quality>=8). Prefix with - to invert (-meta.flag).'


class ManageKVMetaIconsPanel( ClientGUIScrolledPanels.ManagePanel ):

    def __init__( self, parent ):

        super().__init__( parent )

        self._rules: list[ dict ] = HXKVMetaIcons.GetRules()
        self._updating = False

        # --- left: the ordered rules list ---

        self._list = QW.QListWidget( self )
        self._list.setMinimumWidth( ClientGUIFunctions.ConvertTextToPixelWidth( self._list, 34 ) )
        self._list.currentRowChanged.connect( self._LoadSelectedIntoEditor )

        add_button = ClientGUICommon.BetterButton( self, 'add', self._AddRule )
        duplicate_button = ClientGUICommon.BetterButton( self, 'duplicate', self._DuplicateRule )
        delete_button = ClientGUICommon.BetterButton( self, 'delete', self._DeleteRule )
        up_button = ClientGUICommon.BetterButton( self, 'move up', self._MoveRule, -1 )
        down_button = ClientGUICommon.BetterButton( self, 'move down', self._MoveRule, 1 )

        list_buttons = QP.HBoxLayout()

        QP.AddToLayout( list_buttons, add_button, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( list_buttons, duplicate_button, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( list_buttons, delete_button, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( list_buttons, up_button, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( list_buttons, down_button, CC.FLAGS_EXPAND_BOTH_WAYS )

        list_box = ClientGUICommon.StaticBox( self, 'rules (evaluated top to bottom)' )

        list_box.Add( self._list, CC.FLAGS_EXPAND_BOTH_WAYS )
        list_box.Add( list_buttons, CC.FLAGS_EXPAND_PERPENDICULAR )

        # --- right: the editor for the selected rule ---

        self._name_edit = QW.QLineEdit( self )
        self._name_edit.setPlaceholderText( 'label shown in this list only' )
        self._name_edit.textChanged.connect( self._RuleEdited )

        self._match_edit = QW.QLineEdit( self )
        self._match_edit.setPlaceholderText( 'source.is-low-quality=true' )
        self._match_edit.textChanged.connect( self._RuleEdited )

        self._match_status = QW.QLabel( '', self )
        self._match_status.setWordWrap( True )

        self._shape_choice = QW.QComboBox( self )
        self._shape_choice.addItems( HXKVMetaIcons.GetBuiltInShapeNames() + [ CUSTOM_SHAPE ] )
        self._shape_choice.currentIndexChanged.connect( self._ShapeChanged )

        self._svg_edit = QW.QPlainTextEdit( self )
        self._svg_edit.setMinimumHeight( ClientGUIFunctions.ConvertTextToPixelHeight( self._svg_edit, 6 ) )
        self._svg_edit.textChanged.connect( self._RuleEdited )

        self._preview_label = QW.QLabel( self )

        svg_help = QW.QLabel( 'the svg must be one <svg ...>...</svg> element; picking a stock shape fills the box', self )
        svg_help.setWordWrap( True )

        grid = QW.QGridLayout()

        grid.addWidget( QW.QLabel( 'name', self ), 0, 0 )
        grid.addWidget( self._name_edit, 0, 1, 1, 2 )

        grid.addWidget( QW.QLabel( 'match', self ), 1, 0 )
        grid.addWidget( self._match_edit, 1, 1, 1, 2 )
        grid.addWidget( self._match_status, 2, 1, 1, 2 )

        grid.addWidget( QW.QLabel( 'shape', self ), 3, 0 )
        grid.addWidget( self._shape_choice, 3, 1, 1, 2 )

        grid.addWidget( QW.QLabel( 'svg', self ), 4, 0 )
        grid.addWidget( self._svg_edit, 4, 1, 1, 2 )

        grid.addWidget( QW.QLabel( 'preview', self ), 5, 0 )
        grid.addWidget( self._preview_label, 5, 1, 1, 2 )
        grid.addWidget( svg_help, 6, 1, 1, 2 )

        grid.setColumnStretch( 1, 1 )

        editor_box = ClientGUICommon.StaticBox( self, 'rule' )

        editor_box.Add( grid, CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )

        # --- assemble ---

        self._splitter = QW.QSplitter( self )

        self._splitter.addWidget( list_box )
        self._splitter.addWidget( editor_box )

        HXUISettings.RestoreSplitter( self._splitter, SPLITTER_KEY, SPLITTER_DEFAULT )

        intro_label = QW.QLabel( _INTRO_TEXT, self )
        intro_label.setWordWrap( True )

        match_help = QW.QLabel( _MATCH_HELP_TEXT, self )
        match_help.setWordWrap( True )

        vbox = QP.VBoxLayout()

        QP.AddToLayout( vbox, intro_label, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( vbox, self._splitter, CC.FLAGS_EXPAND_BOTH_WAYS )
        QP.AddToLayout( vbox, match_help, CC.FLAGS_EXPAND_PERPENDICULAR )

        self.widget().setLayout( vbox )

        self._PopulateList()

        if self._rules:

            self._list.setCurrentRow( 0 )

        else:

            self._LoadSelectedIntoEditor()


    def _PopulateList( self ):

        self._updating = True

        try:

            self._list.clear()

            for rule in self._rules:

                item = QW.QListWidgetItem()

                self._UpdateItemTextAndIcon( item, rule )

                self._list.addItem( item )

        finally:

            self._updating = False


    def _UpdateItemTextAndIcon( self, item, rule ):

        valid = HXKVMetaIcons.NormaliseRule( rule ) is not None

        name = rule.get( 'name' ) or '(no name)'
        match = rule.get( 'match' ) or '(no match)'

        item.setText( f'{name} -- {match}' + ( '' if valid else '  [invalid]' ) )

        pixmap = HXKVMetaIcons.RenderPixmap( rule.get( 'svg' ) or '', 16 )

        if pixmap is not None:

            item.setIcon( QG.QIcon( pixmap ) )


    def _SelectedIndex( self ):

        row = self._list.currentRow()

        if 0 <= row < len( self._rules ):

            return row

        return None


    def _AddRule( self ):

        rule = { 'match': 'meta.flag', 'name': 'new rule', 'svg': HXKVMetaIcons.GetBuiltInShapeSVG( 'flag' ) }

        self._rules.append( rule )

        self._PopulateList()

        self._list.setCurrentRow( len( self._rules ) - 1 )


    def _DuplicateRule( self ):

        index = self._SelectedIndex()

        if index is None:

            return

        copy = dict( self._rules[ index ] )

        copy[ 'name' ] = ( copy.get( 'name' ) or 'rule' ) + ' (copy)'

        self._rules.insert( index + 1, copy )

        self._PopulateList()

        self._list.setCurrentRow( index + 1 )


    def _DeleteRule( self ):

        index = self._SelectedIndex()

        if index is None:

            return

        del self._rules[ index ]

        self._PopulateList()

        self._list.setCurrentRow( min( index, len( self._rules ) - 1 ) )


    def _MoveRule( self, offset: int ):

        index = self._SelectedIndex()

        if index is None:

            return

        new_index = index + offset

        if not ( 0 <= new_index < len( self._rules ) ):

            return

        self._rules[ index ], self._rules[ new_index ] = self._rules[ new_index ], self._rules[ index ]

        self._PopulateList()

        self._list.setCurrentRow( new_index )


    def _LoadSelectedIntoEditor( self ):

        if self._updating:

            return

        self._updating = True

        try:

            index = self._SelectedIndex()

            editor_enabled = index is not None

            for widget in ( self._name_edit, self._match_edit, self._shape_choice, self._svg_edit ):

                widget.setEnabled( editor_enabled )

            if index is None:

                self._name_edit.clear()
                self._match_edit.clear()
                self._svg_edit.clear()
                self._shape_choice.setCurrentIndex( 0 )
                self._match_status.clear()
                self._preview_label.clear()

                return

            rule = self._rules[ index ]

            self._name_edit.setText( rule.get( 'name' ) or '' )
            self._match_edit.setText( rule.get( 'match' ) or '' )
            self._svg_edit.setPlainText( rule.get( 'svg' ) or '' )

            shape_name = self._ShapeNameForSVG( rule.get( 'svg' ) or '' )

            if shape_name is None:

                self._shape_choice.setCurrentIndex( self._shape_choice.count() - 1 )

            else:

                self._shape_choice.setCurrentText( shape_name )

            self._UpdateMatchStatus()
            self._UpdatePreview()

        finally:

            self._updating = False


    def _ShapeNameForSVG( self, svg: str ):

        for shape_name in HXKVMetaIcons.GetBuiltInShapeNames():

            if HXKVMetaIcons.GetBuiltInShapeSVG( shape_name ) == svg:

                return shape_name

        return None


    def _ShapeChanged( self ):

        if self._updating:

            return

        index = self._SelectedIndex()

        if index is None:

            return

        shape_name = self._shape_choice.currentText()

        if shape_name == CUSTOM_SHAPE:

            return # keep whatever svg is in the box

        svg = HXKVMetaIcons.GetBuiltInShapeSVG( shape_name )

        if svg is not None and svg != self._svg_edit.toPlainText():

            # textChanged -> _RuleEdited does the bookkeeping

            self._svg_edit.setPlainText( svg )


    def _RuleEdited( self, *args ):

        if self._updating:

            return

        index = self._SelectedIndex()

        if index is None:

            return

        rule = self._rules[ index ]

        rule[ 'name' ] = self._name_edit.text()
        rule[ 'match' ] = self._match_edit.text()
        rule[ 'svg' ] = self._svg_edit.toPlainText()

        item = self._list.item( index )

        if item is not None:

            self._UpdateItemTextAndIcon( item, rule )

        self._UpdateMatchStatus()
        self._UpdatePreview()


    def _UpdateMatchStatus( self ):

        match_text = self._match_edit.text()

        if not match_text:

            self._match_status.setText( 'no match -- the rule needs one' )

            return

        spec = HXKVMetaIcons.ParseMatchText( match_text )

        if spec is None:

            self._match_status.setText( 'invalid match -- not a hx.kvmeta: predicate' )

        else:

            canonical = spec.ToCanonicalText()[ len( 'hx.kvmeta:' ) : ]

            if canonical == match_text:

                self._match_status.setText( 'ok -- matches this predicate' )

            else:

                self._match_status.setText( f"ok -- matches '{canonical}'" )


    def _UpdatePreview( self ):

        svg = self._svg_edit.toPlainText()

        pixmaps = [ HXKVMetaIcons.RenderPixmap( svg, size ) for size in PREVIEW_SIZES ]

        if any( pixmap is None for pixmap in pixmaps ):

            self._preview_label.setText( 'the svg does not render' )

            return

        # one horizontal strip: 16 px (thumbnail size) up to 32 px

        total_width = sum( pixmap.width() for pixmap in pixmaps ) + 8 * ( len( pixmaps ) - 1 )
        height = max( pixmap.height() for pixmap in pixmaps )

        combined = QG.QPixmap( total_width, height )

        combined.fill( QC.Qt.GlobalColor.transparent )

        painter = QG.QPainter( combined )

        try:

            x = 0

            for pixmap in pixmaps:

                painter.drawPixmap( x, 0, pixmap )

                x += pixmap.width() + 8

        finally:

            painter.end()

        self._preview_label.setPixmap( combined )


    def CommitChanges( self ):

        invalid_names = [
            ( rule.get( 'name' ) or rule.get( 'match' ) or 'unnamed' )
            for rule in self._rules
            if HXKVMetaIcons.NormaliseRule( rule ) is None
        ]

        if invalid_names:

            summary = ', '.join( invalid_names[ : 4 ] ) + ( '...' if len( invalid_names ) > 4 else '' )

            raise HydrusExceptions.VetoException( f'{len( invalid_names )} rule(s) are invalid (bad match or svg): {summary}' )

        HXKVMetaIcons.SetRules( self._rules )

        updates = {}

        HXUISettings.SaveSplitter( self._splitter, SPLITTER_KEY, updates )
        HXUISettings.UpdateUISettings( updates )
