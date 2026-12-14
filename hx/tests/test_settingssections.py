# Hydrus Extended — WTFPL

"""Tests for the options-dialog ground work (0.7.0), no Qt needed.

* ``HXSettingsSections`` is the pure ext-service settings-section
  registry: defaults, dedupe, validation, lazy factory resolution. It
  feeds the standalone extended options dialog
  (``HXDialogOptions``, opened through ``extended > options``).
* The remaining ``HXHooks`` funnels must forward to the right modules
  and swallow failures (same discipline as every other hook), so they
  are exercised with stub modules swapped in through the ``hx.ui``
  package attributes.
"""

import contextlib
import io
import unittest

import hx.ui

from hx import HXHooks
from hx.ui import HXSettingsSections


class TestServiceSettingsSections( unittest.TestCase ):

    def setUp( self ):

        HXSettingsSections.ClearServiceSettingsPages()

    def tearDown( self ):

        HXSettingsSections.ClearServiceSettingsPages()

    def test_default_sections_are_kvmeta_and_tagwiki( self ):

        registrations = HXSettingsSections.GetServiceSettingsPageRegistrations()

        self.assertEqual(
            [ ( name, title ) for ( name, title, _factory ) in registrations ],
            [ ( 'kvmeta', 'kvmeta' ), ( 'tagwiki', 'tagwiki' ) ]
        )

        # the factories are HXOptionsPages attribute names, resolvable
        # lazily (not imported here -- that needs Qt)

        self.assertEqual( registrations[ 0 ][ 2 ], 'KVMetaOptionsPanel' )
        self.assertEqual( registrations[ 1 ][ 2 ], 'TagWikiOptionsPanel' )

    def test_registration_order_is_kept_and_duplicates_ignored( self ):

        # force the defaults in first (they register lazily)

        HXSettingsSections.GetServiceSettingsPageRegistrations()

        HXSettingsSections.RegisterServiceSettingsPage( 'future_service', 'future service', 'FuturePanel' )

        registrations = HXSettingsSections.GetServiceSettingsPageRegistrations()

        self.assertEqual( [ name for ( name, _t, _f ) in registrations ], [ 'kvmeta', 'tagwiki', 'future_service' ] )

        # a second registration of the same service never shadows

        HXSettingsSections.RegisterServiceSettingsPage( 'future_service', 'other title', 'OtherPanel' )

        registrations = HXSettingsSections.GetServiceSettingsPageRegistrations()

        self.assertEqual( registrations[ 2 ], ( 'future_service', 'future service', 'FuturePanel' ) )

    def test_registration_validates_its_arguments( self ):

        with self.assertRaises( ValueError ):

            HXSettingsSections.RegisterServiceSettingsPage( '', 'title', 'Factory' )

        with self.assertRaises( ValueError ):

            HXSettingsSections.RegisterServiceSettingsPage( 'svc', '', 'Factory' )

        with self.assertRaises( ValueError ):

            HXSettingsSections.RegisterServiceSettingsPage( 'svc', 'title', '' )

        # nothing broken was registered

        self.assertEqual(
            [ name for ( name, _t, _f ) in HXSettingsSections.GetServiceSettingsPageRegistrations() ],
            [ 'kvmeta', 'tagwiki' ]
        )

    def test_clear_resets_to_factory_state( self ):

        HXSettingsSections.RegisterServiceSettingsPage( 'svc', 'svc', 'Panel' )

        HXSettingsSections.ClearServiceSettingsPages()

        self.assertEqual(
            [ name for ( name, _t, _f ) in HXSettingsSections.GetServiceSettingsPageRegistrations() ],
            [ 'kvmeta', 'tagwiki' ]
        )

    def test_factory_resolution_through_a_module_path( self ):

        # 'module:Attribute' dotted paths resolve lazily -- prove it with
        # this very module

        factory = HXSettingsSections.ResolveSettingsPageFactory( 'hx.ui.HXSettingsSections:ClearServiceSettingsPages' )

        self.assertIs( factory, HXSettingsSections.ClearServiceSettingsPages )


class TestTagListTreeHookFunnels( unittest.TestCase ):
    """The remaining HXHooks funnels, with stub modules in the hx.ui package."""

    def setUp( self ):

        self._taglisttrees_calls = []

        class FakeTagListTrees:

            @staticmethod
            def AttachToListBox( listbox, location_key ):

                self._taglisttrees_calls.append( ( listbox, location_key ) )

        self._fake_taglisttrees = FakeTagListTrees

        self._saved_taglisttrees = getattr( hx.ui, 'HXTagListTrees', None )

        hx.ui.HXTagListTrees = FakeTagListTrees

    def tearDown( self ):

        if self._saved_taglisttrees is not None:

            setattr( hx.ui, 'HXTagListTrees', self._saved_taglisttrees )

        elif hasattr( hx.ui, 'HXTagListTrees' ):

            delattr( hx.ui, 'HXTagListTrees' )

    def test_set_tags_list_box_tree_location_forwards( self ):

        listbox = object()

        with contextlib.redirect_stdout( io.StringIO() ) as captured:

            HXHooks.SetTagsListBoxTreeLocation( listbox, 'search_page' )

        self.assertEqual( captured.getvalue(), '' )

        self.assertEqual( self._taglisttrees_calls, [ ( listbox, 'search_page' ) ] )

    def test_raising_module_is_swallowed( self ):

        class Exploder:

            @staticmethod
            def AttachToListBox( listbox, location_key ):

                raise RuntimeError( 'attach exploded' )

        hx.ui.HXTagListTrees = Exploder

        with contextlib.redirect_stdout( io.StringIO() ) as captured, contextlib.redirect_stderr( io.StringIO() ) as captured_err:

            HXHooks.SetTagsListBoxTreeLocation( object(), 'search_page' )

        # _SafeCall printed the banner (stdout) + traceback (stderr) and
        # the error never escaped

        self.assertIn( 'tag list tree attach', captured.getvalue() )

        self.assertIn( 'attach exploded', captured_err.getvalue() )


class TestTreeHotPathHooks( unittest.TestCase ):
    """The per-paint / per-data-change hooks: no-ops without a
    controller, forwarded with one, failures never escape."""

    def test_hooks_without_controller_are_silent_noops( self ):

        stranger = object()

        with contextlib.redirect_stdout( io.StringIO() ) as captured:

            HXHooks.ListBoxDataChanging( stranger )

            HXHooks.ListBoxTagsSorted( stranger )

            self.assertEqual( HXHooks.GetListBoxRowIndentPixels( stranger, 'some term' ), 0 )

            self.assertFalse( HXHooks.HandleListBoxClick( stranger, object() ) )

        self.assertEqual( captured.getvalue(), '' )

    def test_hooks_forward_to_the_controller( self ):

        class FakeController:

            def __init__( self ):

                self.rebuilds = 0
                self.indents = []
                self.clicks = []

            def Rebuild( self ):

                self.rebuilds += 1

            def GetIndentPixels( self, term ):

                self.indents.append( term )

                return 17

            def HandleClick( self, event ):

                self.clicks.append( event )

                return True

        controller = FakeController()

        listbox = SimpleNamespaceWithController( controller )

        HXHooks.ListBoxDataChanging( listbox )

        HXHooks.ListBoxTagsSorted( listbox )

        self.assertEqual( controller.rebuilds, 2 )

        self.assertEqual( HXHooks.GetListBoxRowIndentPixels( listbox, 'term' ), 17 )

        self.assertEqual( controller.indents, [ 'term' ] )

        self.assertTrue( HXHooks.HandleListBoxClick( listbox, 'event' ) )

        self.assertEqual( controller.clicks, [ 'event' ] )

    def test_raising_controller_never_escapes( self ):

        class ExplodingController:

            def Rebuild( self ):

                raise RuntimeError( 'rebuild exploded' )

            def GetIndentPixels( self, term ):

                raise RuntimeError( 'indent exploded' )

            def HandleClick( self, event ):

                raise RuntimeError( 'click exploded' )

        listbox = SimpleNamespaceWithController( ExplodingController() )

        with contextlib.redirect_stderr( io.StringIO() ) as captured_stderr, contextlib.redirect_stdout( io.StringIO() ) as captured_stdout:

            HXHooks.ListBoxDataChanging( listbox )
            HXHooks.ListBoxTagsSorted( listbox )

            # the indent hook is the per-painted-row hot path: it stays
            # SILENT on failure (a raising controller would print one
            # traceback per row per paint) and answers 0

            self.assertEqual( HXHooks.GetListBoxRowIndentPixels( listbox, 'term' ), 0 )

            self.assertFalse( HXHooks.HandleListBoxClick( listbox, 'event' ) )

        # the rebuild / click tracebacks went to stderr, the indent
        # failure printed nothing at all, and nothing was raised

        self.assertIn( 'rebuild exploded', captured_stderr.getvalue() )

        self.assertIn( 'click exploded', captured_stderr.getvalue() )

        self.assertNotIn( 'indent exploded', captured_stderr.getvalue() )
        self.assertNotIn( 'indent exploded', captured_stdout.getvalue() )

        self.assertEqual( captured_stdout.getvalue(), '' )


class SimpleNamespaceWithController:

    def __init__( self, controller ):

        self._hx_tree_controller = controller


if __name__ == '__main__':

    unittest.main()
