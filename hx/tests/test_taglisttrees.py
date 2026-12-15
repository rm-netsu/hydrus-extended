# Hydrus Extended — WTFPL

"""Tests for the file tag list namespace trees (0.7.0), no Qt needed.

HXTagListTrees must stay importable without Qt or hydrus (it is pure
layout logic over the pinned upstream listbox state), so these tests
drive it with fakes of the upstream ``ListBox`` / term objects and a
stub settings module -- the same state the real patched hydrus uses:

* ``FakeTagTerm`` stands in for ListBoxItemTextTagWithCounts (hash on
  the tag string, counts attributes),
* ``FakeListBox`` reimplements the four upstream state holders the
  controller touches (``_ordered_terms`` + the three index maps +
  ``_total_positional_rows``), with a ``_Sort`` that sorts the mixed
  list -- which doubles as the mixed-sort regression test,
* ``FakeSettings`` replaces HXUISettings through the ``hx.ui`` package
  attribute, exactly where the lazy import looks.
"""

import contextlib
import io
import sys
import types
import unittest
from unittest import mock

import hx.ui

from hx import HXHooks
from hx.ui import HXTagListTrees
from hx.ui.HXTagListTrees import HXNamespaceListTerm
from hx.ui.HXTagListTrees import TagListTreeController


# --- fakes ---


class FakeSettings:

    def __init__( self ):

        self.storage = {}

    def GetUISetting( self, key, default = None ):

        return self.storage.get( key, default )

    def SetUISetting( self, key, value ):

        self.storage[ key ] = value


class FakeMetrics:

    def __init__( self, char_width = 8 ):

        self._char_width = char_width

    def horizontalAdvance( self, text ):

        return len( text ) * self._char_width


class FakeTagTerm:
    """The parts of ListBoxItemTextTagWithCounts the controller uses."""

    def __init__( self, tag, current_count = 0, pending_count = 0, petitioned_count = 0, deleted_count = 0 ):

        self._tag = tag
        self._current_count = current_count
        self._pending_count = pending_count
        self._petitioned_count = petitioned_count
        self._deleted_count = deleted_count

    def __hash__( self ):

        return hash( self._tag )

    def __eq__( self, other ):

        if isinstance( other, FakeTagTerm ):

            return self._tag == other._tag

        return NotImplemented

    def __lt__( self, other ):

        if isinstance( other, FakeTagTerm ):

            return self._tag.lower() < other._tag.lower()

        return NotImplemented

    def __repr__( self ):

        return f'<FakeTagTerm {self._tag}>'

    def GetTag( self ):

        return self._tag

    def GetCopyableTexts( self, with_counts = False, include_parents = False, collapse_ors = False ) -> list:

        return [ self._tag ]

    def GetTags( self ) -> set:

        return { self._tag }


class FakeInnerWidget:

    def __init__( self ):

        self.updates = 0

    def update( self ):

        self.updates += 1


class FakeListBox:
    """The upstream ListBox / ListBoxTagsMedia state the controller touches.

    The four counters are the authoritative source of what belongs in
    the list (upstream _UpdateTerms derives the very same set), so the
    fake models them too.
    """

    def __init__( self, include_counts = True ):

        self._ordered_terms = []
        self._selected_terms = set()

        self._terms_to_logical_indices = {}
        self._terms_to_positional_indices = {}
        self._positional_indices_to_terms = {}
        self._total_positional_rows = 0

        self._last_hit_logical_index = None

        self._include_counts = include_counts

        self._current_tags_to_count = {}
        self._deleted_tags_to_count = {}
        self._pending_tags_to_count = {}
        self._petitioned_tags_to_count = {}

        self._show_current = True
        self._show_deleted = False
        self._show_pending = True
        self._show_petitioned = True

        self._has_async_text_info = False
        self._async_lookups = []

        self.sort_calls = 0
        self.virtual_size_calls = 0

        self._inner = FakeInnerWidget()

    # upstream helpers, reimplemented

    def _RegenTermsToIndices( self ):

        self._terms_to_logical_indices = {}
        self._terms_to_positional_indices = {}
        self._positional_indices_to_terms = {}
        self._total_positional_rows = 0

        for ( logical_index, term ) in enumerate( self._ordered_terms ):

            self._terms_to_logical_indices[ term ] = logical_index
            self._terms_to_positional_indices[ term ] = self._total_positional_rows
            self._positional_indices_to_terms[ self._total_positional_rows ] = term

            self._total_positional_rows += 1

    def _Sort( self ):

        # upstream sorts the possibly MIXED list; must never raise

        self._ordered_terms.sort()

        self._RegenTermsToIndices()

        self.sort_calls += 1

    def _SetVirtualSize( self ):

        self.virtual_size_calls += 1

    def widget( self ):

        return self._inner

    def fontMetrics( self ):

        return FakeMetrics()

    # a miniature of upstream ListBoxTagsMedia._GetRowsOfTextsAndColours
    # (the media viewer background copy reads the rows through it)

    NAMESPACE_COLOURS = {
        'artist' : ( 0, 128, 0 ),
        'character' : ( 0, 128, 0 ),
        'ns' : ( 0, 0, 128 ),
        'ns.subns' : ( 0, 0, 128 ),
        '' : ( 128, 128, 128 ),
        None : ( 128, 128, 128 ),
    }

    def _GetRowsOfTextsAndColours( self, term ) -> list:

        if isinstance( term, HXNamespaceListTerm ):

            rows_of_texts_and_namespaces = term.GetRowsOfPresentationTextsWithNamespaces( True, False, '', None, False, False )

        else:

            tag = term.GetTag()

            namespace = tag.split( ':', 1 )[ 0 ] if ':' in tag else ''

            rows_of_texts_and_namespaces = [ [ ( tag, 'namespace', namespace ) ] ]

        rows = []

        for texts_and_namespaces in rows_of_texts_and_namespaces:

            rows.append( [
                ( text, self.NAMESPACE_COLOURS.get( namespace, ( 128, 128, 128 ) ) )
                for ( text, colour_type, namespace ) in texts_and_namespaces
            ] )

        return rows

    def _GetPositionalIndexUnderMouse( self, event ):

        return event.positional_index

    def _GetLogicalIndicesFromPositionalIndex( self, positional_index ):

        if positional_index < 0 or positional_index >= self._total_positional_rows:

            return ( None, positional_index )

        while positional_index >= 0 and positional_index not in self._positional_indices_to_terms:

            positional_index -= 1

        if positional_index < 0:

            return ( None, 0 )

        term = self._positional_indices_to_terms[ positional_index ]

        return ( self._terms_to_logical_indices[ term ], positional_index )

    def _GetTermFromLogicalIndex( self, logical_index ):

        if logical_index < 0 or logical_index >= len( self._ordered_terms ):

            raise IndexError( 'no term for index' )

        return self._ordered_terms[ logical_index ]

    def _GenerateTermFromTag( self, tag ):

        # upstream regenerates a term with fresh counts from the
        # counters -- mirror that (count 1 default here, tests can
        # prime the counters themselves)

        return FakeTagTerm(
            tag,
            current_count = self._current_tags_to_count.get( tag, 0 ),
            pending_count = self._pending_tags_to_count.get( tag, 0 ),
            petitioned_count = self._petitioned_tags_to_count.get( tag, 0 ),
            deleted_count = self._deleted_tags_to_count.get( tag, 0 ),
        )

    def _StartAsyncTextInfoLookup( self, term ):

        self._async_lookups.append( term )

    # test helpers

    def SetTerms( self, terms ):

        """Like upstream SetTagsByMediaResults: counters get the tags'
        counts, then the terms are (re)built from them."""

        self._ordered_terms = list( terms )

        self._current_tags_to_count = {}

        for term in terms:

            if not isinstance( term, HXNamespaceListTerm ):

                self._current_tags_to_count[ term.GetTag() ] = max( 1, term._current_count )

        self._RegenTermsToIndices()

    def GetTags( self ):

        tags = set()

        for term in self._ordered_terms:

            if isinstance( term, HXNamespaceListTerm ):

                tags.update( term.GetTags() )

            else:

                tags.add( term.GetTag() )

        return tags

    def GetNamespacePaths( self ):

        return [ term.path for term in self._ordered_terms if isinstance( term, HXNamespaceListTerm ) ]


class FakeClickEvent:

    def __init__( self, positional_index, button = 1 ):

        self.positional_index = positional_index
        self._button = button

    def button( self ):

        return self._button


# --- the fixture ---


class TestTagListTrees( unittest.TestCase ):

    def setUp( self ):

        self.settings = FakeSettings()

        self._saved_settings = getattr( hx.ui, 'HXUISettings', None )

        hx.ui.HXUISettings = self.settings

        HXTagListTrees.ResetCachesForTests()

    def tearDown( self ):

        if self._saved_settings is not None:

            hx.ui.HXUISettings = self._saved_settings

        else:

            delattr( hx.ui, 'HXUISettings' )

        HXTagListTrees.ResetCachesForTests()

    def _SetMode( self, location_key, mode ):

        # like the options page: write through the module api

        HXTagListTrees.SetDisplayMode( location_key, mode )

    def _MakeListBox( self, tags, include_counts = True ):

        listbox = FakeListBox( include_counts = include_counts )

        listbox.SetTerms( [ FakeTagTerm( tag ) for tag in tags ] )

        return listbox

    def _AttachTree( self, listbox, location_key = 'search_page' ):

        self._SetMode( location_key, HXTagListTrees.MODE_TREE )

        HXTagListTrees.AttachToListBox( listbox, location_key )

        controller = HXTagListTrees.GetController( listbox )

        self.assertIsNotNone( controller )

        return controller

    # --- settings ---

    def test_defaults_are_flat_for_every_place( self ):

        for location_key in HXTagListTrees.LOCATION_LABELS:

            self.assertEqual( HXTagListTrees.GetDisplayMode( location_key ), HXTagListTrees.MODE_FLAT )

    def test_unknown_location_reads_flat( self ):

        self.assertEqual( HXTagListTrees.GetDisplayMode( 'nope' ), HXTagListTrees.MODE_FLAT )

    def test_set_display_mode_roundtrips_and_invalid_arguments_raise( self ):

        HXTagListTrees.SetDisplayMode( 'media_viewer', HXTagListTrees.MODE_TREE )

        self.assertEqual(
            self.settings.storage.get( 'tag_list_display_media_viewer' ),
            HXTagListTrees.MODE_TREE
        )

        self.assertEqual( HXTagListTrees.GetDisplayMode( 'media_viewer' ), HXTagListTrees.MODE_TREE )

        # still flat everywhere else

        self.assertEqual( HXTagListTrees.GetDisplayMode( 'search_page' ), HXTagListTrees.MODE_FLAT )

        with self.assertRaises( ValueError ):

            HXTagListTrees.SetDisplayMode( 'nope', HXTagListTrees.MODE_TREE )

        with self.assertRaises( ValueError ):

            HXTagListTrees.SetDisplayMode( 'search_page', 'diagonal' )

    # --- tree layout ---

    def test_tree_layout_matches_the_user_spec( self ):

        listbox = self._MakeListBox( [
            'character:ch2',
            'ns.subns:ccc',
            'character:ch1',
            'ns.subns:bbb',
            'artist:ar1',
            'ns:aaa',
        ] )

        self._AttachTree( listbox )

        # the user's example, expanded, depth-indented

        self.assertEqual(
            [ ( getattr( term, 'path', None ) or term.GetTag() ) for term in listbox._ordered_terms ],
            [
                'artist', 'artist:ar1',
                'character', 'character:ch1', 'character:ch2',
                'ns', 'ns:aaa', 'ns.subns', 'ns.subns:bbb', 'ns.subns:ccc',
            ]
        )

        # every grouping row is a pseudo, every leaf a real term

        for term in listbox._ordered_terms:

            if getattr( term, 'path', None ) is not None:

                self.assertIsInstance( term, HXNamespaceListTerm )

            else:

                self.assertNotIsInstance( term, HXNamespaceListTerm )

        # the positional rows line up (one per term, none hidden)

        self.assertEqual( listbox._total_positional_rows, 10 )

        # the visible tag set stays complete

        self.assertEqual(
            listbox.GetTags(),
            { 'artist:ar1', 'character:ch1', 'character:ch2', 'ns:aaa', 'ns.subns:bbb', 'ns.subns:ccc' }
        )

    def test_depths_and_indents( self ):

        listbox = self._MakeListBox( [ 'artist:ar1', 'ns.subns:bbb' ] )

        controller = self._AttachTree( listbox )

        pseudos = { term.path: term for term in listbox._ordered_terms if isinstance( term, HXNamespaceListTerm ) }

        self.assertEqual( pseudos[ 'artist' ].depth, 0 )
        self.assertEqual( pseudos[ 'ns' ].depth, 0 )
        self.assertEqual( pseudos[ 'ns.subns' ].depth, 1 )

        by_tag = { term.GetTag(): term for term in listbox._ordered_terms if not isinstance( term, HXNamespaceListTerm ) }

        # FakeMetrics gives 8px per char, step is 4 chars = 32px

        self.assertEqual( controller.GetIndentPixels( by_tag[ 'artist:ar1' ] ), 32 )
        self.assertEqual( controller.GetIndentPixels( by_tag[ 'ns.subns:bbb' ] ), 64 )
        self.assertEqual( controller.GetIndentPixels( pseudos[ 'artist' ] ), 0 )
        self.assertEqual( controller.GetIndentPixels( pseudos[ 'ns.subns' ] ), 32 )

    # --- leaf rows drop the redundant namespace (0.7.0 finalize) ---

    def _RowsFor( self, listbox, tag ):

        return next( term for term in listbox._ordered_terms if not isinstance( term, HXNamespaceListTerm ) and term.GetTag() == tag )


    def test_tree_leaf_rows_drop_the_namespace_prefix( self ):

        listbox = self._MakeListBox( [ 'artist:ar1', 'character:ch1' ] )

        controller = self._AttachTree( listbox )

        # a leaf under its grouping row renders the bare subtag, colour kept

        rows = [ [ ( 'character:ch1', ( 0, 128, 0 ) ) ] ]

        controller.StripNamespaceFromRowTexts( self._RowsFor( listbox, 'character:ch1' ), rows )

        self.assertEqual( rows, [ [ ( 'ch1', ( 0, 128, 0 ) ) ] ] )

        # count suffixes ride along

        rows = [ [ ( 'character:ch1 (3)', ( 0, 128, 0 ) ) ] ]

        controller.StripNamespaceFromRowTexts( self._RowsFor( listbox, 'character:ch1' ), rows )

        self.assertEqual( rows, [ [ ( 'ch1 (3)', ( 0, 128, 0 ) ) ] ] )

        # only the leaf's OWN text (first of its first row) changes:
        # sibling connectors, ideal tags and parent rows keep theirs

        rows = [
            [ ( 'character:ch1', ( 0, 128, 0 ) ), ( ' -> ', ( 128, 0, 0 ) ), ( 'character:jane', ( 0, 128, 0 ) ) ],
            [ ( '    species:canid', ( 0, 0, 128 ) ) ],
        ]

        controller.StripNamespaceFromRowTexts( self._RowsFor( listbox, 'character:ch1' ), rows )

        self.assertEqual( rows[ 0 ][ 0 ], ( 'ch1', ( 0, 128, 0 ) ) )
        self.assertEqual( rows[ 0 ][ 1 ], ( ' -> ', ( 128, 0, 0 ) ) )
        self.assertEqual( rows[ 0 ][ 2 ], ( 'character:jane', ( 0, 128, 0 ) ) )
        self.assertEqual( rows[ 1 ][ 0 ], ( '    species:canid', ( 0, 0, 128 ) ) )

        # grouping rows are never stripped

        pseudo = next( term for term in listbox._ordered_terms if isinstance( term, HXNamespaceListTerm ) )

        rows = [ [ ( '+ character', ( 0, 128, 0 ) ) ] ]

        controller.StripNamespaceFromRowTexts( pseudo, rows )

        self.assertEqual( rows, [ [ ( '+ character', ( 0, 128, 0 ) ) ] ] )


    def test_dotted_namespace_strips_the_whole_prefix( self ):

        listbox = self._MakeListBox( [ 'ns.subns:bbb' ] )

        controller = self._AttachTree( listbox )

        rows = [ [ ( 'ns.subns:bbb', ( 1, 2, 3 ) ) ] ]

        controller.StripNamespaceFromRowTexts( self._RowsFor( listbox, 'ns.subns:bbb' ), rows )

        self.assertEqual( rows, [ [ ( 'bbb', ( 1, 2, 3 ) ) ] ] )


    def test_root_leaves_and_flat_lists_keep_their_text( self ):

        # an unnamespaced root leaf has no namespace above to repeat

        listbox = self._MakeListBox( [ 'dog', 'character:ch1' ] )

        controller = self._AttachTree( listbox )

        rows = [ [ ( 'dog', ( 1, 2, 3 ) ) ] ]

        controller.StripNamespaceFromRowTexts( self._RowsFor( listbox, 'dog' ), rows )

        self.assertEqual( rows, [ [ ( 'dog', ( 1, 2, 3 ) ) ] ] )

        # flat mode: namespaced tags keep their prefix too

        flat_box = self._MakeListBox( [ 'character:ch1' ] )

        self._SetMode( 'search_page', HXTagListTrees.MODE_FLAT )

        HXTagListTrees.AttachToListBox( flat_box, 'search_page' )

        flat_controller = HXTagListTrees.GetController( flat_box )

        self.assertIsNotNone( flat_controller )

        rows = [ [ ( 'character:ch1', ( 1, 2, 3 ) ) ] ]

        flat_controller.StripNamespaceFromRowTexts( flat_box._ordered_terms[ 0 ], rows )

        self.assertEqual( rows, [ [ ( 'character:ch1', ( 1, 2, 3 ) ) ] ] )


    def test_text_without_the_prefix_is_left_alone( self ):

        # the client can hide namespaces entirely -- the rendered text
        # then already starts with the subtag, and nothing matches

        listbox = self._MakeListBox( [ 'character:ch1' ] )

        controller = self._AttachTree( listbox )

        rows = [ [ ( 'ch1', ( 1, 2, 3 ) ) ] ]

        controller.StripNamespaceFromRowTexts( self._RowsFor( listbox, 'character:ch1' ), rows )

        self.assertEqual( rows, [ [ ( 'ch1', ( 1, 2, 3 ) ) ] ] )


    def test_strip_survives_broken_input( self ):

        listbox = self._MakeListBox( [ 'character:ch1' ] )

        controller = self._AttachTree( listbox )

        term = self._RowsFor( listbox, 'character:ch1' )

        class Rude:

            def GetTag( self ):

                raise RuntimeError( 'no tag for you' )

        with contextlib.redirect_stdout( io.StringIO() ) as captured_out, contextlib.redirect_stderr( io.StringIO() ) as captured_err:

            # a raising term is caught inside (one traceback on stderr,
            # rows kept)

            rude_rows = [ [ ( 'character:ch1', ( 1, 2, 3 ) ) ] ]

            controller.StripNamespaceFromRowTexts( Rude(), rude_rows )

            self.assertEqual( rude_rows, [ [ ( 'character:ch1', ( 1, 2, 3 ) ) ] ] )

            # empty and missing row lists are a silent no-op

            controller.StripNamespaceFromRowTexts( term, [] )
            controller.StripNamespaceFromRowTexts( term, None )

        self.assertEqual( captured_out.getvalue(), '' )
        self.assertEqual( captured_err.getvalue().count( 'Traceback' ), 1 )


    def test_adjust_list_box_row_texts_hook( self ):

        # the _Redraw patch hook funnels into the controller, and a
        # missing controller is a silent no-op

        output = io.StringIO()

        rows = [ [ ( 'character:ch1', ( 1, 2, 3 ) ) ] ]

        with contextlib.redirect_stdout( output ):

            HXHooks.AdjustListBoxRowTexts( object(), None, rows ) # no controller attached

        self.assertEqual( rows, [ [ ( 'character:ch1', ( 1, 2, 3 ) ) ] ] )
        self.assertEqual( output.getvalue(), '' )

        listbox = self._MakeListBox( [ 'character:ch1' ] )

        self._AttachTree( listbox )

        term = self._RowsFor( listbox, 'character:ch1' )

        with contextlib.redirect_stdout( output ):

            HXHooks.AdjustListBoxRowTexts( listbox, term, rows )

        self.assertEqual( rows, [ [ ( 'ch1', ( 1, 2, 3 ) ) ] ] )
        self.assertEqual( output.getvalue(), '' )


    def test_draw_background_tree_tags( self ):

        # the media viewer's background copy: flat mode falls back to
        # the native painting, tree mode paints the hover window's rows

        listbox = self._MakeListBox( [ 'artist:ar1', 'character:ch1', 'character:ch2' ] )

        self._AttachTree( listbox, 'media_viewer' )

        class FakePainter:

            def __init__( self ):

                self.drawn = []
                self.pens = []

            def save( self ): pass

            def restore( self ): pass

            def setFont( self, font ): pass

            def fontMetrics( self ):

                class Metrics:

                    def height( self ):

                        return 16

                return Metrics()

            def setPen( self, pen ):

                self.pens.append( pen.colour.rgb )

        class FakePen:

            def __init__( self, colour ):

                self.colour = colour

        class FakeColour:

            def __init__( self, r, g, b ):

                self.rgb = ( r, g, b )

        class FakeGUIFunctions:
            """The two ClientGUIFunctions helpers the drawing uses."""

            @staticmethod
            def GetTextSizeFromPainter( painter, text ):

                return ( 'size', text )

            @staticmethod
            def DrawText( painter, x, y, text ):

                painter.drawn.append( ( text, x, y ) )

        class FakeHover:

            def __init__( self, listbox ):

                self._tags = listbox

            def GetListBoxFont( self ):

                return 'font'

        class FakeCanvas:

            _right_notes_hover = None

            def __init__( self, hover ):

                self._tags_hover = hover

        qtpy_stub = types.ModuleType( 'qtpy' )
        qtpy_stub.QtGui = types.SimpleNamespace( QPen = FakePen, QColor = FakeColour )

        gui_stub = types.ModuleType( 'hydrus.client.gui' )
        gui_stub.ClientGUIFunctions = FakeGUIFunctions

        painter = FakePainter()

        with mock.patch.dict( sys.modules, { 'qtpy' : qtpy_stub, 'hydrus.client.gui' : gui_stub } ):

            # tree mode: painted, and the rows mirror the listbox

            self.assertTrue( HXTagListTrees.DrawBackgroundTreeTags( FakeCanvas( FakeHover( listbox ) ), painter ) )

            # flat mode: not painted (the native flat drawing runs)

            self._SetMode( 'media_viewer', HXTagListTrees.MODE_FLAT )

            output = io.StringIO()

            with contextlib.redirect_stdout( output ):

                self.assertFalse( HXTagListTrees.DrawBackgroundTreeTags( FakeCanvas( FakeHover( listbox ) ), FakePainter() ) )

            self.assertEqual( output.getvalue(), '' )

            # a canvas without the hover listbox: also falls back quietly

            self._SetMode( 'media_viewer', HXTagListTrees.MODE_TREE )

            with contextlib.redirect_stdout( output ):

                self.assertFalse( HXTagListTrees.DrawBackgroundTreeTags( object(), painter ) )

            self.assertEqual( output.getvalue(), '' )

        # grouping rows and bare-subtag leaves, in order, depth-indented

        self.assertEqual(
            [ ( text, x ) for ( text, x, y ) in painter.drawn ],
            [
                ( '- artist', 7 ),
                ( 'ar1', 7 + 32 ),
                ( '- character', 7 ),
                ( 'ch1', 7 + 32 ),
                ( 'ch2', 7 + 32 ),
            ]
        )

        # every row keeps its namespace colour, prefix or not

        self.assertEqual( painter.pens, [ ( 0, 128, 0 ) ] * 5 )

    def test_unnamespaced_tags_are_root_leaves( self ):
        listbox = self._MakeListBox( [ 'dog', 'artist:ar1' ] )

        self._AttachTree( listbox )

        paths_and_tags = [ getattr( term, 'path', None ) or term.GetTag() for term in listbox._ordered_terms ]

        self.assertEqual( paths_and_tags, [ 'artist', 'artist:ar1', 'dog' ] )

    def test_a_tag_that_is_also_a_namespace_carries_children( self ):

        listbox = self._MakeListBox( [ 'ns', 'ns:x' ] )

        self._AttachTree( listbox )

        # 'ns' stays a real term (its own tag), 'x' nests under it

        self.assertEqual(
            [ getattr( term, 'path', None ) or term.GetTag() for term in listbox._ordered_terms ],
            [ 'ns', 'ns:x' ]
        )

        self.assertFalse( any( isinstance( term, HXNamespaceListTerm ) for term in listbox._ordered_terms ) )

    # --- collapse / expand ---

    def test_collapse_hides_the_branch_and_carries_its_tags( self ):

        listbox = self._MakeListBox( [ 'ns:aaa', 'ns.subns:bbb', 'ns.subns:ccc', 'artist:ar1' ] )

        self._AttachTree( listbox )

        pseudos = { term.path: term for term in listbox._ordered_terms if isinstance( term, HXNamespaceListTerm ) }

        pseudos[ 'ns' ].expanded = False

        HXTagListTrees.GetController( listbox ).Rebuild()

        # only the collapsed node, its artist sibling and the leaves
        # outside the branch remain

        self.assertEqual(
            [ getattr( term, 'path', None ) or term.GetTag() for term in listbox._ordered_terms ],
            [ 'artist', 'artist:ar1', 'ns' ]
        )

        self.assertEqual( listbox._total_positional_rows, 3 )

        # the collapsed node answers with its whole branch, so context /
        # copy consumers still see the complete tag set

        self.assertEqual( pseudos[ 'ns' ].GetTags(), { 'ns:aaa', 'ns.subns:bbb', 'ns.subns:ccc' } )

        self.assertEqual( set( pseudos[ 'ns' ].GetCopyableTexts() ), { 'ns:aaa', 'ns.subns:bbb', 'ns.subns:ccc' } )

        # an expanded node owns no tags

        pseudos[ 'artist' ].expanded = True

        self.assertEqual( pseudos[ 'artist' ].GetTags(), set() )

        # the visible set includes the collapsed branch through the node

        self.assertEqual( listbox.GetTags(), { 'ns:aaa', 'ns.subns:bbb', 'ns.subns:ccc', 'artist:ar1' } )

    def test_click_on_a_grouping_row_toggles( self ):

        listbox = self._MakeListBox( [ 'character:ch1', 'character:ch2' ] )

        self._AttachTree( listbox )

        controller = HXTagListTrees.GetController( listbox )

        # row 0 is the 'character' grouping row

        self.assertTrue( controller.HandleClick( FakeClickEvent( 0 ) ) )

        self.assertEqual(
            [ getattr( term, 'path', None ) or term.GetTag() for term in listbox._ordered_terms ],
            [ 'character' ]
        )

        self.assertEqual( listbox._inner.updates, 1 )
        self.assertEqual( listbox.virtual_size_calls, 1 )

        # click again: back

        self.assertTrue( controller.HandleClick( FakeClickEvent( 0 ) ) )

        self.assertEqual( listbox._total_positional_rows, 3 )

    def test_click_falls_through_for_real_rows_and_other_buttons( self ):

        listbox = self._MakeListBox( [ 'character:ch1' ] )

        self._AttachTree( listbox )

        controller = HXTagListTrees.GetController( listbox )

        # row 1 is the real 'character:ch1' row

        self.assertFalse( controller.HandleClick( FakeClickEvent( 1 ) ) )

        # a right click on the grouping row opens the menu, not the tree

        self.assertFalse( controller.HandleClick( FakeClickEvent( 0, button = 2 ) ) )

        # out-of-bounds rows are not ours either

        self.assertFalse( controller.HandleClick( FakeClickEvent( 99 ) ) )

        # in flat mode nothing is ever consumed

        self._SetMode( 'search_page', HXTagListTrees.MODE_FLAT )

        HXTagListTrees.GetController( listbox ).RefreshAfterSettingsChange()

        self.assertFalse( controller.HandleClick( FakeClickEvent( 0 ) ) )

    # --- flat <-> tree ---

    def test_flat_mode_leaves_upstream_state_alone( self ):

        listbox = self._MakeListBox( [ 'artist:ar1', 'ns:aaa' ] )

        # flat is the default: attaching must not touch the layout

        HXTagListTrees.AttachToListBox( listbox, 'manage_tags' )

        self.assertEqual(
            [ term.GetTag() for term in listbox._ordered_terms ],
            [ 'artist:ar1', 'ns:aaa' ]
        )

        self.assertEqual( listbox.sort_calls, 0 )

    def test_switching_back_to_flat_restores_native_sort( self ):

        listbox = self._MakeListBox( [ 'ns:aaa', 'artist:ar1' ] )

        self._AttachTree( listbox, 'manage_tags' )

        self.assertEqual( len( listbox.GetNamespacePaths() ), 2 )

        self._SetMode( 'manage_tags', HXTagListTrees.MODE_FLAT )

        HXTagListTrees.NotifyDisplaySettingsChanged()

        self.assertEqual( listbox.GetNamespacePaths(), [] )

        self.assertEqual(
            [ term.GetTag() for term in listbox._ordered_terms ],
            [ 'artist:ar1', 'ns:aaa' ] # the fake's native (label) sort
        )

    def test_settings_change_refreshes_live_lists( self ):

        listbox = self._MakeListBox( [ 'artist:ar1' ] )

        HXTagListTrees.AttachToListBox( listbox, 'media_viewer' )

        self.assertEqual( listbox.GetNamespacePaths(), [] )

        # the options commit flips the mode; the live list re-layouts

        self._SetMode( 'media_viewer', HXTagListTrees.MODE_TREE )

        self.assertEqual( listbox.GetNamespacePaths(), [ 'artist' ] )

        self._SetMode( 'media_viewer', HXTagListTrees.MODE_FLAT )

        self.assertEqual( listbox.GetNamespacePaths(), [] )

    # --- upstream machinery safety ---

    def test_end_to_end_media_change_flow( self ):
        """Replays the real upstream sequence on a data change:
        counters move first, then _UpdateTerms appends/removes visible
        terms, then _Sort fires its hook, then _DataHasChanged fires
        its hook -- and the tree must come out right every time."""

        listbox = FakeListBox()

        self._AttachTree( listbox )

        # media change 1: two tags arrive

        listbox._current_tags_to_count = { 'artist:ar1': 2, 'ns:aaa': 1 }

        listbox._ordered_terms = [ FakeTagTerm( 'artist:ar1', 2 ), FakeTagTerm( 'ns:aaa', 1 ) ]

        HXHooks.ListBoxTagsSorted( listbox ) # the _Sort-end hook
        HXHooks.ListBoxDataChanging( listbox ) # the _DataHasChanged hook

        self.assertEqual(
            [ getattr( term, 'path', None ) or term.GetTag() for term in listbox._ordered_terms ],
            [ 'artist', 'artist:ar1', 'ns', 'ns:aaa' ]
        )

        # collapse the 'ns' branch by clicking its row (row index 2)

        controller = HXTagListTrees.GetController( listbox )

        self.assertTrue( controller.HandleClick( FakeClickEvent( 2 ) ) )

        self.assertEqual( listbox._total_positional_rows, 3 )

        # media change 2 while collapsed: ns:aaa leaves, character:ch1
        # arrives (upstream only ever appends/removes VISIBLE terms)

        listbox._current_tags_to_count = { 'artist:ar1': 2, 'character:ch1': 5 }

        visible = [ term for term in listbox._ordered_terms if not isinstance( term, HXNamespaceListTerm ) ]

        listbox._ordered_terms = visible + [ FakeTagTerm( 'character:ch1', 5 ) ]

        HXHooks.ListBoxTagsSorted( listbox )

        HXHooks.ListBoxDataChanging( listbox )

        # the zero-count ns branch vanished entirely, the new tag grew
        # its own branch -- all from the counters, not from the visible
        # term list

        self.assertEqual(
            [ getattr( term, 'path', None ) or term.GetTag() for term in listbox._ordered_terms ],
            [ 'artist', 'artist:ar1', 'character', 'character:ch1' ]
        )

        # and expanding again after the data moved around still works

        pseudos = { term.path: term for term in listbox._ordered_terms if isinstance( term, HXNamespaceListTerm ) }

        self.assertEqual( pseudos[ 'character' ].expanded, True )

    def test_upstream_sort_of_the_mixed_list_never_raises( self ):

        listbox = self._MakeListBox( [ 'artist:ar1', 'ns:aaa', 'dog', 'ns.subns:bbb' ] )

        self._AttachTree( listbox )

        # upstream _Sort sorts pseudo + real together before our hook
        # re-applies the tree

        try:

            listbox._Sort()

        except TypeError as e:

            self.fail( f'mixed listbox sort raised: {e}' )

        # and the hook restores the tree order

        HXTagListTrees.GetController( listbox ).Rebuild()

        self.assertEqual(
            [ getattr( term, 'path', None ) or term.GetTag() for term in listbox._ordered_terms ],
            [ 'artist', 'artist:ar1', 'dog', 'ns', 'ns:aaa', 'ns.subns', 'ns.subns:bbb' ]
        )

    def test_hidden_selected_terms_are_pruned( self ):

        listbox = self._MakeListBox( [ 'ns:aaa', 'artist:ar1' ] )

        self._AttachTree( listbox )

        aaa = next( term for term in listbox._ordered_terms if getattr( term, 'tag', None ) == 'ns:aaa' or term.GetTag() == 'ns:aaa' )

        listbox._selected_terms = { aaa }

        pseudos = { term.path: term for term in listbox._ordered_terms if isinstance( term, HXNamespaceListTerm ) }

        pseudos[ 'ns' ].expanded = False

        HXTagListTrees.GetController( listbox ).Rebuild()

        # the hidden term's selection is gone

        self.assertNotIn( aaa, listbox._selected_terms )

    def test_counts_sum_over_the_branch( self ):

        listbox = FakeListBox( include_counts = True )

        listbox.SetTerms( [
            FakeTagTerm( 'character:ch1', current_count = 3, pending_count = 1 ),
            FakeTagTerm( 'character:ch2', current_count = 2 ),
            FakeTagTerm( 'artist:ar1', current_count = 7 ),
        ] )

        self._AttachTree( listbox )

        pseudos = { term.path: term for term in listbox._ordered_terms if isinstance( term, HXNamespaceListTerm ) }

        self.assertEqual( pseudos[ 'character' ].current_count, 5 )
        self.assertEqual( pseudos[ 'character' ].pending_count, 1 )
        self.assertEqual( pseudos[ 'artist' ].current_count, 7 )

        # and the row text renders the branch totals

        ( rows, ) = pseudos[ 'character' ].GetRowsOfPresentationTextsWithNamespaces( True, False, '', None, False, False )

        self.assertEqual( rows[ 0 ], ( '- character (5) (+1)', 'namespace', 'character' ) )

        # collapsed marker flips with the state

        pseudos[ 'character' ].expanded = False

        ( rows, ) = pseudos[ 'character' ].GetRowsOfPresentationTextsWithNamespaces( True, False, '', None, False, False )

        self.assertTrue( rows[ 0 ][ 0 ].startswith( '+ character' ) )

    def test_hover_window_lists_show_markers_without_counts( self ):

        listbox = FakeListBox( include_counts = False )

        listbox.SetTerms( [ FakeTagTerm( 'character:ch1', current_count = 3 ) ] )

        self._AttachTree( listbox )

        pseudos = { term.path: term for term in listbox._ordered_terms if isinstance( term, HXNamespaceListTerm ) }

        ( rows, ) = pseudos[ 'character' ].GetRowsOfPresentationTextsWithNamespaces( True, False, '', None, False, False )

        self.assertEqual( rows[ 0 ], ( '- character', 'namespace', 'character' ) )

    # --- the pseudo-term contract ---

    def test_pseudo_term_hash_never_collides_with_real_terms( self ):

        pseudo = HXNamespaceListTerm( 'artist', 'artist' )

        real = FakeTagTerm( 'artist' )

        self.assertNotEqual( hash( pseudo ), hash( real ) )

        self.assertNotEqual( pseudo, real )

        self.assertNotEqual( real, pseudo )

    def test_pseudo_term_less_than_handles_everything( self ):

        pseudo = HXNamespaceListTerm( 'artist', 'artist' )

        other_pseudo = HXNamespaceListTerm( 'ns', 'ns' )

        real = FakeTagTerm( 'zzz' )

        self.assertIsInstance( pseudo < other_pseudo, bool )
        self.assertIsInstance( pseudo < real, bool )

        # even a broken term object must not explode the comparison

        class Broken:

            def GetCopyableTexts( self ):

                raise Exception()

        self.assertTrue( pseudo < Broken() )

    def test_pseudo_term_async_and_predicate_noops( self ):

        pseudo = HXNamespaceListTerm( 'ns.subns', 'subns' )

        self.assertEqual( pseudo.GetSearchPredicates(), [] )
        self.assertEqual( pseudo.GetRowCount( True ), 1 )
        self.assertIsNone( pseudo.GetSimpleSortText() )
        self.assertEqual( pseudo.GetBestTag(), 'ns.subns' )
        self.assertEqual( pseudo.GetTag(), 'ns.subns' )
        self.assertFalse( pseudo.CanFadeColours() )

        pseudo.SetIdealTag( 'whatever' )
        pseudo.SetParents( [ 'a', 'b' ] )
        pseudo.UpdateFromOtherTerm( None ) # must not raise

    def test_pseudo_rows_text_without_counts( self ):

        pseudo = HXNamespaceListTerm( 'ns', 'ns' )

        pseudo.show_counts = False
        pseudo.pending_count = 2

        ( rows, ) = pseudo.GetRowsOfPresentationTextsWithNamespaces( True, False, '', None, False, False )

        self.assertEqual( rows[ 0 ], ( '- ns (+)', 'namespace', 'ns' ) )

    # --- attach funnels ---

    def test_attach_rejects_unknown_location_and_survives_raising_listboxes( self ):

        with contextlib.redirect_stdout( io.StringIO() ) as captured:

            HXTagListTrees.AttachToListBox( FakeListBox(), 'nope' )

            class ExplodingListBox( FakeListBox ):

                def __init__( self ):

                    raise Exception( 'no constructor for you' )

            try:

                ExplodingListBox()

            except Exception:

                pass # make the class, not the attach, raise below instead

            class BadAttributeListBox:

                _hx_tree_controller = None

                def __setattr__( self, name, value ):

                    raise Exception( 'read-only' )

            HXTagListTrees.AttachToListBox( BadAttributeListBox(), 'search_page' )

        # unknown locations are a silent no-op; failures only print

        self.assertEqual( captured.getvalue(), '' )

    def test_get_controller_returns_none_for_strangers( self ):

        self.assertIsNone( HXTagListTrees.GetController( FakeListBox() ) )

        stranger = types.SimpleNamespace( _hx_tree_controller = 'garbage' )

        self.assertIsNone( HXTagListTrees.GetController( stranger ) )



    # --- the 0.8.0 tree presentation settings ---

    def test_indent_setting_round_trip_and_validation( self ):

        self.assertEqual( HXTagListTrees.GetIndentStepChars(), 4 )

        HXTagListTrees.SetIndentStepChars( 8 )

        self.assertEqual( HXTagListTrees.GetIndentStepChars(), 8 )

        # clamped into range

        HXTagListTrees.SetIndentStepChars( 99 )

        self.assertEqual( HXTagListTrees.GetIndentStepChars(), 16 )

        HXTagListTrees.SetIndentStepChars( -3 )

        self.assertEqual( HXTagListTrees.GetIndentStepChars(), 0 )

        # and persisted through the settings layer

        self.assertEqual( self.settings.GetUISetting( HXTagListTrees.INDENT_SETTING ), 0 )

        with self.assertRaises( ValueError ):

            HXTagListTrees.SetIndentStepChars( 'wide' )


    def test_indent_setting_drives_the_pixel_step( self ):

        listbox = self._MakeListBox( [ 'artist:ar1', 'artist:ar2', 'ns:aaa' ] )

        controller = self._AttachTree( listbox, 'search_page' )

        # the FakeListBox metrics answer a fixed 10px per 'n'

        HXTagListTrees.SetIndentStepChars( 4 )

        self.assertEqual( controller.GetIndentPixels( HXTagListTrees.GetController( listbox )._namespace_terms[ 'artist' ] ), 0 )

        leaf = next( term for term in listbox._ordered_terms if term.GetTag() == 'artist:ar1' )

        self.assertEqual( controller.GetIndentPixels( leaf ), 32 )

        # changing the setting re-layouts live lists and the step follows

        HXTagListTrees.SetIndentStepChars( 2 )

        self.assertEqual( controller.GetIndentPixels( leaf ), 16 )

        # zero indent: flat-left rows

        HXTagListTrees.SetIndentStepChars( 0 )

        self.assertEqual( controller.GetIndentPixels( leaf ), 0 )


    def test_collapse_state_is_remembered_per_path_and_place( self ):

        listbox = self._MakeListBox( [ 'artist:ar1', 'character:ch1', 'ns:aaa' ] )

        controller = self._AttachTree( listbox, 'search_page' )

        artist_term = controller._namespace_terms[ 'artist' ]

        self.assertTrue( artist_term.expanded ) # starts expanded

        # collapse it (what a click does)

        artist_term.expanded = False

        HXTagListTrees._RememberExpandedState( 'search_page', 'artist', False )

        # a fresh listbox of the SAME place picks the state up...

        listbox2 = self._MakeListBox( [ 'artist:ar1', 'character:ch1' ] )

        self._AttachTree( listbox2, 'search_page' )

        self.assertFalse( HXTagListTrees.GetController( listbox2 )._namespace_terms[ 'artist' ].expanded )
        self.assertTrue( HXTagListTrees.GetController( listbox2 )._namespace_terms[ 'character' ].expanded )

        # ...but another place does not

        listbox3 = self._MakeListBox( [ 'artist:ar1' ] )

        self._AttachTree( listbox3, 'manage_tags' )

        self.assertTrue( HXTagListTrees.GetController( listbox3 )._namespace_terms[ 'artist' ].expanded )

        # and the state round-trips through the settings layer

        state = self.settings.GetUISetting( HXTagListTrees.TREE_STATE_SETTING )

        self.assertEqual( state[ 'search_page' ][ 'artist' ], False )


    def test_start_collapsed_option( self ):

        HXTagListTrees.SetStartCollapsed( True )

        listbox = self._MakeListBox( [ 'artist:ar1', 'ns:aaa' ] )

        controller = self._AttachTree( listbox, 'search_page' )

        self.assertFalse( controller._namespace_terms[ 'artist' ].expanded )
        self.assertFalse( controller._namespace_terms[ 'ns' ].expanded )

        # an explicit toggle still wins for that path

        HXTagListTrees._RememberExpandedState( 'search_page', 'ns', True )

        listbox2 = self._MakeListBox( [ 'artist:ar1', 'ns:aaa' ] )

        self._AttachTree( listbox2, 'search_page' )

        self.assertFalse( HXTagListTrees.GetController( listbox2 )._namespace_terms[ 'artist' ].expanded )
        self.assertTrue( HXTagListTrees.GetController( listbox2 )._namespace_terms[ 'ns' ].expanded )


    def test_expand_all_and_collapse_all( self ):

        HXTagListTrees.SetStartCollapsed( True )

        listbox = self._MakeListBox( [ 'artist:ar1', 'character:ch1', 'ns:aaa' ] )

        controller = self._AttachTree( listbox, 'search_page' )

        self.assertFalse( controller._namespace_terms[ 'artist' ].expanded )

        controller.ExpandAll()

        self.assertTrue( all( term.expanded for term in controller._namespace_terms.values() ) )

        # the branches are visible again (3 leaves + 3 grouping rows)

        self.assertEqual( listbox._total_positional_rows, 6 )

        controller.CollapseAll()

        self.assertFalse( any( term.expanded for term in controller._namespace_terms.values() ) )

        # only the grouping rows remain

        self.assertEqual( listbox._total_positional_rows, 3 )

        # and the collapse-all is remembered

        state = self.settings.GetUISetting( HXTagListTrees.TREE_STATE_SETTING )

        self.assertEqual( state[ 'search_page' ][ 'artist' ], False )


    def test_real_term_count_ignores_grouping_rows_and_folds( self ):

        listbox = self._MakeListBox( [
            'character:ch2',
            'ns.subns:ccc',
            'character:ch1',
            'ns.subns:bbb',
            'artist:ar1',
            'ns:aaa',
        ] )

        controller = self._AttachTree( listbox, 'search_page' )

        # 6 real tags, 4 grouping rows

        self.assertEqual( len( listbox._ordered_terms ), 10 )

        self.assertEqual( controller.GetRealTermCount(), 6 )

        # collapsing branches must not change the number

        controller.CollapseAll()

        self.assertEqual( controller.GetRealTermCount(), 6 )

        # a fresh listbox with the state remembered stays 6

        listbox2 = self._MakeListBox( [
            'character:ch2',
            'ns.subns:ccc',
            'character:ch1',
            'ns.subns:bbb',
            'artist:ar1',
            'ns:aaa',
        ] )

        controller2 = self._AttachTree( listbox2, 'search_page' )

        self.assertEqual( controller2.GetRealTermCount(), 6 )


    def test_real_term_count_without_counters_counts_collapsed_descendants( self ):

        # a listbox without the counter machinery falls back to visible
        # terms + collapsed descendants

        listbox = self._MakeListBox( [ 'artist:ar1', 'artist:ar2', 'ns:aaa' ] )
        listbox._include_counts = False

        # a listbox without the counter machinery at all

        del listbox._current_tags_to_count
        del listbox._deleted_tags_to_count
        del listbox._pending_tags_to_count
        del listbox._petitioned_tags_to_count

        controller = self._AttachTree( listbox, 'search_page' )

        self.assertIsNone( controller._GetCurrentTags() )

        self.assertEqual( controller.GetRealTermCount(), 3 )

        controller.CollapseAll()

        self.assertEqual( controller.GetRealTermCount(), 3 )


if __name__ == '__main__':

    unittest.main()
