# Hydrus Extended — WTFPL

"""Integration test: the full tagwiki service stack (worker thread +
service api) against a mock manager/controller, no gui."""

import os
import tempfile
import threading

import unittest

from hx.framework.HXDBController import HXDBController
from hx.services.tagwiki import TagWikiService
from hx.services.tagwiki import TagWikiTypes

KEY_A = b'local tags'
KEY_B = b'downloader tags'


class MockManager:

    """Just enough of HXManager for ServiceTagWiki."""

    def __init__( self, db_dir ):

        self.db = HXDBController()

        self.db.RegisterDatabase( 'tagwiki', os.path.join( db_dir, 'tagwiki.ext-service.db' ) )
        self.db.Start()

        self.notifications = []
        self.notifications_lock = threading.Lock()

    def NotifyServiceChanged( self, service_name, argument = None ):

        with self.notifications_lock:

            self.notifications.append( ( service_name, argument ) )

    def Shutdown( self ):

        self.db.Shutdown()


class TestServiceTagWiki( unittest.TestCase ):

    def setUp( self ):

        self._temp_dir = tempfile.TemporaryDirectory()

        self.manager = MockManager( self._temp_dir.name )

        self.service = TagWikiService.ServiceTagWiki( self.manager )
        self.service.Start()

    def tearDown( self ):

        self.service.Shutdown()
        self.manager.Shutdown()
        self._temp_dir.cleanup()

    def test_start_migrates_db( self ):

        # starting twice (like a second client boot) is stable

        service2 = TagWikiService.ServiceTagWiki( self.manager )
        service2.Start()

        self.assertTrue( self.service.IsInitialised() )

    def test_set_get_delete_flow( self ):

        job = self.service.SetPage( 'species:dog', KEY_A, 'Dog', '# Dog\n\ngood boy', [ 'doggo', 'pupper' ] )

        job.done.wait( timeout = 10 )

        page = self.service.GetPage( 'Species:Dog', KEY_A )

        self.assertIsNotNone( page )
        self.assertEqual( page.tag, 'species:dog' )
        self.assertEqual( page.title, 'Dog' )
        self.assertEqual( page.body, '# Dog\n\ngood boy' )
        self.assertEqual( page.GetOtherNames(), ( 'doggo', 'pupper' ) )

        self.assertIsNone( self.service.GetPage( 'species:dog', KEY_B ) )

        # change notification fired with the touched tag

        with self.manager.notifications_lock:

            self.assertIn( ( 'tagwiki', 'species:dog' ), self.manager.notifications )

        # delete

        job = self.service.DeletePages( [ ( 'species:dog', KEY_A ) ] )

        job.done.wait( timeout = 10 )

        self.assertIsNone( self.service.GetPage( 'species:dog', KEY_A ) )

    def test_bindings_for_tag( self ):

        self.service.SetPage( 'species:dog', KEY_A, 'from my tags' ).done.wait( timeout = 10 )
        self.service.SetPage( 'species:dog', KEY_B, 'from downloader tags' ).done.wait( timeout = 10 )

        bindings = self.service.GetBindingsForTag( 'species:dog' )

        self.assertEqual( set( bindings.keys() ), { KEY_A, KEY_B } )

        self.assertEqual( bindings[ KEY_A ].title, 'from my tags' )

        # a hex service key string also resolves (import / api friendliness)

        page = self.service.GetPage( 'species:dog', KEY_A.hex() )

        self.assertEqual( page.title, 'from my tags' )

    def test_invalid_tag_rejected( self ):

        with self.assertRaises( TagWikiTypes.TagWikiTagError ):

            self.service.SetPage( 'species:', KEY_A, '', '', [] )

        with self.assertRaises( TagWikiTypes.TagWikiFieldError ):

            self.service.SetPage( 'species:dog', KEY_A, 'x' * 600, '', [] )

        with self.assertRaises( TagWikiTypes.TagWikiError ):

            self.service.SetPage( 'species:dog', b'', '', '', [] )

    def test_search_and_stats( self ):

        self.service.SetPage( 'species:dog', KEY_A, 'Dog', 'a good boy' ).done.wait( timeout = 10 )
        self.service.SetPage( 'character:jane', KEY_A, 'Jane', 'protagonist' ).done.wait( timeout = 10 )
        self.service.SetPage( 'character:jane', KEY_B, 'Jane', 'protagonist' ).done.wait( timeout = 10 )

        pages = self.service.SearchPages( KEY_A, 'good' )

        self.assertEqual( [ page.tag for page in pages ], [ 'species:dog' ] )

        self.assertEqual( self.service.GetDomainStats(), { KEY_A : 2, KEY_B : 1 } )

        stats = self.service.GetStats()

        self.assertEqual( stats, { 'num_pages' : 3, 'num_domains' : 2, 'num_tags' : 2 } )

    def test_export_import_round_trip( self ):

        self.service.SetPage( 'species:dog', KEY_A, 'Dog', '# Dog' ).done.wait( timeout = 10 )

        export_data = self.service.ExportAll()

        self.assertEqual( len( export_data[ 'pages' ] ), 1 )

        job = self.service.ImportData( export_data )

        job.done.wait( timeout = 10 )

        self.assertEqual( job.result[ 'imported_pages' ], 1 )

    def test_import_rejects_garbage( self ):

        with self.assertRaises( TagWikiTypes.TagWikiError ):

            self.service.ImportData( 'not a dict' )

    def test_purge_orphan_pages( self ):

        self.service.SetPage( 'species:dog', KEY_A, '', '' ).done.wait( timeout = 10 )
        self.service.SetPage( 'species:dog', KEY_B, '', '' ).done.wait( timeout = 10 )

        # KEY_B vanished (the user deleted that tag domain)

        job = self.service.PurgeOrphanPages( { KEY_A } )

        self.assertIsNotNone( job )

        job.done.wait( timeout = 10 )

        self.assertEqual( job.result, 1 )

        self.assertIsNone( self.service.GetPage( 'species:dog', KEY_B ) )
        self.assertIsNotNone( self.service.GetPage( 'species:dog', KEY_A ) )

        # nothing to purge -> no job

        self.assertIsNone( self.service.PurgeOrphanPages( { KEY_A } ) )

    def test_delete_empty_is_noop( self ):

        self.assertIsNone( self.service.DeletePages( [] ) )


if __name__ == '__main__':

    unittest.main()
