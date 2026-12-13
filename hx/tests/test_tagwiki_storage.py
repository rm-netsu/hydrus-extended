# Hydrus Extended — WTFPL

"""Unit tests for the TagWiki sqlite storage layer (in-memory db)."""

import sqlite3
import unittest

from hx.framework import HXVersions
from hx.services.tagwiki import TagWikiStorage
from hx.services.tagwiki import TagWikiTypes

KEY_A = b'local tags'       # 'my tags'
KEY_B = b'downloader tags'  # 'downloader tags'
KEY_C = bytes.fromhex( 'ab' * 16 )


class TestTagWikiStorage( unittest.TestCase ):

    def setUp( self ):

        self.connection = sqlite3.connect( ':memory:' )

        HXVersions.EnsureServiceInfoTable( self.connection )

        TagWikiStorage.InitAndMigrate( self.connection )

    def tearDown( self ):

        self.connection.close()


    def _Set( self, tag, key, title = '', body = '', other_names = None, now = None ):

        return TagWikiStorage.SetPage( self.connection, tag, key, title, body, other_names or [], now = now )


    def test_migrate_twice_is_stable( self ):

        info = TagWikiStorage.InitAndMigrate( self.connection )

        self.assertEqual( info[ 'service_name' ], 'tagwiki' )
        self.assertEqual( info[ 'schema_version' ], '1' )


    def test_set_get_and_update( self ):

        page = self._Set( 'species:dog', KEY_A, 'Dog', '# Dog', [ 'doggo' ], now = 1000 )

        self.assertEqual( page.tag, 'species:dog' )
        self.assertEqual( page.tag_service_key, KEY_A )
        self.assertEqual( page.title, 'Dog' )
        self.assertEqual( page.body, '# Dog' )
        self.assertEqual( page.GetOtherNames(), ( 'doggo', ) )
        self.assertEqual( page.created, 1000 )
        self.assertEqual( page.modified, 1000 )

        # update keeps created, bumps modified

        page2 = self._Set( 'species:dog', KEY_A, 'Doggo', '# Dog v2', [], now = 2000 )

        self.assertEqual( page2.created, 1000 )
        self.assertEqual( page2.modified, 2000 )
        self.assertEqual( page2.title, 'Doggo' )

        fetched = TagWikiStorage.GetPage( self.connection, 'species:dog', KEY_A )

        self.assertEqual( fetched.body, '# Dog v2' )

        self.assertIsNone( TagWikiStorage.GetPage( self.connection, 'species:dog', KEY_B ) )

    def test_tag_cleaning_in_storage( self ):

        # the storage layer re-validates everything it is handed

        page = self._Set( '  Species:Dog ', KEY_A )

        self.assertEqual( page.tag, 'species:dog' )

        with self.assertRaises( TagWikiTypes.TagWikiTagError ):

            self._Set( 'species:', KEY_A )


    def test_bindings_per_domain( self ):

        self._Set( 'species:dog', KEY_A, 'from my tags', now = 1 )
        self._Set( 'species:dog', KEY_B, 'from downloader tags', now = 2 )

        bindings = TagWikiStorage.GetBindingsForTag( self.connection, 'species:dog' )

        self.assertEqual( set( bindings.keys() ), { KEY_A, KEY_B } )
        self.assertEqual( bindings[ KEY_A ].title, 'from my tags' )
        self.assertEqual( bindings[ KEY_B ].title, 'from downloader tags' )

    def test_search_pages( self ):

        self._Set( 'species:dog', KEY_A, 'Dog', 'a good boy' )
        self._Set( 'character:jane', KEY_A, 'Jane', 'the protagonist' )
        self._Set( 'character:jane', KEY_B, 'Jane (dl)', 'the protagonist, again' )
        self._Set( 'meta:thing', KEY_C, '', 'an unnamespaced-ish page' )

        # per domain

        pages = TagWikiStorage.SearchPages( self.connection, KEY_A )

        self.assertEqual( [ page.tag for page in pages ], [ 'character:jane', 'species:dog' ] )

        # all domains

        pages = TagWikiStorage.SearchPages( self.connection, None )

        self.assertEqual( len( pages ), 4 )

        # substring over tag / title / other names / body

        self.assertEqual(
            [ page.tag for page in TagWikiStorage.SearchPages( self.connection, None, 'good boy' ) ],
            [ 'species:dog' ]
        )

        self.assertEqual(
            [ page.tag for page in TagWikiStorage.SearchPages( self.connection, KEY_B, 'protagonist' ) ],
            [ 'character:jane' ]
        )

        self.assertEqual(
            [ page.tag for page in TagWikiStorage.SearchPages( self.connection, None, 'jane' ) ],
            [ 'character:jane', 'character:jane' ]
        )

    def test_search_escapes_like_wildcards( self ):

        # '%' and '_' in the search text must be treated literally:
        # without escaping, '%weird_100%%' would also match 'weirdX100' etc.

        self._Set( 'weird_100%', KEY_A, '', 'body' )
        self._Set( 'weirdX100', KEY_A, '', 'other body' )

        self.assertEqual(
            [ page.tag for page in TagWikiStorage.SearchPages( self.connection, None, 'weird_100%' ) ],
            [ 'weird_100%' ]
        )

        self.assertEqual(
            [ page.tag for page in TagWikiStorage.SearchPages( self.connection, None, 'weird_' ) ],
            [ 'weird_100%' ]
        )

        self.assertEqual( len( TagWikiStorage.SearchPages( self.connection, None, 'weird' ) ), 2 )

    def test_search_limit( self ):

        for i in range( 20 ):

            self._Set( f'bulk:tag{i:02d}', KEY_A )

        self.assertEqual( len( TagWikiStorage.SearchPages( self.connection, KEY_A, '', limit = 5 ) ), 5 )
        self.assertEqual( len( TagWikiStorage.SearchPages( self.connection, KEY_A, '', limit = 0 ) ), 20 )

    def test_stats( self ):

        self._Set( 'species:dog', KEY_A )
        self._Set( 'character:jane', KEY_A )
        self._Set( 'character:jane', KEY_B )

        self.assertEqual( TagWikiStorage.GetDomainStats( self.connection ), { KEY_A : 2, KEY_B : 1 } )

        self.assertEqual(
            TagWikiStorage.GetStats( self.connection ),
            { 'num_pages' : 3, 'num_domains' : 2, 'num_tags' : 2 }
        )

        self.assertEqual( TagWikiStorage.GetServiceKeysWithPages( self.connection ), { KEY_A, KEY_B } )


    def test_delete_pages( self ):

        self._Set( 'species:dog', KEY_A )
        self._Set( 'species:dog', KEY_B )
        self._Set( 'character:jane', KEY_A )

        deleted = TagWikiStorage.DeletePages( self.connection, [ ( 'species:dog', KEY_A ), ( 'character:jane', KEY_A ) ] )

        self.assertEqual( deleted, 2 )

        self.assertIsNone( TagWikiStorage.GetPage( self.connection, 'species:dog', KEY_A ) )

        # other binding untouched

        self.assertIsNotNone( TagWikiStorage.GetPage( self.connection, 'species:dog', KEY_B ) )


    def test_purge_orphan_service_keys( self ):

        self._Set( 'species:dog', KEY_A )
        self._Set( 'species:dog', KEY_B )
        self._Set( 'meta:thing', KEY_C )

        deleted = TagWikiStorage.PurgeOrphanServiceKeys( self.connection, { KEY_A } )

        self.assertEqual( deleted, 2 )

        remaining = TagWikiStorage.SearchPages( self.connection, None )

        self.assertEqual( [ page.tag for page in remaining ], [ 'species:dog' ] )
        self.assertEqual( remaining[ 0 ].tag_service_key, KEY_A )

        # an empty 'existing' set wipes everything (every domain vanished)

        self.assertEqual( TagWikiStorage.PurgeOrphanServiceKeys( self.connection, set() ), 1 )


    def test_export_import_round_trip( self ):

        self._Set( 'species:dog', KEY_A, 'Dog', '# Dog', [ 'doggo' ], now = 1000 )
        self._Set( 'character:jane', KEY_B, 'Jane', '# Jane', [], now = 2000 )

        export_data = TagWikiStorage.ExportAll( self.connection )

        self.assertEqual( export_data[ 'tagwiki' ], 1 )
        self.assertEqual( len( export_data[ 'pages' ] ), 2 )

        # import into a fresh db

        other = sqlite3.connect( ':memory:' )

        HXVersions.EnsureServiceInfoTable( other )

        TagWikiStorage.InitAndMigrate( other )

        counters = TagWikiStorage.ImportData( other, export_data )

        self.assertEqual( counters, { 'imported_pages' : 2, 'skipped_rows' : 0 } )

        page = TagWikiStorage.GetPage( other, 'species:dog', KEY_A )

        self.assertEqual( page.title, 'Dog' )
        self.assertEqual( page.GetOtherNames(), ( 'doggo', ) )

        # import overwrites the same ( tag, domain ) pair

        dog_row = next( row for row in export_data[ 'pages' ] if row[ 'tag' ] == 'species:dog' )

        dog_row[ 'title' ] = 'Dog v2'

        TagWikiStorage.ImportData( other, export_data )

        self.assertEqual( TagWikiStorage.GetPage( other, 'species:dog', KEY_A ).title, 'Dog v2' )

        other.close()


    def test_import_skips_bad_rows( self ):

        data = {
            'tagwiki' : 1,
            'pages' : [
                { 'tag' : 'ok:tag', 'service_key' : KEY_A.hex(), 'body' : 'fine' },
                { 'tag' : 'bad:', 'service_key' : KEY_A.hex() },
                'not even a dict',
            ]
        }

        counters = TagWikiStorage.ImportData( self.connection, data )

        self.assertEqual( counters, { 'imported_pages' : 1, 'skipped_rows' : 2 } )

    def test_import_rejects_wrong_shape( self ):

        for bad in ( [], {}, { 'pages' : 'nope' }, 'json?' ):

            with self.assertRaises( TagWikiTypes.TagWikiError ):

                TagWikiStorage.ImportData( self.connection, bad )


if __name__ == '__main__':

    unittest.main()
