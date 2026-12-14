# Hydrus Extended — WTFPL

"""Regression tests for the HXHooks entry points (no Qt required).

The upstream patches call these hooks with fixed signatures; a hook that
forwards the wrong number of arguments (see 0.1.1: the extended menubar
passed `frame` twice) silently breaks its feature, because _SafeCall
swallows the TypeError and only prints it.

HXUIActions normally needs Qt, so a stub `hx.ui` module is injected into
sys.modules for the duration of each hook call. _SafeCall is silent on
success, so every happy-path test also asserts that nothing was printed.

The hx.kvmeta: search hooks need `hydrus.client.search`, which does not
exist in a bare test run, so a stub module with a fake Predicate class is
injected the same way.
"""

import contextlib
import io
import sys
import types
import unittest
from unittest import mock

from hx import HXBootstrap
from hx import HXHooks
from hx.services.kvmeta import KVSearch


class TestHooks( unittest.TestCase ):

    def setUp( self ):

        self._frame = object()
        self._controller = object()


    def _MakeUIStub( self, calls: list, raise_on = None ) -> types.ModuleType:

        ui_actions = types.ModuleType( 'HXUIActions' )

        for action in ( 'MainFrameReady', 'BuildMenubarMenu', 'LaunchManageKVMetaDialog', 'AddTagWikiMenuItems' ):

            def callback( *args, _action = action ):

                if raise_on == _action:

                    raise RuntimeError( f'{_action} exploded' )

                calls.append( ( _action, args ) )

            setattr( ui_actions, action, callback )

        ui_stub = types.ModuleType( 'hx.ui' )
        ui_stub.HXUIActions = ui_actions

        return ui_stub


    def _RunHook( self, hook, *hook_args ):

        calls = []
        output = io.StringIO()

        with (
            mock.patch.dict( sys.modules, { 'hx.ui' : self._MakeUIStub( calls ) } ),
            mock.patch.object( HXBootstrap, 'StartManager' ) as start_manager,
            mock.patch.object( HXBootstrap, 'ShutdownManager' ) as shutdown_manager,
            contextlib.redirect_stdout( output )
        ):

            result = hook( *hook_args )

        return ( calls, start_manager, shutdown_manager, result, output.getvalue() )


    def _AssertSilent( self, output: str ):

        self.assertEqual( output, '', 'the hook printed an error:\n' + output )


    def test_controller_model_initialised( self ):

        ( calls, start, shutdown, result, output ) = self._RunHook( HXHooks.ControllerModelInitialised, self._controller )

        start.assert_called_once_with( self._controller )
        shutdown.assert_not_called()
        self._AssertSilent( output )
        self.assertIsNone( result )


    def test_controller_shutdown_beginning( self ):

        ( calls, start, shutdown, result, output ) = self._RunHook( HXHooks.ControllerShutdownBeginning, self._controller )

        shutdown.assert_called_once_with()
        start.assert_not_called()
        self._AssertSilent( output )
        self.assertIsNone( result )


    def test_main_frame_initialised( self ):

        ( calls, start, shutdown, result, output ) = self._RunHook( HXHooks.MainFrameInitialised, self._frame )

        self.assertEqual( calls, [ ( 'MainFrameReady', ( self._frame, ) ) ] )
        self._AssertSilent( output )


    def test_initialise_menubar_extended( self ):

        # 0.1.1 regression: _SafeCall was handed `frame` twice, so work()
        # raised TypeError and the 'extended' menu never appeared

        ( calls, start, shutdown, result, output ) = self._RunHook( HXHooks.InitialiseMenubarExtended, self._frame )

        self.assertEqual( calls, [ ( 'BuildMenubarMenu', ( self._frame, ) ) ] )
        self._AssertSilent( output )


    def test_launch_manage_kvmeta_dialog( self ):

        medias = [ object() ]

        ( calls, start, shutdown, result, output ) = self._RunHook( HXHooks.LaunchManageKVMetaDialog, self._frame, medias )

        self.assertEqual( calls, [ ( 'LaunchManageKVMetaDialog', ( self._frame, medias ) ) ] )
        self._AssertSilent( output )

    def test_add_tag_wiki_menu_items( self ):

        # the tag listbox context menu hook (patch 0011) must forward
        # ( listbox, menu, tag ) -- wrong arity would silently kill the
        # 'tag wiki' menu item on every right-click

        listbox = object()
        menu = object()
        tag = 'species:dog'

        ( calls, start, shutdown, result, output ) = self._RunHook( HXHooks.AddTagWikiMenuItems, listbox, menu, tag )

        self.assertEqual( calls, [ ( 'AddTagWikiMenuItems', ( listbox, menu, tag ) ) ] )
        self._AssertSilent( output )

    def test_add_tag_wiki_menu_items_error_is_swallowed( self ):

        calls = []
        output = io.StringIO()

        with (
            mock.patch.dict( sys.modules, { 'hx.ui' : self._MakeUIStub( calls, raise_on = 'AddTagWikiMenuItems' ) } ),
            contextlib.redirect_stdout( output )
        ):

            result = HXHooks.AddTagWikiMenuItems( object(), object(), 'tag' )

        self.assertIsNone( result )
        self.assertEqual( calls, [] )
        self.assertIn( 'Hydrus Extended: error in tagwiki tag menu', output.getvalue() )


    def test_manage_tag_parents( self ):

        # the parents-dialog hook must forward ( win, tags ) and report
        # True so the patched menu skips the vanilla two-column dialog

        calls = []

        ui_actions = types.ModuleType( 'HXUIActions' )

        def launch( win, tags = None ):

            calls.append( ( win, tags ) )

        ui_actions.LaunchManageTagParentsTree = launch

        ui_stub = types.ModuleType( 'hx.ui' )
        ui_stub.HXUIActions = ui_actions

        output = io.StringIO()

        with (
            mock.patch.dict( sys.modules, { 'hx.ui' : ui_stub } ),
            contextlib.redirect_stdout( output )
        ):

            with_tags = HXHooks.ManageTagParents( self._frame, [ 'species:dog' ] )

            without_tags = HXHooks.ManageTagParents( self._frame )

            with_empty_tags = HXHooks.ManageTagParents( self._frame, [] )

        self.assertTrue( with_tags )
        self.assertTrue( without_tags )
        self.assertTrue( with_empty_tags )

        self.assertEqual( calls, [ ( self._frame, [ 'species:dog' ] ), ( self._frame, None ), ( self._frame, [] ) ] )

        self._AssertSilent( output.getvalue() )


    def test_manage_tag_parents_error_returns_false( self ):

        # a broken extension must return False so the caller falls back
        # to the built-in dialog (the menu entry never dies)

        ui_actions = types.ModuleType( 'HXUIActions' )

        def boom( win, tags = None ):

            raise RuntimeError( 'tree editor exploded' )

        ui_actions.LaunchManageTagParentsTree = boom

        ui_stub = types.ModuleType( 'hx.ui' )
        ui_stub.HXUIActions = ui_actions

        output = io.StringIO()

        with (
            mock.patch.dict( sys.modules, { 'hx.ui' : ui_stub } ),
            contextlib.redirect_stdout( output )
        ):

            result = HXHooks.ManageTagParents( self._frame, [ 'species:dog' ] )

        self.assertFalse( result )

        self.assertIn( 'Hydrus Extended: error in manage tag parents tree editor', output.getvalue() )


    def test_raising_action_never_escapes_the_hook( self ):

        calls = []
        output = io.StringIO()

        with (
            mock.patch.dict( sys.modules, { 'hx.ui' : self._MakeUIStub( calls, raise_on = 'BuildMenubarMenu' ) } ),
            contextlib.redirect_stdout( output )
        ):

            result = HXHooks.InitialiseMenubarExtended( object() )

        self.assertIsNone( result )
        self.assertEqual( calls, [] )
        self.assertIn( 'Hydrus Extended: error in extended menubar', output.getvalue() )


# --- hx.kvmeta: search hooks ---

class _FakePredicate:

    PREDICATE_TYPE_LABEL = 31

    def __init__( self, predicate_type, value, inclusive = True ):

        self.predicate_type = predicate_type
        self.value = value
        self.inclusive = inclusive

    def GetType( self ):

        return self.predicate_type

    def GetValue( self ):

        return self.value

    def GetInclusive( self ):

        return self.inclusive


def _MakeHydrusSearchStub():

    search_module = types.ModuleType( 'hydrus.client.search' )
    search_module.ClientSearchPredicate = types.SimpleNamespace(
        Predicate = _FakePredicate,
        PREDICATE_TYPE_LABEL = _FakePredicate.PREDICATE_TYPE_LABEL
    )

    stubs = {
        'hydrus' : types.ModuleType( 'hydrus' ),
        'hydrus.client' : types.ModuleType( 'hydrus.client' ),
        'hydrus.client.search' : search_module,
    }

    stubs[ 'hydrus' ].client = stubs[ 'hydrus.client' ]
    stubs[ 'hydrus.client' ].search = search_module

    return stubs


class _FakeSearchContext:

    def __init__( self, predicate_values ):

        self._predicates = [ _FakePredicate( _FakePredicate.PREDICATE_TYPE_LABEL, value, True ) for value in predicate_values ]

    def GetPredicates( self ):

        return list( self._predicates )


class _FakeDBModule:

    def __init__( self, known_hashes ):

        self._known = set( known_hashes )
        self.modules_hashes = self
        self.modules_hashes_local_cache = self
        self.has_hash_calls = 0
        self.get_hash_ids_calls = 0

    def HasHash( self, hash_bytes ):

        self.has_hash_calls += 1

        return hash_bytes in self._known

    def GetHashIds( self, hashes ):

        self.get_hash_ids_calls += 1

        return { sum( hash_bytes ) % 100000 for hash_bytes in hashes }


class _FakeKVMetaService:

    def __init__( self, hash_sets_by_call, stored_values = None ):

        # hash_sets_by_call: list of sets, one per expected FindHashes call

        self._hash_sets_by_call = list( hash_sets_by_call )
        self._stored_values = stored_values or {}
        self.find_calls = []

    def IsInitialised( self ):

        return True

    def FindHashes( self, key, operator, kv_value = None, limit = None ):

        self.find_calls.append( ( key, operator, kv_value ) )

        if not self._hash_sets_by_call:

            return []

        return list( self._hash_sets_by_call.pop( 0 ) )

    def GetAllForHash( self, hash_bytes ):

        return self._stored_values.get( hash_bytes, {} )


class TestKVMetaSearchHooks( unittest.TestCase ):

    def test_is_kvmeta_predicate_text( self ):

        self.assertTrue( HXHooks.IsKVMetaPredicateText( 'hx.kvmeta:key' ) )
        self.assertTrue( HXHooks.IsKVMetaPredicateText( '-hx.kvmeta:key=v' ) )
        self.assertFalse( HXHooks.IsKVMetaPredicateText( 'system:everything' ) )
        self.assertFalse( HXHooks.IsKVMetaPredicateText( 'blue eyes' ) )


    def test_is_kvmeta_search_predicate( self ):

        # the 0.6.0 gui-funnel hook: only fully-valid kvmeta LABEL
        # predicates count; summary labels, tags and malformed text do
        # not (the funnels keep dropping those)

        LABEL = _FakePredicate.PREDICATE_TYPE_LABEL

        good = [
            _FakePredicate( LABEL, 'hx.kvmeta:rating.score' ),
            _FakePredicate( LABEL, 'hx.kvmeta:rating.score=10' ),
            _FakePredicate( LABEL, '-hx.kvmeta:source.is-low-quality=true' ),
            _FakePredicate( LABEL, 'hx.kvmeta:rating.score>=8' ),
        ]

        bad = [
            _FakePredicate( LABEL, 'character tags' + chr( 0x2026 ) ),
            _FakePredicate( LABEL, 'system:everything' ),
            _FakePredicate( LABEL, 'hx.kvmeta:' ),
            _FakePredicate( LABEL, 'hx.kvmeta:BAD KEY' ),
            _FakePredicate( LABEL, 'hx.kvmeta:k>=not-a-number' ),
            _FakePredicate( 99, 'hx.kvmeta:key' ),
            _FakePredicate( 99, 'dog' ),
        ]

        with mock.patch.dict( sys.modules, _MakeHydrusSearchStub() ):

            for predicate in good:

                self.assertTrue( HXHooks.IsKVMetaSearchPredicate( predicate ), predicate.value )

            for predicate in bad:

                self.assertFalse( HXHooks.IsKVMetaSearchPredicate( predicate ), predicate.value )

            # non-string values never explode the hook

            self.assertFalse( HXHooks.IsKVMetaSearchPredicate( _FakePredicate( LABEL, None ) ) )

            exploding = types.SimpleNamespace( GetValue = lambda: 1 / 0, GetType = lambda: LABEL )

            self.assertFalse( HXHooks.IsKVMetaSearchPredicate( exploding ) )

    def test_parse_returns_label_predicate( self ):

        output = io.StringIO()

        with (
            mock.patch.dict( sys.modules, _MakeHydrusSearchStub() ),
            contextlib.redirect_stdout( output )
        ):

            predicate = HXHooks.ParseKVMetaPredicateString( 'hx.kvmeta:rating.score>=8' )

        self.assertIsInstance( predicate, _FakePredicate )
        self.assertEqual( predicate.predicate_type, _FakePredicate.PREDICATE_TYPE_LABEL )
        self.assertEqual( predicate.value, 'hx.kvmeta:rating.score>=8' )
        self.assertTrue( predicate.inclusive )
        self.assertEqual( output.getvalue(), '' )

    def test_parse_negation_keeps_inclusive_flag( self ):

        with mock.patch.dict( sys.modules, _MakeHydrusSearchStub() ):

            predicate = HXHooks.ParseKVMetaPredicateString( '-hx.kvmeta:rating.score' )

        self.assertEqual( predicate.value, '-hx.kvmeta:rating.score' )
        self.assertFalse( predicate.inclusive )

    def test_parse_non_kvmeta_or_invalid_returns_none( self ):

        with mock.patch.dict( sys.modules, _MakeHydrusSearchStub() ):

            self.assertIsNone( HXHooks.ParseKVMetaPredicateString( 'system:everything' ) )
            self.assertIsNone( HXHooks.ParseKVMetaPredicateString( 'blue eyes' ) )
            self.assertIsNone( HXHooks.ParseKVMetaPredicateString( 'hx.kvmeta:' ) )
            self.assertIsNone( HXHooks.ParseKVMetaPredicateString( 'hx.kvmeta:key>=not-a-number' ) )
            self.assertIsNone( HXHooks.ParseKVMetaPredicateString( None ) )

    def test_parse_error_returns_none( self ):

        exploding_stub = _MakeHydrusSearchStub()
        exploding_stub[ 'hydrus.client.search' ].ClientSearchPredicate = types.SimpleNamespace()

        with mock.patch.dict( sys.modules, exploding_stub ):

            # ClientSearchPredicate.Predicate is missing -> the hook must
            # swallow it and report 'not a predicate', never raise

            self.assertIsNone( HXHooks.ParseKVMetaPredicateString( 'hx.kvmeta:key' ) )

    def test_filter_no_kvmeta_predicates_is_a_noop( self ):

        # the fast path must not even wake the service or the db module

        search_context = _FakeSearchContext( [ 'system:everything', 'blue eyes' ] )
        db_module = _FakeDBModule( set() )
        query_hash_ids = { 1, 2, 3 }

        with mock.patch.object( HXBootstrap, 'GetKVMeta' ) as get_kvmeta:

            result = HXHooks.FilterHashIdsByKVMeta( db_module, search_context, query_hash_ids )

        self.assertIs( result, query_hash_ids )
        get_kvmeta.assert_not_called()
        self.assertEqual( db_module.has_hash_calls, 0 )

    def test_filter_inclusive_and_exclusive( self ):

        # two predicates:
        #   'hx.kvmeta:a' matches hashes summing to 10 and 20
        #   '-hx.kvmeta:b' matches hashes summing to 20 (excluded)

        search_context = _FakeSearchContext( [ 'hx.kvmeta:a', '-hx.kvmeta:b' ] )

        hash_a = ( 10 ).to_bytes( 32, 'big' )
        hash_b = ( 20 ).to_bytes( 32, 'big' )

        service = _FakeKVMetaService( [ { hash_a, hash_b }, { hash_b } ] )
        db_module = _FakeDBModule( { hash_a, hash_b } )

        with mock.patch.object( HXBootstrap, 'GetKVMeta', return_value = service ):

            result = HXHooks.FilterHashIdsByKVMeta( db_module, search_context, { 10, 20, 30 } )

        self.assertEqual( result, { 10 } )

        # 'hx.kvmeta:a' checked 2 hashes, '-hx.kvmeta:b' checked 1

        self.assertEqual( db_module.has_hash_calls, 3 )
        self.assertEqual( db_module.get_hash_ids_calls, 2 )

    def test_filter_unknown_hashes_are_dropped( self ):

        # kvmeta rows for hashes the main db no longer knows must not
        # reach GetHashIds (HasHash filters, nothing is ever inserted)

        search_context = _FakeSearchContext( [ 'hx.kvmeta:a' ] )

        known_hash = ( 10 ).to_bytes( 32, 'big' )
        orphan_hash = ( 20 ).to_bytes( 32, 'big' )

        service = _FakeKVMetaService( [ { known_hash, orphan_hash } ] )
        db_module = _FakeDBModule( { known_hash } )

        with mock.patch.object( HXBootstrap, 'GetKVMeta', return_value = service ):

            result = HXHooks.FilterHashIdsByKVMeta( db_module, search_context, { 10, 20 } )

        self.assertEqual( result, { 10 } )

    def test_filter_service_down_returns_input( self ):

        search_context = _FakeSearchContext( [ 'hx.kvmeta:a' ] )

        output = io.StringIO()

        with (
            mock.patch.object( HXBootstrap, 'GetKVMeta', return_value = None ),
            contextlib.redirect_stdout( output )
        ):

            result = HXHooks.FilterHashIdsByKVMeta( _FakeDBModule( set() ), search_context, { 1, 2 } )

        self.assertEqual( result, { 1, 2 } )
        self.assertIn( 'kvmeta service is not running', output.getvalue() )

    def test_filter_error_returns_input( self ):

        search_context = types.SimpleNamespace()  # no GetPredicates -> TypeError inside

        output = io.StringIO()

        with contextlib.redirect_stdout( output ):

            result = HXHooks.FilterHashIdsByKVMeta( object(), search_context, { 1, 2, 3 } )

        self.assertEqual( result, { 1, 2, 3 } )
        self.assertIn( 'Hydrus Extended: error in kvmeta search filter', output.getvalue() )

    def test_media_result_test( self ):

        from hx.services.kvmeta import KVTypes

        hash_bytes = ( 1 ).to_bytes( 32, 'big' )

        predicate = _FakePredicate( _FakePredicate.PREDICATE_TYPE_LABEL, 'hx.kvmeta:rating.score=10' )
        media_result = types.SimpleNamespace( GetHash = lambda: hash_bytes )

        service = _FakeKVMetaService( [], stored_values = { hash_bytes : { 'rating.score' : KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 10 ) } } )

        with mock.patch.object( HXBootstrap, 'GetKVMeta', return_value = service ):

            self.assertTrue( HXHooks.TestKVMetaPredicateOnMediaResult( predicate, media_result ) )

        service_missing = _FakeKVMetaService( [], stored_values = {} )

        with mock.patch.object( HXBootstrap, 'GetKVMeta', return_value = service_missing ):

            self.assertFalse( HXHooks.TestKVMetaPredicateOnMediaResult( predicate, media_result ) )

        # negated predicate: no value at all -> True

        negated = _FakePredicate( _FakePredicate.PREDICATE_TYPE_LABEL, '-hx.kvmeta:rating.score=10' )

        with mock.patch.object( HXBootstrap, 'GetKVMeta', return_value = service_missing ):

            self.assertTrue( HXHooks.TestKVMetaPredicateOnMediaResult( negated, media_result ) )

    def test_media_result_test_non_kvmeta_returns_none( self ):

        predicate = _FakePredicate( _FakePredicate.PREDICATE_TYPE_LABEL, 'just a label' )

        self.assertIsNone( HXHooks.TestKVMetaPredicateOnMediaResult( predicate, object() ) )

    def test_file_system_predicate_suggestions( self ):

        stats = [
            types.SimpleNamespace( key = 'rating.score', file_count = 5 ),
            types.SimpleNamespace( key = 'meta.title', file_count = 9 ),
        ]

        service = _FakeKVMetaService( [] )
        service.GetKeyStats = lambda prefix = None: stats

        output = io.StringIO()

        with (
            mock.patch.dict( sys.modules, _MakeHydrusSearchStub() ),
            mock.patch.object( HXBootstrap, 'GetKVMeta', return_value = service ),
            contextlib.redirect_stdout( output )
        ):

            predicates = HXHooks.GetKVMetaFileSystemPredicates()

        # sorted by file count desc

        self.assertEqual( [ p.value for p in predicates ], [ 'hx.kvmeta:meta.title', 'hx.kvmeta:rating.score' ] )
        self.assertEqual( output.getvalue(), '' )

    def test_file_system_predicate_suggestions_service_down( self ):

        with mock.patch.object( HXBootstrap, 'GetKVMeta', return_value = None ):

            self.assertEqual( HXHooks.GetKVMetaFileSystemPredicates(), [] )


class TestThumbnailIconHook( unittest.TestCase ):
    """The thumbnail paint hook (patch 0003): forwards all eight
    arguments to HXKVMetaIcons.DrawThumbnailIcons and adopts its return
    value -- wrong arity or a bad return silently kills the icon row on
    every repaint."""

    def _RunWithIconStub( self, draw_func, *hook_args ):

        kvmeta_icons = types.ModuleType( 'HXKVMetaIcons' )
        kvmeta_icons.DrawThumbnailIcons = draw_func

        ui_stub = types.ModuleType( 'hx.ui' )
        ui_stub.HXKVMetaIcons = kvmeta_icons

        output = io.StringIO()

        with (
            mock.patch.dict( sys.modules, { 'hx.ui' : ui_stub } ),
            contextlib.redirect_stdout( output )
        ):

            result = HXHooks.DrawThumbnailKVMetaIcons( *hook_args )

        return ( result, output.getvalue() )


    def test_forwards_every_argument_and_adopts_the_new_y( self ):

        painter = object()
        media = object()
        recorded = {}

        def draw( p, m, width, thumbnail_border, current_y, icon_size, draw_background, background_colour ):

            recorded[ 'args' ] = ( p, m, width, thumbnail_border, current_y, icon_size, draw_background, background_colour )

            return current_y + 22

        result = self._RunWithIconStub( draw, painter, media, 300, 2, 40, 16, True, 'colour' )

        self.assertEqual( result, ( 62, '' ) )
        self.assertEqual( recorded[ 'args' ], ( painter, media, 300, 2, 40, 16, True, 'colour' ) )


    def test_error_inside_icons_is_swallowed( self ):

        def draw( *args ):

            raise RuntimeError( 'exploded' )

        result, output = self._RunWithIconStub( draw, object(), object(), 300, 2, 40, 16, True, None )

        self.assertEqual( result, 40 )

        self.assertIn( 'Hydrus Extended: error in thumbnail kvmeta icons', output )


    def test_non_int_or_backward_return_falls_back_to_current_y( self ):

        for bad_return in ( None, '20', 40 - 5 ):

            def draw( *args, _r = bad_return ):

                return _r

            result, output = self._RunWithIconStub( draw, object(), object(), 300, 2, 40, 16, True, None )

            self.assertEqual( result, 40, f'a {bad_return!r} return must never move the row back up' )

            # a bad return is a soft fallback, not an error

            self.assertEqual( output, '' )


class TestDrawTagsHoverBackgroundHook( unittest.TestCase ):
    """The media viewer background-tags hook (patch 0021): the canvas's
    flat pre-hover copy of the file's tags funnels through
    HXTagListTrees.DrawBackgroundTreeTags -- True means the tree was
    painted (the canvas skips its own drawing), False falls back to the
    vanilla flat painting, and a failure inside the extension must never
    break the canvas paint."""

    def _RunWithTreesStub( self, draw_func ):

        trees = types.ModuleType( 'HXTagListTrees' )
        trees.DrawBackgroundTreeTags = draw_func

        ui_stub = types.ModuleType( 'hx.ui' )
        ui_stub.HXTagListTrees = trees

        output = io.StringIO()

        with (
            mock.patch.dict( sys.modules, { 'hx.ui' : ui_stub } ),
            contextlib.redirect_stdout( output )
        ):

            result = HXHooks.DrawTagsHoverBackground( 'canvas', 'painter' )

        return ( result, output.getvalue() )


    def test_true_means_painted( self ):

        calls = []

        def draw( canvas, painter ):

            calls.append( ( canvas, painter ) )

            return True

        ( result, output ) = self._RunWithTreesStub( draw )

        self.assertTrue( result is True )
        self.assertEqual( calls, [ ( 'canvas', 'painter' ) ] )
        self.assertEqual( output, '' )


    def test_false_falls_back_to_the_native_drawing( self ):

        ( result, output ) = self._RunWithTreesStub( lambda canvas, painter: False )

        self.assertFalse( result )
        self.assertEqual( output, '' )


    def test_a_none_return_falls_back( self ):

        ( result, output ) = self._RunWithTreesStub( lambda canvas, painter: None )

        self.assertFalse( result )
        self.assertEqual( output, '' )


    def test_an_error_is_swallowed_and_falls_back( self ):

        def draw( canvas, painter ):

            raise RuntimeError( 'exploded' )

        ( result, output ) = self._RunWithTreesStub( draw )

        self.assertFalse( result )
        self.assertIn( 'error in background tag tree drawing', output )
