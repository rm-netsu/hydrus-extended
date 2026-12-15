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


    def test_tag_list_trees_wiring( self ):

        # 0.7.0: the file tag lists (search page sidebar, manage tags
        # dialog, media viewer hover) can each switch between the flat
        # list and the namespace tree, per place, from the options
        # dialog

        source = _UI_SOURCES[ 'HXTagListTrees.py' ]

        # the two modes, the three places, the setting prefix

        self.assertIn( "MODE_FLAT = 'flat'", source )
        self.assertIn( "MODE_TREE = 'tree'", source )

        self.assertIn( "LOCATION_SEARCH_PAGE = 'search_page'", source )
        self.assertIn( "LOCATION_MANAGE_TAGS = 'manage_tags'", source )
        self.assertIn( "LOCATION_MEDIA_VIEWER = 'media_viewer'", source )

        self.assertIn( "SETTING_KEY_PREFIX = 'tag_list_display_'", source )

        # the layout itself comes from the pure tree module

        self.assertIn( 'from hx.ui import HXTagTree', source )

        self.assertIn( 'HXTagTree.BuildTagTree(', source )

        # the controller funnels the patched upstream entry points

        self.assertIn( 'def Rebuild( self )', source )
        self.assertIn( 'def GetIndentPixels( self, term )', source )
        self.assertIn( 'def HandleClick( self, event )', source )
        self.assertIn( 'def RefreshAfterSettingsChange( self )', source )

        # 0.7.0 finalize: leaf rows drop the redundant namespace prefix,
        # and the media viewer's background copy paints the same tree

        self.assertIn( 'def StripNamespaceFromRowTexts( self, term, rows )', source )

        self.assertIn( 'def DrawBackgroundTreeTags( canvas, painter ) -> bool:', source )

        background = source.split( 'def DrawBackgroundTreeTags' )[ 1 ].split( '\ndef ' )[ 0 ]

        self.assertIn( 'LOCATION_MEDIA_VIEWER', background )
        self.assertIn( '_GetRowsOfTextsAndColours( term )', background )
        self.assertIn( 'StripNamespaceFromRowTexts( term, rows_of_texts_and_colours )', background )
        self.assertIn( 'GetIndentPixels( term )', background )

        # settings go through HXUISettings, never a direct db touch

        self.assertIn( 'from hx.ui import HXUISettings', source )
        self.assertIn( 'HXUISettings.GetUISetting( SETTING_KEY_PREFIX + location_key', source )
        self.assertIn( 'HXUISettings.SetUISetting( SETTING_KEY_PREFIX + location_key', source )

        # no Qt import at module scope (tests import this module raw)

        self.assertNotIn( 'from qtpy import', source.split( 'def GetDisplayMode' )[0] )

    def test_options_pages_wiring( self ):

        # 0.7.0: every service and framework setting lives in the
        # standalone extended options dialog (extended > options), a
        # clone of the native options dialog

        source = _UI_SOURCES[ 'HXOptionsPages.py' ]

        # 0.8.0: the tag presentation page holds the per-place choices
        # (moved off the 'extended' page), the indent width and the
        # start-collapsed option

        self.assertIn( 'class ExtendedOptionsPanel', source )

        self.assertIn( 'class TagPresentationOptionsPanel', source )

        self.assertIn( 'ClientGUICommon.BetterChoice(', source )

        self.assertIn( 'HXTagListTrees.LOCATION_LABELS.items()', source )

        # UpdateOptions persists through the tag-tree module (so the
        # live lists refresh too), never by writing storage directly

        update_options = source.split( 'class TagPresentationOptionsPanel' )[1].split( '\nclass ' )[0].split( 'def UpdateOptions' )[1]

        self.assertIn( 'HXTagListTrees.SetDisplayMode( location_key, mode )', update_options )

        self.assertIn( 'HXTagListTrees.SetIndentStepChars(', update_options )

        self.assertIn( 'HXTagListTrees.SetStartCollapsed(', update_options )

        self.assertNotIn( 'HXUISettings.SetUISetting', update_options )

        # the extended page is the about blurb now

        extended_update = source.split( 'class ExtendedOptionsPanel' )[1].split( '\nclass ' )[0].split( 'def UpdateOptions' )[1]

        self.assertIn( 'pass', extended_update )

        # the kvmeta page holds the timestamp display zone (0.8.0)

        self.assertIn( "KVMETA_ZONE_SETTING = 'kvmeta_timestamp_zone_v1'", source )

        self.assertIn( 'KVTimeZones.SetDisplayZone( zone )', source )

        # the panels follow the upstream OptionsPagePanel protocol

        self.assertIn( 'ClientGUIOptionsPanelBase.OptionsPagePanel', source )

        self.assertIn( 'class KVMetaOptionsPanel', source )
        self.assertIn( 'class TagWikiOptionsPanel', source )

        # the old native-options injection is gone for good

        self.assertNotIn( 'AddOptionsDialogPages', source )

    def test_extended_options_dialog_wiring( self ):

        # the standalone dialog: ListBook of pages, the framework page
        # first, one section per registered service, the native
        # commit / remember-panel / search behaviour

        source = _UI_SOURCES[ 'HXDialogOptions.py' ]

        # a ManagePanel with a ListBook, like the native options dialog

        self.assertIn( 'class ManageExtendedOptionsPanel', source )

        self.assertIn( 'ClientGUIScrolledPanels.ManagePanel', source )

        self.assertIn( 'ClientGUIListBook.ListBook(', source )

        # the framework page is added first (the default page) and the
        # service sections come from the pure registry

        self.assertIn( 'FRAMEWORK_PAGE_NAME = \'extended\'', source )

        self.assertIn( 'HXOptionsPages.ExtendedOptionsPanel( self._listbook )', source )

        # 0.8.0: the tag presentation page, named after the native one

        self.assertIn( "TAG_PRESENTATION_PAGE_NAME = 'tag presentation'", source )

        self.assertIn( 'HXOptionsPages.TagPresentationOptionsPanel( self._listbook )', source )

        # and the search box sits above the listbook now

        vbox_build = source.split( 'vbox = QP.VBoxLayout()' )[1]

        self.assertLess(
            vbox_build.index( 'self._options_search' ),
            vbox_build.index( 'self._listbook' ),
            'the options search box must be laid out above the listbook'
        )

        self.assertIn( 'HXSettingsSections.GetServiceSettingsPageRegistrations()', source )

        self.assertIn( 'HXSettingsSections.ResolveSettingsPageFactory( factory_name )', source )

        self.assertIn( 'self._listbook.SortList()', source )

        # the OK button funnels into every page's UpdateOptions, exactly
        # like the native CommitChanges

        commit_changes = source.split( 'def CommitChanges' )[1]

        self.assertIn( 'self._listbook.GetPages()', commit_changes )

        self.assertIn( 'page.UpdateOptions()', commit_changes )

        # the last-open page is remembered between sessions

        self.assertIn( 'LAST_PANEL_SETTING', source )

        self.assertIn( 'HXUISettings.GetUISetting( LAST_PANEL_SETTING )', source )

        self.assertIn( 'self._listbook.SelectName( last_page_name )', source )

        # the native options search box is cloned along

        self.assertIn( 'QW.QCompleter', source )

        self.assertIn( 'Search options...', source )

        # the dialog opens from the menubar through a DialogManage

        actions = _UI_SOURCES[ 'HXUIActions.py' ]

        self.assertIn( 'LaunchOptionsDialog', actions )

        self.assertIn( 'ClientGUITopLevelWindowsPanels.DialogManage( win, \'extended options\', frame_key = HXDialogOptions.FRAME_KEY )', actions )

        self.assertIn( 'HXDialogOptions.ManageExtendedOptionsPanel( dlg )', actions )

        menu_items = actions.split( 'def BuildMenubarMenu' )[1].split( '\ndef ' )[0]

        self.assertIn( "menu, 'options'", menu_items )

        # and the removed native-options hook is really gone

        hooks_path = pathlib.Path( __file__ ).parent.parent / 'HXHooks.py'

        self.assertNotIn( 'AddOptionsDialogPages', hooks_path.read_text( encoding = 'utf-8' ) )

    def test_kvmeta_clipboard_wiring( self ):

        # 0.7.0: copy / paste of kvmeta keys and values -- selected and
        # bulk. The codec is pure (test_kvclipboard); these checks pin
        # the dialog wiring to it

        manage = _UI_SOURCES[ 'HXDialogManageKVMeta.py' ]

        # the three manage-dialog actions, funnelling through the codec

        self.assertIn( 'from hx.services.kvmeta import KVClipboard', manage )

        self.assertIn( 'KVClipboard.EntriesToText( entries )', manage )

        self.assertIn( 'KVClipboard.TextToEntries( clipboard_text )', manage )

        self.assertIn( "self._copy_button = ClientGUICommon.BetterButton( self, 'copy', self._CopySelected )", manage )

        self.assertIn( "self._copy_all_button = ClientGUICommon.BetterButton( self, 'copy all', self._CopyAll )", manage )

        self.assertIn( "self._paste_button = ClientGUICommon.BetterButton( self, 'paste', self._PasteClicked )", manage )

        # copies go through the hydrus clipboard pub, pastes read
        # through GetClipboardText, writes go through the service

        self.assertIn( "CG.client_controller.pub( 'clipboard', 'text', text )", manage )

        self.assertIn( 'CG.client_controller.GetClipboardText()', manage )

        self.assertIn( 'self._kvmeta.SetValues( self._hashes, key, kv_value )', manage )

        # a copy never silently picks one of several mixed values

        copyable = manage.split( 'def _GetCopyableValueFor' )[1].split( '\n    def ' )[0]

        self.assertIn( 'return None', copyable )

        browser = _UI_SOURCES[ 'HXDialogKVMetaBrowser.py' ]

        # the browser copies key names: selected, or all visible under
        # the filter when nothing is selected

        self.assertIn( "self._copy_keys_button = ClientGUICommon.BetterButton( self, 'copy keys', self._CopyKeys )", browser )

        copy_keys = browser.split( 'def _CopyKeys' )[1].split( '\n    def ' )[0]

        self.assertIn( 'self._GetSelectedKeys()', copy_keys )

        self.assertIn( 'self._filter.text()', copy_keys )

        self.assertIn( "CG.client_controller.pub( 'clipboard', 'text', '\\n'.join( sorted( keys ) ) )", copy_keys )

    def test_tagwiki_embeds_render_in_previews( self ):

        # 0.7.0: file embeds render as real thumbnails in BOTH previews
        # -- the page dialog's preview tab and the browser's preview
        # panel -- through one shared module

        embeds = _UI_SOURCES[ 'HXTagWikiEmbeds.py' ]

        self.assertIn( 'def ResolveRefsToMedia( refs )', embeds )

        self.assertIn( 'def StyleEmbedImages( document', embeds )

        self.assertIn( 'def QueueThumbnailLoads( parent, browser, jobs, pixmaps, in_flight, is_current', embeds )

        # the page dialog's preview tab: image boxes (not chips), the
        # async resolve + thumbnail passes, its own anchor routing

        page = _UI_SOURCES[ 'HXDialogTagWikiPage.py' ]

        render_preview = page.split( 'def _RenderPreview' )[1].split( '\n    def ' )[0]

        self.assertIn( 'ref.GetImageMarkup()', render_preview )

        self.assertIn( 'HXTagWikiEmbeds.StyleEmbedImages( document )', render_preview )

        self.assertIn( 'self._QueuePreviewEmbedResolve( generation )', render_preview )

        self.assertIn( 'self._QueuePreviewThumbnailLoads( generation )', render_preview )

        # 'file not found' chips replace the boxes of dead refs

        self.assertIn( "ref.GetPlaceholderMarkup( 'file not found' )", render_preview )

        # the view tab now resolves through the shared module too

        self.assertIn( 'HXTagWikiEmbeds.ResolveRefsToMedia( embed_refs )', page )

        # the browser preview panel: same pipeline, its own routing

        browser = _UI_SOURCES[ 'HXDialogTagWikiBrowser.py' ]

        render_page_preview = browser.split( 'def _RenderPagePreview' )[1].split( '\n    def ' )[0]

        self.assertIn( 'TagWikiViewBlocks.PrepareBodyMarkdown( body, render_embed )', render_page_preview )

        self.assertIn( 'HXTagWikiEmbeds.StyleEmbedImages( document )', render_page_preview )

        self.assertIn( 'HXTagWikiEmbeds.QueueThumbnailLoads(', browser )

        self.assertIn( 'def _PreviewAnchorClicked( self, url ):', browser )

        # no raw setMarkdown( page.body ) left anywhere

        self.assertNotIn( 'setMarkdown( page.body )', browser )

        # 0.7.0 finalize: the preview must never push the dialog over
        # the screen -- both panes scroll internally, so their minimums
        # stay small and the three-line header reserves its room up
        # front (the dialog's own scrollbars never appear)

        self.assertIn( 'ConvertTextToPixels( self._tree, ( 24, 4 ) )', browser )
        self.assertIn( 'ConvertTextToPixels( self._view_browser, ( 28, 4 ) )', browser )

        self.assertIn(
            'setMinimumHeight( ClientGUIFunctions.ConvertTextToPixelHeight( self._view_header, 3 ) )',
            browser
        )

    def test_tagwiki_navigation_history_wiring( self ):

        # 0.7.0: the page viewer keeps a back / forward history; tag
        # links navigate in-window by default and the link context
        # menu offers the other choice; the default is a setting

        page = _UI_SOURCES[ 'HXDialogTagWikiPage.py' ]

        # the two stacks, the buttons walking them

        self.assertIn( 'self._nav_back: list = []', page )
        self.assertIn( 'self._nav_forward: list = []', page )

        self.assertIn( 'self._BackClicked )', page )
        self.assertIn( 'self._ForwardClicked )', page )

        # in-window navigation: push, clear the forward branch, rebind

        navigate = page.split( 'def _NavigateToTag' )[1].split( '\n    def ' )[0]

        self.assertIn( 'self._nav_back.append( ( self._tag, self._current_service_key ) )', navigate )

        self.assertIn( 'self._nav_forward.clear()', navigate )

        # clicks funnel through the setting-aware helper, in view AND
        # preview documents

        open_tag_link = page.split( 'def _OpenTagLink' )[1].split( '\n    def ' )[0]

        self.assertIn( 'HXTagWikiLinkNav.GetLinkNavigation()', open_tag_link )

        self.assertIn( 'NAV_NEW_WINDOW', open_tag_link )

        self.assertIn( 'self._NavigateToTag( tag, self._current_service_key )', open_tag_link )

        self.assertIn( 'self._OpenTagLink( tag )', page.split( 'def _AnchorClicked' )[1].split( '\n    def ' )[0] )

        self.assertIn( 'self._OpenTagLink( tag )', page.split( 'def _PreviewAnchorClicked' )[1].split( '\n    def ' )[0] )

        # the link context menu offers both choices on every link

        context_menu = page.split( 'def _LinkContextMenu' )[1].split( '\n    def ' )[0]

        self.assertIn( "'open here'", context_menu )
        self.assertIn( "'open in a new window'", context_menu )
        self.assertIn( 'self._NavigateToTag', context_menu )
        self.assertIn( 'self._OpenTagInNewWindow', context_menu )

        # the browsers are the subclass that reports right-clicked links

        self.assertIn( 'class _WikiTextBrowser( QW.QTextBrowser ):', page )
        self.assertIn( 'self.anchorAt( event.pos() )', page )

        # the options page exposes the default

        options = _UI_SOURCES[ 'HXOptionsPages.py' ]

        self.assertIn( 'HXTagWikiLinkNav.SetLinkNavigation( mode )', options )

        self.assertIn( 'HXTagWikiLinkNav.NAV_LABELS', options )

        # and the setting module itself stays pure

        linknav = _UI_SOURCES[ 'HXTagWikiLinkNav.py' ]

        self.assertNotIn( 'from qtpy import', linknav )
        self.assertNotIn( 'from hydrus', linknav )

        self.assertIn( "NAV_SAME_WINDOW = 'same_window'", linknav )
        self.assertIn( "NAV_NEW_WINDOW = 'new_window'", linknav )

    def test_settings_sections_registry_is_pure( self ):

        # the service-section registry must stay importable without Qt
        # (it is plain data + lazy resolution)

        source = _UI_SOURCES[ 'HXSettingsSections.py' ]

        self.assertNotIn( 'from qtpy import', source )
        self.assertNotIn( 'from hydrus', source )

        self.assertIn( "RegisterServiceSettingsPage( 'kvmeta', 'kvmeta', 'KVMetaOptionsPanel' )", source )
        self.assertIn( "RegisterServiceSettingsPage( 'tagwiki', 'tagwiki', 'TagWikiOptionsPanel' )", source )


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


    def test_tree_hooks_are_wired_into_the_patches( self ):

        # 0.7.0 finalize: the new tree hooks must actually be called by
        # the upstream patches (a hook that exists but is never reached
        # silently does nothing -- the whole point of the 0.1.1 bug)
        #
        # the patches/ directory lives in the repository only; assembled
        # build trees (build.py verify) do not carry it, and the test
        # skips there

        repo_root = pathlib.Path( __file__ ).parent.parent.parent

        patches_dir = repo_root / 'patches'

        if not patches_dir.is_dir():

            self.skipTest( 'no patches/ directory in this tree (assembled build)' )

        patch_0016 = ( patches_dir / '0016-listboxes-tag-trees-hx.patch' ).read_text( encoding = 'utf-8' )
        patch_0021 = ( patches_dir / '0021-canvas-background-tags-tree-hx.patch' ).read_text( encoding = 'utf-8' )

        # the _Redraw strip: leaf rows drop their redundant 'ns:' prefix

        self.assertIn( 'hx.HXHooks.AdjustListBoxRowTexts( self, term, rows_of_texts_and_colours )', patch_0016 )

        # the media viewer's background copy follows the tree setting

        self.assertIn( 'hx.HXHooks.DrawTagsHoverBackground( self, painter )', patch_0021 )

        # and both patches keep the thin-fork rule: guarded hooks only

        for patch_text in ( patch_0016, patch_0021 ):

            self.assertIn( '# added by Hydrus Extended', patch_text )


    def test_every_patch_hook_name_exists_in_HXHooks( self ):

        # 0.8.0: a leftover patch once called
        # HXHooks.AddOptionsDialogPages, a function that does not exist
        # -- every patch applies cleanly, so the assembled tree happily
        # shipped a native options dialog that would crash on open.
        # Every 'hx.HXHooks.<name>(' a patch references must be a real
        # attribute of the hooks module.

        repo_root = pathlib.Path( __file__ ).parent.parent.parent

        patches_dir = repo_root / 'patches'

        if not patches_dir.is_dir():

            self.skipTest( 'no patches/ directory in this tree (assembled build)' )

        hooks_source = ( repo_root / 'hx' / 'HXHooks.py' ).read_text( encoding = 'utf-8' )

        defined_names = set( re.findall( r'^def ([A-Za-z_][A-Za-z0-9_]*)\(', hooks_source, flags = re.MULTILINE ) )

        self.assertGreater( len( defined_names ), 10, 'could not read the HXHooks definitions' )

        hook_call_re = re.compile( r'hx\.HXHooks\.([A-Za-z_][A-Za-z0-9_]*)\s*\(' )

        checked = 0

        for patch_path in sorted( patches_dir.glob( '*.patch' ) ):

            patch_text = patch_path.read_text( encoding = 'utf-8' )

            for match in hook_call_re.finditer( patch_text ):

                hook_name = match.group( 1 )

                checked += 1

                self.assertIn(
                    hook_name,
                    defined_names,
                    f'{patch_path.name}: calls hx.HXHooks.{hook_name}, which does not exist in hx/HXHooks.py'
                )

        self.assertGreater( checked, 20, 'expected the patches to call more than a handful of hooks' )


if __name__ == '__main__':

    unittest.main()
