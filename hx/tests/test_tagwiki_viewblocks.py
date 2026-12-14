# Hydrus Extended — WTFPL

"""Unit tests for hx.services.tagwiki.TagWikiViewBlocks (pure stdlib).

The view blocks are what the TagWiki page dialog appends under the page
body: the e621-style alias / implication lists derived from the main tag
system and the 'recent files with this tag' row. They are built as html
fragments here so the escaping and the link schemes are testable
without Qt.
"""

import unittest

from hx.services.tagwiki import TagWikiTypes
from hx.services.tagwiki import TagWikiViewBlocks as TWB


class TestHrefs( unittest.TestCase ):

    def test_tag_href_round_trip( self ):

        for tag in ( 'species:dog', 'character:jane harker', 'plain', 'weird&<>"tag', 'namespaced:under_score', 'юникод:тег' ):

            href = TWB.EncodeTagHref( tag )

            self.assertTrue( href.startswith( 'tagwiki:' ), href )

            self.assertNotIn( '"', href )
            self.assertNotIn( '<', href )

            self.assertEqual( TWB.DecodeTagHref( href ), tag )


    def test_decode_rejects_other_schemes( self ):

        self.assertEqual( TWB.DecodeTagHref( '' ), '' )

        self.assertEqual( TWB.DecodeTagHref( 'http://example.com' ), '' )

        self.assertEqual( TWB.DecodeTagHref( 'hxfile:2' ), '' )

        self.assertEqual( TWB.DecodeTagHref( 'tagwiki:' ), '' )


    def test_encode_requires_a_tag( self ):

        with self.assertRaises( TWB.TagWikiViewBlockError ):

            TWB.EncodeTagHref( '' )

        with self.assertRaises( TWB.TagWikiViewBlockError ):

            TWB.EncodeTagHref( None )


    def test_file_href( self ):

        self.assertEqual( TWB.ParseFileHref( 'hxfile:0' ), 0 )

        self.assertEqual( TWB.ParseFileHref( 'hxfile:11' ), 11 )

        self.assertIsNone( TWB.ParseFileHref( 'hxfile:dog' ) )

        self.assertIsNone( TWB.ParseFileHref( 'tagwiki:dog' ) )

        self.assertIsNone( TWB.ParseFileHref( None ) )


    def test_search_href( self ):

        self.assertTrue( TWB.IsSearchHref( TWB.BuildSearchHref() ) )

        self.assertTrue( TWB.IsSearchHref( 'hxsearch:all' ) )

        self.assertFalse( TWB.IsSearchHref( 'hxfile:0' ) )

        self.assertFalse( TWB.IsSearchHref( '' ) )



class TestSorting( unittest.TestCase ):

    def test_sort_namespace_then_subtag( self ):

        tags = [ 'dog', 'species:zebra', 'character:jane', 'species:ant', 'aardvark' ]

        self.assertEqual(
            TWB.SortTagsForDisplay( tags ),
            [ 'aardvark', 'dog', 'character:jane', 'species:ant', 'species:zebra' ]
        )


    def test_sort_case_insensitive( self ):

        self.assertEqual(
            TWB.SortTagsForDisplay( [ 'Beta', 'alpha', 'Charly' ] ),
            [ 'alpha', 'Beta', 'Charly' ]
        )



class TestTagRelationsBlocks( unittest.TestCase ):

    def test_empty_for_no_relations( self ):

        self.assertEqual( TWB.BuildTagRelationsBlocksHTML( 'dog', { 'dog' }, set(), set() ), '' )

        self.assertEqual( TWB.BuildTagRelationsBlocksHTML( '', { 'dog' }, set(), set() ), '' )


    def test_aliases_exclude_the_tag_itself( self ):

        html = TWB.BuildTagRelationsBlocksHTML( 'dog', { 'dog', 'doggo', 'pupper' }, set(), set() )

        self.assertIn( 'The following tags are aliased to this tag:', html )

        self.assertIn( 'tagwiki:doggo', html )
        self.assertIn( 'tagwiki:pupper', html )

        # the page's own tag must not be listed as its own alias

        self.assertNotIn( '>dog</a>', html )


    def test_implications_blocks( self ):

        html = TWB.BuildTagRelationsBlocksHTML(
            'dog',
            { 'dog' },
            { 'species:canid' },
            { 'breed:labrador', 'breed:puppy' }
        )

        self.assertNotIn( 'aliased to this tag', html )

        self.assertIn( 'This tag implicates:', html )
        self.assertIn( 'tagwiki:species%3Acanid', html )

        self.assertIn( 'The following tags implicate this tag:', html )
        self.assertIn( 'tagwiki:breed%3Alabrador', html )
        self.assertIn( 'tagwiki:breed%3Apuppy', html )

        # descendants are namespace-sorted

        self.assertLess( html.index( 'labrador' ), html.index( 'puppy' ) )


    def test_tags_are_html_escaped( self ):

        html = TWB.BuildTagRelationsBlocksHTML( 'dog', { 'dog', 'a<&>b' }, set(), set() )

        self.assertIn( 'a&lt;&amp;&gt;b</a>', html )

        self.assertNotIn( '<&>', html )


    def test_block_cap( self ):

        many = { f'species:tag{i:03d}' for i in range( 250 ) }

        html = TWB.BuildTagRelationsBlocksHTML( 'dog', many | { 'dog' }, set(), set() )

        self.assertEqual( html.count( '<a href=' ), TWB.MAX_TAGS_PER_BLOCK )



class TestRecentFilesBlock( unittest.TestCase ):

    @staticmethod
    def _ThumbName( index ):

        return f'hxtthumb://{index}'

    def test_no_files( self ):

        html = TWB.BuildRecentFilesHTML( 0, False, self._ThumbName )

        self.assertIn( 'recent files with this tag:', html )
        self.assertIn( 'none found', html )

        self.assertNotIn( '<img', html )


    def test_counts_and_thumbs( self ):

        html = TWB.BuildRecentFilesHTML( 5, False, self._ThumbName, search_href = 'hxsearch:all' )

        self.assertIn( 'recent files with this tag (5, newest first):', html )

        self.assertEqual( html.count( '<a href="hxfile:' ), 5 )

        self.assertIn( 'src="hxtthumb://0"', html )
        self.assertIn( 'src="hxtthumb://4"', html )
        self.assertNotIn( 'src="hxtthumb://5"', html )

        self.assertIn( 'show them all in a new page', html )


    def test_more_flag_shows_plus( self ):

        html = TWB.BuildRecentFilesHTML( 12, True, self._ThumbName )

        self.assertIn( '(12+, newest first):', html )


    def test_search_link_optional( self ):

        html = TWB.BuildRecentFilesHTML( 3, False, self._ThumbName, search_href = None )

        self.assertNotIn( 'show them all', html )



class TestHeaderBlock( unittest.TestCase ):

    def _Page( self ):

        return TagWikiTypes.TagWikiPage(
            tag = 'species:dog',
            tag_service_key = b'local tags',
            title = 'Dog',
            body = '# Dog\n\nbody',
            other_names = [ 'doggo', 'pupper' ],
            created = 1765440000,
            modified = 1765526400
        )


    def test_page_header( self ):

        html = TWB.BuildHeaderHTML( 'species:dog', 'my tags', self._Page() )

        self.assertIn( '<h1>Dog</h1>', html )

        self.assertIn( 'other names: doggo, pupper', html )

        self.assertIn( 'tag domain: my tags', html )

        self.assertIn( 'created:', html )
        self.assertIn( 'last modified:', html )


    def test_pageless_header( self ):

        html = TWB.BuildHeaderHTML( 'species:dog', 'my tags', None )

        self.assertIn( '<h1>species:dog</h1>', html )

        self.assertNotIn( 'other names', html )
        self.assertNotIn( 'created:', html )


    def test_escaping( self ):

        html = TWB.BuildHeaderHTML( '<dog & co>', 'my tags', None )

        self.assertIn( '<h1>&lt;dog &amp; co&gt;</h1>', html )



class TestTimestamps( unittest.TestCase ):

    def test_pretty( self ):

        import datetime

        stamp = 1765440000

        self.assertEqual(
            TagWikiTypes.TimestampToPretty( stamp ),
            datetime.datetime.fromtimestamp( stamp ).strftime( '%Y-%m-%d %H:%M' )
        )

        self.assertEqual( TagWikiTypes.TimestampToPretty( None ), 'unknown time' )

        self.assertEqual( TagWikiTypes.TimestampToPretty( 'garbage' ), 'unknown time' )



class TestEmbedHrefs( unittest.TestCase ):

    def test_embed_href_round_trip( self ):

        for index in ( 0, 1, 42, 63 ):

            href = TWB.EncodeEmbedHref( index )

            self.assertEqual( TWB.ParseEmbedHref( href ), index )

        self.assertIsNone( TWB.ParseEmbedHref( 'hxfile:3' ) )

        self.assertIsNone( TWB.ParseEmbedHref( 'tagwiki:dog' ) )

        self.assertIsNone( TWB.ParseEmbedHref( 'hxembed:dog' ) )

        self.assertIsNone( TWB.ParseEmbedHref( None ) )


    def test_embed_image_name( self ):

        self.assertEqual( TWB.BuildEmbedImageName( 3 ), 'hxembedimg://3' )

        self.assertEqual( TWB.ParseEmbedImageName( 'hxembedimg://3' ), 3 )

        self.assertIsNone( TWB.ParseEmbedImageName( 'hxtthumb://3' ) )

        self.assertIsNone( TWB.ParseEmbedImageName( 'hxembedimg://x' ) )

        self.assertIsNone( TWB.ParseEmbedImageName( None ) )



class TestWikiLinks( unittest.TestCase ):

    def _Prepare( self, body ):

        return TWB.PrepareBodyMarkdown( body )


    def test_plain_link( self ):

        ( prepared, embeds ) = self._Prepare( 'see [[species:dog]] here' )

        self.assertEqual( prepared, 'see [species:dog](tagwiki:species%3Adog) here' )

        self.assertEqual( embeds, [] )


    def test_display_text_and_normalisation( self ):

        ( prepared, embeds ) = self._Prepare( '[[character:Jane Harker|Jane]]' )

        # the link target is cleaned/lowercased, the display text kept

        self.assertEqual( prepared, '[Jane](tagwiki:character%3Ajane%20harker)' )


    def test_display_text_backslash_escaped( self ):

        ( prepared, embeds ) = self._Prepare( '[[dog|a\\b]]' )

        self.assertEqual( prepared, '[a\\\\b](tagwiki:dog)' )


    def test_display_text_cannot_contain_brackets( self ):

        # the [[...]] inner text excludes brackets, so a display text
        # with brackets keeps the whole thing literal (no broken link)

        ( prepared, embeds ) = self._Prepare( '[[dog|[not a link]]]' )

        self.assertEqual( prepared, '[[dog|[not a link]]]' )

        self.assertEqual( embeds, [] )


    def test_empty_display_falls_back_to_tag( self ):

        ( prepared, embeds ) = self._Prepare( '[[dog|]]' )

        self.assertEqual( prepared, '[dog](tagwiki:dog)' )


    def test_invalid_inner_text_left_literal( self ):

        for body in ( '[[dog:]]', '[[ ]]', '[[a\nb]]', '[[[]]]' ):

            ( prepared, embeds ) = self._Prepare( body )

            self.assertEqual( prepared, body, body )

            self.assertEqual( embeds, [] )


    def test_leftover_brackets_left_literal( self ):

        ( prepared, embeds ) = self._Prepare( '[[unclosed and [[dog]]' )

        # '[[unclosed and [[dog]]' -- the first '[[' has no closing ']]'
        # after it that doesn't cross another bracket, so only the last
        # pair can link

        self.assertIn( '](tagwiki:dog)', prepared )

        self.assertNotIn( ']]', prepared.split( '](tagwiki:dog)' )[ 0 ] )


    def test_leading_colon_display_kept( self ):

        # the link target is cleaned ('[[:dog]]' -> the tag 'dog') but
        # the display text keeps what the author wrote

        ( prepared, embeds ) = self._Prepare( '[[:dog]]' )

        self.assertEqual( prepared, '[:dog](tagwiki:dog)' )



class TestEmbedParsing( unittest.TestCase ):

    SHA = '0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef'

    SHA_BYTES = bytes.fromhex( SHA )


    def _One( self, body ):

        ( prepared, embeds ) = TWB.PrepareBodyMarkdown( body )

        self.assertEqual( len( embeds ), 1, prepared )

        return ( prepared, embeds[ 0 ] )


    def test_id_embed( self ):

        ( prepared, ref ) = self._One( 'the original ![[id:123]]!' )

        self.assertEqual( ref.kind, 'id' )
        self.assertEqual( ref.file_id, 123 )
        self.assertEqual( ref.raw, 'id:123' )

        # the alt text shows the spec text (escaped for markdown)

        self.assertEqual( prepared, 'the original ![id:123](hxembedimg://0)!' )


    def test_old_bare_token_syntax_is_literal_now( self ):

        # 0.6.0: the bare 'id:123' / 'sha256:...' / 'kvmeta:...' forms
        # are plain text; embeds need the '![[...]]' wrapper

        for body in ( 'the original id:123!', f'see sha256:{self.SHA}.', 'src kvmeta:art.source:deviantart end' ):

            ( prepared, embeds ) = TWB.PrepareBodyMarkdown( body )

            self.assertEqual( prepared, body, body )

            self.assertEqual( embeds, [], body )


    def test_id_boundaries( self ):

        # an '![[...]]' inner that is not a valid spec stays literal

        for body in ( 'pid:123', '![[id:]]', '![[id:abc]]', '![[id:12345678901234567890]]', 'myid:12', 'xid:34' ):

            ( prepared, embeds ) = TWB.PrepareBodyMarkdown( body )

            self.assertEqual( embeds, [], body )


    def test_unknown_embed_inner_stays_literal( self ):

        # no half-render: the '!' must not detach into a stray tag link

        ( prepared, embeds ) = TWB.PrepareBodyMarkdown( 'look ![[species:dog]] here' )

        self.assertEqual( prepared, 'look ![[species:dog]] here' )

        self.assertEqual( embeds, [] )


    def test_sha256_embed( self ):

        ( prepared, ref ) = self._One( f'see ![[sha256:{self.SHA}]].' )

        self.assertEqual( ref.kind, 'sha256' )
        self.assertEqual( ref.hash_hex, self.SHA )
        self.assertEqual( ref.GetHashBytes(), self.SHA_BYTES )
        self.assertEqual( ref.raw, f'sha256:{self.SHA}' )

        # uppercase hex is accepted and normalised

        ( prepared2, ref2 ) = self._One( f'![[sha256:{self.SHA.upper()}]]' )

        self.assertEqual( ref2.hash_hex, self.SHA )


    def test_sha256_length_strict( self ):

        for bad in ( self.SHA[ : 63 ], self.SHA + '0', '![[sha256:0123]]' ):

            ( prepared, embeds ) = TWB.PrepareBodyMarkdown( bad )

            self.assertEqual( embeds, [], bad )


    def test_kvmeta_embed_unquoted( self ):

        ( prepared, ref ) = self._One( '![[kvmeta:art.source:deviantart]]' )

        self.assertEqual( ref.kind, 'kvmeta' )
        self.assertEqual( ref.kv_key, 'art.source' )
        self.assertEqual( ref.kv_value, 'deviantart' )
        self.assertEqual( ref.raw, 'kvmeta:art.source:deviantart' )


    def test_kvmeta_value_keeps_its_exact_text( self ):

        # the ']]' delimits the value, so trailing punctuation and
        # spaces INSIDE the brackets are part of it (quote the value if
        # it must contain ']]' itself)

        for body in ( '![[kvmeta:k:v.]]', '![[kvmeta:k:v,]]', '![[kvmeta:k:3.14]]', '![[kvmeta:k:a b c]]', '![[kvmeta:k:(v)]]' ):

            ( prepared, ref ) = self._One( body )

            self.assertEqual( ref.kv_key, 'k', body )

        ( prepared, ref ) = self._One( '![[kvmeta:k:v.]]' )

        self.assertEqual( ref.kv_value, 'v.', ref.kv_value )

        ( prepared, ref ) = self._One( '![[kvmeta:k:a b c]]' )

        self.assertEqual( ref.kv_value, 'a b c', ref.kv_value )


    def test_kvmeta_value_quoted( self ):

        ( prepared, ref ) = self._One( '![[kvmeta:art.note:"hello world."]]' )

        self.assertEqual( ref.kv_value, 'hello world.' )

        # the raw token keeps the quotes for display

        self.assertEqual( ref.raw, 'kvmeta:art.note:"hello world."' )

        ( prepared, ref ) = self._One( "![[kvmeta:k:'a b']]" )

        self.assertEqual( ref.kv_value, 'a b' )


    def test_kvmeta_quoted_value_may_contain_brackets( self ):

        ( prepared, ref ) = self._One( '![[kvmeta:k:"a ]b"]]' )

        self.assertEqual( ref.kv_value, 'a ]b' )


    def test_kvmeta_value_with_colon( self ):

        ( prepared, ref ) = self._One( '![[kvmeta:art.source:https://example.com/x]]' )

        self.assertEqual( ref.kv_key, 'art.source' )
        self.assertEqual( ref.kv_value, 'https://example.com/x' )


    def test_kvmeta_key_charset( self ):

        ( prepared, ref ) = self._One( '![[kvmeta:a-b_9.sub-key_2:v]]' )

        self.assertEqual( ref.kv_key, 'a-b_9.sub-key_2' )

        # bad keys do not parse as embeds at all

        for body in ( '![[kvmeta:.bad:v]]', '![[kvmeta:-bad:v]]', '![[kvmeta:bad..key:v]]', '![[kvmeta:BAD:v]]', '![[kvmeta::v]]' ):

            ( prepared, embeds ) = TWB.PrepareBodyMarkdown( body )

            self.assertEqual( embeds, [], body )


    def test_kvmeta_without_embed_prefix_is_a_tag_link( self ):

        # '[[kvmeta:k:v]]' is a link to the TAG 'kvmeta:k:v' (or literal
        # if that is not a valid tag) -- never an embed

        ( prepared, embeds ) = TWB.PrepareBodyMarkdown( '[[kvmeta:k:v]]' )

        self.assertEqual( embeds, [] )

        self.assertNotIn( 'hxembedimg://', prepared )


    def test_embed_dedupe_and_indices( self ):

        ( prepared, embeds ) = TWB.PrepareBodyMarkdown( 'a ![[id:1]] b ![[id:1]] c ![[id:2]] d ![[kvmeta:k:v]] e ![[sha256:0123]]' )

        self.assertEqual( [ ref.raw for ref in embeds ], [ 'id:1', 'id:2', 'kvmeta:k:v' ] )
        self.assertEqual( [ ref.index for ref in embeds ], [ 0, 1, 2 ] )

        # ![[id:1]] appears twice but renders the same image both times

        self.assertEqual( prepared.count( 'hxembedimg://0' ), 2 )
        self.assertEqual( prepared.count( 'hxembedimg://1' ), 1 )


    def test_embed_cap( self ):

        body = ' '.join( f'![[id:{i}]]' for i in range( TWB.MAX_EMBEDS_PER_PAGE + 5 ) )

        ( prepared, embeds ) = TWB.PrepareBodyMarkdown( body )

        self.assertEqual( len( embeds ), TWB.MAX_EMBEDS_PER_PAGE )

        # tokens beyond the cap stay literal, full token intact

        self.assertIn( f'![[id:{TWB.MAX_EMBEDS_PER_PAGE + 4}]]', prepared )


    def test_custom_renderer( self ):

        ( prepared, embeds ) = TWB.PrepareBodyMarkdown( 'a ![[id:5]]', lambda ref: ref.GetPlaceholderMarkup() )

        self.assertEqual( prepared, 'a `[file: id:5]`' )


    def test_not_found_chip( self ):

        ( prepared, embeds ) = TWB.PrepareBodyMarkdown( 'a ![[id:5]]', lambda ref: ref.GetPlaceholderMarkup( 'file not found' ) )

        self.assertEqual( prepared, 'a `[file not found: id:5]`' )


class TestCodeProtection( unittest.TestCase ):

    def test_inline_code_untouched( self ):

        body = 'use `![[id:5]]` and `![[kvmeta:k:v]]` and `[[dog]]` inline'

        ( prepared, embeds ) = TWB.PrepareBodyMarkdown( body )

        self.assertEqual( prepared, body )

        self.assertEqual( embeds, [] )


    def test_fenced_code_untouched( self ):

        body = 'text\n\n```\n![[id:5]]\n![[kvmeta:k:v]]\n[[dog]]\n```\n\nmore ![[id:6]]'

        ( prepared, embeds ) = TWB.PrepareBodyMarkdown( body )

        self.assertIn( '![[id:5]]\n![[kvmeta:k:v]]\n[[dog]]', prepared )

        self.assertEqual( len( embeds ), 1 )
        self.assertEqual( embeds[ 0 ].raw, 'id:6' )


    def test_tilde_fence_untouched( self ):

        body = '~~~\n![[id:5]]\n~~~'

        ( prepared, embeds ) = TWB.PrepareBodyMarkdown( body )

        self.assertEqual( prepared, body )
        self.assertEqual( embeds, [] )


    def test_no_tokens_is_identity( self ):

        body = '# heading\n\n**bold** and [a link](https://x.example/a(b)) `code`\n\n> quote\n'

        ( prepared, embeds ) = TWB.PrepareBodyMarkdown( body )

        self.assertEqual( prepared, body )

        self.assertEqual( embeds, [] )


    def test_none_body( self ):

        ( prepared, embeds ) = TWB.PrepareBodyMarkdown( None )

        self.assertEqual( ( prepared, embeds ), ( '', [] ) )



class TestLimits( unittest.TestCase ):

    def test_recent_files_limit_is_small( self ):

        # a 'small block of recent posts' -- 12 keeps the dialog light

        self.assertLessEqual( TWB.MAX_RECENT_FILES, 12 )

        self.assertGreater( TWB.MAX_RECENT_FILES, 0 )



if __name__ == '__main__':

    unittest.main()
