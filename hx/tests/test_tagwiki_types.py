# Hydrus Extended — WTFPL

"""Unit tests for the TagWiki types and validation."""

import unittest

from hx import HXConstants as HXC
from hx.services.tagwiki import TagWikiTypes


class TestCleanAndValidateTag( unittest.TestCase ):

    def test_basic( self ):

        self.assertEqual( TagWikiTypes.CleanAndValidateTag( 'dog' ), 'dog' )
        self.assertEqual( TagWikiTypes.CleanAndValidateTag( '  Dog  ' ), 'dog' )
        self.assertEqual( TagWikiTypes.CleanAndValidateTag( 'Species:Dog' ), 'species:dog' )
        self.assertEqual( TagWikiTypes.CleanAndValidateTag( 'a  b\tc' ), 'a b c' )

    def test_namespace_rules( self ):

        # empty namespace drops the colon (hydrus CombineTag behaviour)
        self.assertEqual( TagWikiTypes.CleanAndValidateTag( ':dog' ), 'dog' )

        # namespace without subtag is invalid
        with self.assertRaises( TagWikiTypes.TagWikiTagError ):
            TagWikiTypes.CleanAndValidateTag( 'species:' )

    def test_invalid( self ):

        for bad in ( '', '   ', None, 5, 'a\x00b' ):

            with self.assertRaises( TagWikiTypes.TagWikiTagError ):

                TagWikiTypes.CleanAndValidateTag( bad )

        with self.assertRaises( TagWikiTypes.TagWikiTagError ):

            TagWikiTypes.CleanAndValidateTag( 'x' * ( HXC.TAGWIKI_MAX_TAG_LENGTH + 1 ) )

        # newlines are whitespace runs -- collapsed like hydrus does, not rejected

        self.assertEqual( TagWikiTypes.CleanAndValidateTag( 'a\nb' ), 'a b' )


class TestValidateServiceKey( unittest.TestCase ):

    def test_bytes_passthrough( self ):

        self.assertEqual( TagWikiTypes.ValidateServiceKey( b'local tags' ), b'local tags' )

        self.assertEqual( TagWikiTypes.ValidateServiceKey( bytearray( b'xy' ) ), b'xy' )

    def test_hex_string( self ):

        self.assertEqual( TagWikiTypes.ValidateServiceKey( '616263' ), b'abc' )

    def test_plain_string_is_encoded( self ):

        # hydrus built-in service keys are readable strings like b'local tags'

        self.assertEqual( TagWikiTypes.ValidateServiceKey( 'local tags' ), b'local tags' )

    def test_invalid( self ):

        for bad in ( None, 5, b'', object() ):

            with self.assertRaises( TagWikiTypes.TagWikiError ):

                TagWikiTypes.ValidateServiceKey( bad )


class TestFields( unittest.TestCase ):

    def test_title( self ):

        self.assertEqual( TagWikiTypes.ValidateTitle( None ), '' )
        self.assertEqual( TagWikiTypes.ValidateTitle( '  Jane  ' ), 'Jane' )

        with self.assertRaises( TagWikiTypes.TagWikiFieldError ):
            TagWikiTypes.ValidateTitle( 'x' * ( HXC.TAGWIKI_MAX_TITLE_LENGTH + 1 ) )

        with self.assertRaises( TagWikiTypes.TagWikiFieldError ):
            TagWikiTypes.ValidateTitle( 'a\nb' )

    def test_other_names_text( self ):

        self.assertEqual( TagWikiTypes.ParseOtherNamesText( 'jane, harker ,, ' ), [ 'jane', 'harker', '', '' ] )

        names = TagWikiTypes.ValidateOtherNames( 'jane, harker ,, ' )

        self.assertEqual( names, [ 'jane', 'harker' ] )

    def test_other_names_dedupe_and_caps( self ):

        names = TagWikiTypes.ValidateOtherNames( [ 'Jane', 'jane ', 'Harker', 'harker' ] )

        self.assertEqual( names, [ 'Jane', 'Harker' ] )

    def test_other_names_limits( self ):

        with self.assertRaises( TagWikiTypes.TagWikiFieldError ):
            TagWikiTypes.ValidateOtherNames( [ 'x' * ( HXC.TAGWIKI_MAX_OTHER_NAME_LENGTH + 1 ) ] )

        with self.assertRaises( TagWikiTypes.TagWikiFieldError ):
            TagWikiTypes.ValidateOtherNames( [ f'name{i}' for i in range( HXC.TAGWIKI_MAX_OTHER_NAMES + 1 ) ] )

    def test_body( self ):

        self.assertEqual( TagWikiTypes.ValidateBody( None ), '' )
        self.assertEqual( TagWikiTypes.ValidateBody( '# hi' ), '# hi' )

        with self.assertRaises( TagWikiTypes.TagWikiFieldError ):
            TagWikiTypes.ValidateBody( 'x' * ( HXC.TAGWIKI_MAX_BODY_BYTES + 1 ) )


class TestTagWikiPage( unittest.TestCase ):

    def _Page( self, **kwargs ):

        fields = dict(
            tag = 'species:dog',
            tag_service_key = b'local tags',
            title = 'Dog',
            body = '# Dog\n\nA good boy.',
            other_names = [ 'doggo', 'pupper' ],
            created = 100,
            modified = 200
        )

        fields.update( kwargs )

        return TagWikiTypes.TagWikiPage(
            fields[ 'tag' ], fields[ 'tag_service_key' ], fields[ 'title' ],
            fields[ 'body' ], fields[ 'other_names' ], fields[ 'created' ], fields[ 'modified' ]
        )

    def test_export_round_trip( self ):

        page = self._Page()

        data = page.ToExportDict()

        self.assertEqual( data[ 'service_key' ], b'local tags'.hex() )
        self.assertEqual( data[ 'other_names' ], [ 'doggo', 'pupper' ] )

        round_trip = TagWikiTypes.TagWikiPage.FromExportDict( data )

        self.assertEqual( round_trip.tag, page.tag )
        self.assertEqual( round_trip.tag_service_key, page.tag_service_key )
        self.assertEqual( round_trip.title, page.title )
        self.assertEqual( round_trip.body, page.body )
        self.assertEqual( round_trip.GetOtherNames(), ( 'doggo', 'pupper' ) )
        self.assertEqual( round_trip.created, 100 )
        self.assertEqual( round_trip.modified, 200 )

    def test_from_export_dict_rejects_bad_rows( self ):

        for bad in (
            None,
            'nope',
            {},
            { 'tag' : '', 'service_key' : '6162' },
            { 'tag' : 'ok', 'service_key' : '' },
            { 'tag' : 'ok', 'service_key' : '6162', 'other_names' : 5 },
            { 'tag' : 'ok', 'service_key' : '6162', 'created' : 'not-a-number' },
        ):

            with self.assertRaises( TagWikiTypes.TagWikiError ):

                TagWikiTypes.TagWikiPage.FromExportDict( bad )


if __name__ == '__main__':

    unittest.main()
