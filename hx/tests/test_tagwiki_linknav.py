# Hydrus Extended — WTFPL

"""Tests for the tagwiki link-navigation setting (0.7.0), no Qt needed.

The storage layer (HXUISettings) is stubbed out; the module under test
is pure data + validation on top of it.
"""

import unittest

from hx.ui import HXTagWikiLinkNav
from hx.ui import HXUISettings


class TestLinkNavigationSetting( unittest.TestCase ):

    def setUp( self ):

        self._stored = {}

        self._saved_get = HXUISettings.GetUISetting
        self._saved_set = HXUISettings.SetUISetting

        HXUISettings.GetUISetting = lambda key, default = None: self._stored.get( key, default )

        HXUISettings.SetUISetting = lambda key, value: self._stored.__setitem__( key, value )


    def tearDown( self ):

        HXUISettings.GetUISetting = self._saved_get
        HXUISettings.SetUISetting = self._saved_set


    def test_same_window_is_the_default( self ):

        self.assertEqual( HXTagWikiLinkNav.GetLinkNavigation(), HXTagWikiLinkNav.NAV_SAME_WINDOW )


    def test_round_trip( self ):

        HXTagWikiLinkNav.SetLinkNavigation( HXTagWikiLinkNav.NAV_NEW_WINDOW )

        self.assertEqual( HXTagWikiLinkNav.GetLinkNavigation(), HXTagWikiLinkNav.NAV_NEW_WINDOW )

        HXTagWikiLinkNav.SetLinkNavigation( HXTagWikiLinkNav.NAV_SAME_WINDOW )

        self.assertEqual( HXTagWikiLinkNav.GetLinkNavigation(), HXTagWikiLinkNav.NAV_SAME_WINDOW )


    def test_garbage_stored_falls_back_to_same_window( self ):

        self._stored[ HXTagWikiLinkNav.SETTING_KEY ] = 'wibble'

        self.assertEqual( HXTagWikiLinkNav.GetLinkNavigation(), HXTagWikiLinkNav.NAV_SAME_WINDOW )


    def test_a_raising_storage_falls_back_to_same_window( self ):

        def boom( key, default = None ):

            raise RuntimeError( 'storage exploded' )

        HXUISettings.GetUISetting = boom

        self.assertEqual( HXTagWikiLinkNav.GetLinkNavigation(), HXTagWikiLinkNav.NAV_SAME_WINDOW )


    def test_set_validates_the_mode( self ):

        with self.assertRaises( ValueError ):

            HXTagWikiLinkNav.SetLinkNavigation( 'sometimes' )

        # nothing broken was stored

        self.assertNotIn( HXTagWikiLinkNav.SETTING_KEY, self._stored )


if __name__ == '__main__':

    unittest.main()
