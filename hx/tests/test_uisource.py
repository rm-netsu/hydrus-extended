# Hydrus Extended — WTFPL

"""Static regression tests for the Qt call sites in hx.ui (no Qt needed).

0.1.3 background: PySide6's ``QPlainTextEdit.setWordWrapMode`` takes a
``QTextOption.WrapMode`` enum, not a bool -- ``setWordWrapMode( True )``
raised a TypeError the moment the first-run disclaimer panel was built,
so the disclaimer/about dialogs never appeared.

The hx.ui modules cannot be imported outside a full hydrus+Qt install,
so these tests read the sources directly and check the risky patterns.
"""

import ast
import builtins
import pathlib
import re
import unittest


_UI_DIR = pathlib.Path( __file__ ).parent.parent / 'ui'

_UI_SOURCES = {
    path.name: path.read_text( encoding = 'utf-8' )
    for path in sorted( _UI_DIR.glob( '*.py' ) )
    if path.name != '__init__.py'
}


class TestUISources( unittest.TestCase ):

    def test_ui_sources_found( self ):

        self.assertGreater( len( _UI_SOURCES ), 0, 'no hx.ui sources found next to hx/tests' )


    def test_set_word_wrap_mode_takes_an_enum( self ):

        # 0.1.3 regression: setWordWrapMode( True ) crashed the disclaimer

        pattern = re.compile( r'setWordWrapMode\(\s*([^()]*?)\s*\)' )

        hits = 0

        for ( filename, source ) in _UI_SOURCES.items():

            for match in pattern.finditer( source ):

                hits += 1

                argument = match.group( 1 )

                self.assertTrue(
                    argument.startswith( 'QG.QTextOption.WrapMode.' ),
                    f"{filename}: setWordWrapMode needs a QTextOption.WrapMode value, got: '{argument}'"
                )

        self.assertGreater( hits, 0, 'expected at least one setWordWrapMode call in hx.ui' )


    def test_qtgui_imported_where_used( self ):

        for ( filename, source ) in _UI_SOURCES.items():

            if 'QG.' in source:

                self.assertIn(
                    'from qtpy import QtGui as QG',
                    source,
                    f'{filename}: uses QG but never imports QtGui from qtpy'
                )


    def test_every_hx_dialog_frame_key_is_registered_before_use( self ):

        # 0.1.3 regression: unknown frame keys made hydrus print
        # 'Could not find hx_..._dialog in the frame locations options!'

        source = _UI_SOURCES[ 'HXUIActions.py' ]

        # the funnel seeds the frame location before opening the dialog

        funnel = source.split( 'def _LaunchNullipotentDialog' )[1].split( '\ndef ' )[0]

        # 0.5.1 regression: this used to assert the substring
        # '_EnsureFrameLocationRegistered( frame_key )', which also matches
        # the broken bare call (the qualified call contains it), so a
        # NameError shipped in 0.5.0. require the fully qualified call now

        self.assertIn( 'HXUISettings.EnsureFrameLocationRegistered( frame_key )', funnel )

        self.assertNotIn( '\n    _EnsureFrameLocationRegistered(', funnel )

        # and DialogNullipotent is only ever created inside the funnel,
        # so every hx dialog passes the seeding

        for block in source.split( '\ndef ' ):

            if block.startswith( '_LaunchNullipotentDialog' ):

                continue

            self.assertNotIn(
                'DialogNullipotent( win',
                block,
                'a dialog was opened outside _LaunchNullipotentDialog (no frame-location seeding)'
            )

        # every '_dialog' frame key literal must reach the funnel -- or be
        # seeded directly through HXUISettings (manage dialogs open their
        # own DialogManage instead of the nullipotent funnel)

        for match in re.finditer( r"'(hx_[a-z_]+_dialog)'", source ):

            frame_key = match.group( 1 )

            owners = [ b for b in source.split( '\ndef ' ) if f"'{frame_key}'" in b ]

            self.assertTrue( owners, f"frame key '{frame_key}' not found in any function" )

            self.assertTrue(
                any(
                    ( '_LaunchNullipotentDialog' in b )
                    or ( 'ShowTextDialog' in b )
                    or ( f"HXUISettings.EnsureFrameLocationRegistered( '{frame_key}' )" in b )
                    for b in owners
                ),
                f"frame key '{frame_key}' does not reach _LaunchNullipotentDialog or HXUISettings.EnsureFrameLocationRegistered"
            )


    def test_tagwiki_browser_list_mode_wiring( self ):

        # 0.7.0: the page list must offer the flat and the tree
        # presentation, remember the choice, and keep selection working
        # in both (tree leaves can carry a LIST of page indexes when one
        # tag has pages on several domains)

        source = _UI_SOURCES[ 'HXDialogTagWikiBrowser.py' ]

        # the two modes and their setting key

        self.assertIn( "LIST_MODE_FLAT = 'flat'", source )

        self.assertIn( "LIST_MODE_TREE = 'tree'", source )

        self.assertIn( "LIST_MODE_SETTING = 'tagwiki_list_mode_v1'", source )

        # the tree layout itself comes from the pure module

        self.assertIn( 'from hx.ui import HXTagTree', source )

        self.assertIn( 'HXTagTree.BuildTagTree(', source )

        # a radio box switches the presentations and persists the choice

        self.assertIn( 'BetterRadioBox(', source )

        self.assertIn( 'radioBoxChanged.connect( self._ListModeChanged )', source )

        self.assertIn( 'HXUISettings.GetUISetting( LIST_MODE_SETTING', source )

        self.assertIn( 'HXUISettings.SetUISetting( LIST_MODE_SETTING', source )

        # both populate paths exist and the populate funnels branch on
        # the mode

        self.assertIn( 'if self._list_mode == LIST_MODE_TREE:', source )

        self.assertIn( 'def _PopulateFlatList( self, filter_text: str ):', source )

        self.assertIn( 'def _PopulateTreeList( self, filter_text: str ):', source )

        # decorations follow the mode (no arrows in flat, arrows in tree)

        self.assertIn( 'self._tree.setRootIsDecorated( False )', source )

        self.assertIn( 'self._tree.setRootIsDecorated( True )', source )

        # _GetSelectedPages must flatten both payload shapes -- an int
        # (flat) and a list (tree, one tag on several domains) -- or
        # selection silently breaks in one of the modes

        selected_pages = source.split( 'def _GetSelectedPages' )[ 1 ].split( '\n    def ' )[ 0 ]

        self.assertIn( 'isinstance( raw, list )', selected_pages )

        # a double-click on a grouping node only expands it

        self.assertIn(
            'if item.data( 0, TREE_ROLE_PAGE_INDEX ) is None:',
            source,
            'the double-click handler must ignore grouping nodes'
        )


    def test_no_bare_call_to_undefined_name( self ):

        # 0.5.1 regression: _LaunchNullipotentDialog called
        # _EnsureFrameLocationRegistered( frame_key ) -- a bare name that
        # is only defined in HXUISettings, so every nullipotent dialog
        # (services, kvmeta browser, tagwiki browser, about, disclaimer,
        # tag wiki page, manage kvmeta) died with NameError on open.
        #
        # parse each hx.ui source and fail on any call ``foo(...)`` whose
        # ``foo`` is not defined/imported anywhere in that module. this
        # catches dropped module prefixes at assemble time.

        defined_builtins = set( dir( builtins ) )

        for ( filename, source ) in _UI_SOURCES.items():

            tree = ast.parse( source )

            defined = set( defined_builtins )

            for node in ast.walk( tree ):

                if isinstance( node, ( ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef ) ):

                    defined.add( node.name )

                elif isinstance( node, ast.Import ):

                    for alias in node.names:

                        defined.add( ( alias.asname or alias.name ).split( '.' )[0] )

                elif isinstance( node, ast.ImportFrom ):

                    for alias in node.names:

                        if alias.name != '*':

                            defined.add( alias.asname or alias.name )

                elif isinstance( node, ast.arg ):

                    defined.add( node.arg )

                elif isinstance( node, ast.Name ) and isinstance( node.ctx, ast.Store ):

                    defined.add( node.id )

                elif isinstance( node, ( ast.Global, ast.Nonlocal ) ):

                    defined.update( node.names )

                elif isinstance( node, ast.ExceptHandler ) and node.name:

                    defined.add( node.name )

            for node in ast.walk( tree ):

                if isinstance( node, ast.Call ) and isinstance( node.func, ast.Name ):

                    self.assertIn(
                        node.func.id,
                        defined,
                        f"{filename}: call to undefined name '{node.func.id}' at line {node.lineno}"
                    )


