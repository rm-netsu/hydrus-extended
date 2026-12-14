# Hydrus Extended — WTFPL

"""Tests for hx.ui.HXKVMetaIcons (no Qt needed).

The paint entry point is exercised with fake painter / media / pixmap
objects: the geometry of the icon row (x/y stepping, row height) is
pure arithmetic and must stay in lockstep with the hydrus thumbnail
rating-row constants the module copies.
"""

import json
import unittest
from unittest import mock

from hx import HXBootstrap
from hx.services.kvmeta import KVSearch
from hx.services.kvmeta import KVTypes
from hx.ui import HXKVMetaIcons


H1 = bytes.fromhex( 'aa' * 32 )

VALID_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="#e6a817" d="M12 2l2.9 6.3 6.9.8-5.1 4.7 1.4 6.8L12 17.2 5.9 20.6l1.4-6.8L2.2 9.1l6.9-.8z"/></svg>'


class FakeManager:
    """The framework-db surface the module reads rules through."""

    def __init__( self ):

        self.flags = {}
        self.listeners = []


    def ReadGlobalFlag( self, key ):

        return self.flags.get( key )


    def WriteGlobalFlag( self, key, value ):

        self.flags[ key ] = value


    def AddKVMetaListener( self, listener ):

        self.listeners.append( listener )


class FakeKVMeta:

    def __init__( self, values_by_hash ):

        self._values_by_hash = values_by_hash


    def IsInitialised( self ):

        return True


    def GetAllForHash( self, hash_bytes ):

        return self._values_by_hash.get( hash_bytes, {} )


class FakeMedia:

    def __init__( self, hash_bytes ):

        self._hash = hash_bytes


    def GetHash( self ):

        return self._hash


class FakePainter:
    """Records every draw call as (kind, x, y, payload)."""

    def __init__( self ):

        self.calls = []


    def fillRect( self, x, y, w, h, colour ):

        self.calls.append( ( 'rect', x, y, ( w, h ), colour ) )


    def drawPixmap( self, x, y, pixmap ):

        self.calls.append( ( 'pixmap', x, y, pixmap, None ) )


class FakePixmap:

    def __init__( self, name ):

        self.name = name


class TestNormaliseAndParse( unittest.TestCase ):

    def test_parse_match_text( self ):

        spec = HXKVMetaIcons.ParseMatchText( 'meta.flag' )

        self.assertIsNotNone( spec )
        self.assertEqual( spec.key, 'meta.flag' )
        self.assertEqual( spec.ToCanonicalText(), 'hx.kvmeta:meta.flag' )

        # the 'hx.kvmeta:' prefix is optional and case-insensitive

        self.assertEqual(
            HXKVMetaIcons.ParseMatchText( 'hx.kvmeta:meta.flag' ),
            HXKVMetaIcons.ParseMatchText( 'HX.KVMETA:meta.flag' )
        )

        self.assertEqual(
            HXKVMetaIcons.ParseMatchText( '  source.quality>=8  ' ),
            HXKVMetaIcons.ParseMatchText( 'source.quality>=8' )
        )


    def test_parse_match_text_invalid( self ):

        for bad in ( '', '   ', '!!!', 'key with spaces', 'a<b<c', 5, None ):

            self.assertIsNone( HXKVMetaIcons.ParseMatchText( bad ), f'{bad!r} should not parse' )


    def test_normalise_rule_canonicalises_the_match( self ):

        rule = HXKVMetaIcons.NormaliseRule( { 'match': 'hx.kvmeta:meta.flag', 'name': 'flagged', 'svg': VALID_SVG } )

        self.assertEqual( rule, { 'match': 'meta.flag', 'name': 'flagged', 'svg': VALID_SVG } )


    def test_normalise_rule_falls_back_to_match_for_name( self ):

        rule = HXKVMetaIcons.NormaliseRule( { 'match': 'meta.flag', 'svg': VALID_SVG } )

        self.assertEqual( rule[ 'name' ], 'meta.flag' )

        rule = HXKVMetaIcons.NormaliseRule( { 'match': 'meta.flag', 'name': '   ', 'svg': VALID_SVG } )

        self.assertEqual( rule[ 'name' ], 'meta.flag' )


    def test_normalise_rule_rejects_junk( self ):

        valid = { 'match': 'meta.flag', 'svg': VALID_SVG }

        bad_rules = [
            'not a dict',
            None,
            {},
            { 'match': 'meta.flag' }, # no svg
            { 'svg': VALID_SVG }, # no match
            { 'match': 'meta.flag', 'svg': '<img>' }, # not an svg
            dict( valid, match = 'not a predicate !!!' ),
        ]

        for bad_rule in bad_rules:

            self.assertIsNone( HXKVMetaIcons.NormaliseRule( bad_rule ), f'{bad_rule!r} should be rejected' )

        # a non-string name is cosmetic junk: it falls back to the match
        # text instead of killing an otherwise working rule

        coerced = HXKVMetaIcons.NormaliseRule( { 'match': 'meta.flag', 'svg': VALID_SVG, 'name': 123 } )

        self.assertEqual( coerced[ 'name' ], 'meta.flag' )


class TestStorage( unittest.TestCase ):

    def setUp( self ):

        HXKVMetaIcons.TestClearCaches()

        self.manager = FakeManager()

        self._patcher = mock.patch.object( HXBootstrap, 'GetManager', return_value = self.manager )

        self._patcher.start()

        self.addCleanup( self._patcher.stop )

        self.addCleanup( HXKVMetaIcons.TestClearCaches )


    def test_no_manager_means_no_rules( self ):

        with mock.patch.object( HXBootstrap, 'GetManager', return_value = None ):

            self.assertEqual( HXKVMetaIcons.GetRules(), [] )


    def test_rules_roundtrip_and_drop_junk( self ):

        rules = [
            { 'match': 'meta.flag', 'name': 'flagged', 'svg': VALID_SVG },
            { 'match': '!!!' }, # junk, dropped
            { 'match': 'source.quality>=8', 'svg': VALID_SVG }, # name falls back
        ]

        HXKVMetaIcons.SetRules( rules )

        stored = HXKVMetaIcons.GetRules()

        self.assertEqual( len( stored ), 2 )
        self.assertEqual( stored[ 0 ], { 'match': 'meta.flag', 'name': 'flagged', 'svg': VALID_SVG } )
        self.assertEqual( stored[ 1 ][ 'name' ], 'source.quality>=8' )

        # the stored blob is valid json

        json.loads( self.manager.flags[ HXKVMetaIcons.ICON_RULES_FLAG ] )


    def test_corrupt_blob_means_no_rules( self ):

        self.manager.flags[ HXKVMetaIcons.ICON_RULES_FLAG ] = '{not json'

        self.assertEqual( HXKVMetaIcons.GetRules(), [] )

        self.manager.flags[ HXKVMetaIcons.ICON_RULES_FLAG ] = json.dumps( 'not a list' )

        self.assertEqual( HXKVMetaIcons.GetRules(), [] )


    def test_builtin_shape_helpers( self ):

        names = HXKVMetaIcons.GetBuiltInShapeNames()

        self.assertIn( 'star', names )
        self.assertIn( 'flag', names )

        self.assertIn( '<svg', HXKVMetaIcons.GetBuiltInShapeSVG( 'star' ) )
        self.assertIsNone( HXKVMetaIcons.GetBuiltInShapeSVG( 'nope' ) )


class TestPaint( unittest.TestCase ):

    def setUp( self ):

        HXKVMetaIcons.TestClearCaches()

        self.manager = FakeManager()

        self.kvmeta = FakeKVMeta( {
            H1 : {
                'meta.flag' : KVTypes.KVValue( KVTypes.KVValueType.STRING, 'yes' ),
                'source.quality' : KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 9 ),
            }
        } )

        patcher_manager = mock.patch.object( HXBootstrap, 'GetManager', return_value = self.manager )
        patcher_kvmeta = mock.patch.object( HXBootstrap, 'GetKVMeta', return_value = self.kvmeta )
        patcher_pixmap = mock.patch.object( HXKVMetaIcons, '_GetPixmap', side_effect = lambda svg, size: FakePixmap( svg[ 10 : 20 ] ) )

        patcher_manager.start()
        patcher_kvmeta.start()
        patcher_pixmap.start()

        self.addCleanup( patcher_manager.stop )
        self.addCleanup( patcher_kvmeta.stop )
        self.addCleanup( patcher_pixmap.stop )
        self.addCleanup( HXKVMetaIcons.TestClearCaches )


    def _Draw( self, rules, current_y = 40, icon_size = 16, draw_background = True ):

        HXKVMetaIcons.SetRules( rules )

        HXKVMetaIcons.TestClearCaches()

        painter = FakePainter()

        media = FakeMedia( H1 )

        new_y = HXKVMetaIcons.DrawThumbnailIcons( painter, media, 300, 2, current_y, icon_size, draw_background, 'bg' )

        return ( painter, new_y )


    def test_no_rules_draw_nothing( self ):

        painter, new_y = self._Draw( [] )

        self.assertEqual( painter.calls, [] )
        self.assertEqual( new_y, 40 )


    def test_matching_rule_draws_one_row( self ):

        ( painter, new_y ) = self._Draw( [ { 'match': 'meta.flag', 'name': 'flagged', 'svg': VALID_SVG } ] )

        # rect_height = icon_size + ICON_PAD + ICON_MARGIN * 2 = 16 + 4 + 2

        self.assertEqual( new_y, 40 + 16 + HXKVMetaIcons.ICON_PAD + HXKVMetaIcons.ICON_MARGIN * 2 )

        # one background rect + one pixmap

        self.assertEqual( [ call[ 0 ] for call in painter.calls ], [ 'rect', 'pixmap' ] )

        rect = painter.calls[ 0 ]

        self.assertEqual( rect[ 2 ], 40 ) # rect_y == current_y

        # the row hugs the right border: width - thumbnail_border - rect_width

        rect_width = 16 + ( HXKVMetaIcons.ICON_MARGIN * 2 )

        self.assertEqual( rect[ 1 ], 300 - 2 - rect_width )


    def test_two_matching_rules_share_one_row( self ):

        rules = [
            { 'match': 'meta.flag', 'name': 'a', 'svg': VALID_SVG },
            { 'match': 'source.quality>=8', 'name': 'b', 'svg': VALID_SVG },
        ]

        ( painter, new_y ) = self._Draw( rules )

        # one rect, two pixmaps, one row tall

        self.assertEqual( [ call[ 0 ] for call in painter.calls ], [ 'rect', 'pixmap', 'pixmap' ] )

        self.assertEqual( new_y, 40 + 16 + HXKVMetaIcons.ICON_PAD + HXKVMetaIcons.ICON_MARGIN * 2 )

        # the second icon sits ICON_PAD + icon_size to the right of the first

        first_x = painter.calls[ 1 ][ 1 ]
        second_x = painter.calls[ 2 ][ 1 ]

        self.assertEqual( second_x - first_x, 16 + HXKVMetaIcons.ICON_PAD )


    def test_non_matching_rule_draws_nothing( self ):

        rules = [
            { 'match': 'meta.other', 'name': 'absent key', 'svg': VALID_SVG },
            { 'match': 'source.quality<3', 'name': 'value mismatch', 'svg': VALID_SVG },
        ]

        ( painter, new_y ) = self._Draw( rules )

        self.assertEqual( painter.calls, [] )
        self.assertEqual( new_y, 40 )


    def test_no_background_when_disabled( self ):

        ( painter, new_y ) = self._Draw( [ { 'match': 'meta.flag', 'name': 'a', 'svg': VALID_SVG } ], draw_background = False )

        self.assertEqual( [ call[ 0 ] for call in painter.calls ], [ 'pixmap' ] )


    def test_service_down_draws_nothing( self ):

        with mock.patch.object( HXBootstrap, 'GetKVMeta', return_value = None ):

            HXKVMetaIcons.TestClearCaches()

            painter = FakePainter()

            new_y = HXKVMetaIcons.DrawThumbnailIcons( painter, FakeMedia( H1 ), 300, 2, 40, 16, True, 'bg' )

            self.assertEqual( painter.calls, [] )
            self.assertEqual( new_y, 40 )


    def test_unrenderable_svg_is_skipped( self ):

        # the svg parses as a rule but rendering fails (None pixmap)

        with mock.patch.object( HXKVMetaIcons, '_GetPixmap', return_value = None ):

            HXKVMetaIcons.TestClearCaches()

            HXKVMetaIcons.SetRules( [ { 'match': 'meta.flag', 'name': 'a', 'svg': VALID_SVG } ] )

            HXKVMetaIcons.TestClearCaches()

            painter = FakePainter()

            new_y = HXKVMetaIcons.DrawThumbnailIcons( painter, FakeMedia( H1 ), 300, 2, 40, 16, True, 'bg' )

            self.assertEqual( painter.calls, [] )
            self.assertEqual( new_y, 40 )


if __name__ == '__main__':

    unittest.main()
