# Hydrus Extended — WTFPL

"""Unit tests for the flat tag list -> namespace tree layout (no Qt).

The core scenario is the exact example from the feature request:

    artist:ar1  character:ch1  character:ch2
    ns:aaa  ns.subns:bbb  ns.subns:ccc

laid out as

    + artist
        ar1
    + character
        ch1
        ch2
    + ns
        aaa
        + subns
            bbb
            ccc
"""

import unittest

from hx.ui import HXTagTree as T


USER_EXAMPLE_TAGS = [
    'artist:ar1',
    'character:ch1',
    'character:ch2',
    'ns:aaa',
    'ns.subns:bbb',
    'ns.subns:ccc',
]


def TreeToTuple( roots ):
    """A comparable snapshot of a tree: ( label, tag, children-tuple )."""

    return tuple(
        ( node.label, node.tag, TreeToTuple( node.children ) )
        for node in roots
    )


def RenderLines( roots ):
    """The user-example rendering: '+ ' before expandable nodes, children
    indented four spaces (so the exact example is comparable as text)."""

    lines = []

    def walk( nodes, depth ):

        for node in nodes:

            marker = '+ ' if node.children else ''

            lines.append( '    ' * depth + marker + node.label )

            walk( node.children, depth + 1 )

    walk( roots, 0 )

    return lines


class TestTagToPathParts( unittest.TestCase ):

    def test_namespaced( self ):

        self.assertEqual( T.TagToPathParts( 'artist:ar1' ), [ 'artist', 'ar1' ] )


    def test_dotted_namespace_nests( self ):

        self.assertEqual( T.TagToPathParts( 'ns.subns:bbb' ), [ 'ns', 'subns', 'bbb' ] )

        self.assertEqual(
            T.TagToPathParts( 'a.b.c:d' ),
            [ 'a', 'b', 'c', 'd' ]
        )


    def test_unnamespaced_is_one_part( self ):

        self.assertEqual( T.TagToPathParts( 'dog' ), [ 'dog' ] )


    def test_subtag_is_never_split( self ):

        # dots and colons in the subtag belong to the subtag

        self.assertEqual( T.TagToPathParts( 'creator:john.doe' ), [ 'creator', 'john.doe' ] )

        self.assertEqual( T.TagToPathParts( 'series:a:b' ), [ 'series', 'a:b' ] )


    def test_empty_and_garbage( self ):

        self.assertEqual( T.TagToPathParts( '' ), [] )

        self.assertEqual( T.TagToPathParts( None ), [] )

        self.assertEqual( T.TagToPathParts( 42 ), [] )

        # nothing but separators: keep the raw string, lose nothing

        self.assertEqual( T.TagToPathParts( ':' ), [ ':' ] )

        # empty namespace segments drop away (hydrus never stores them)

        self.assertEqual( T.TagToPathParts( ':x' ), [ 'x' ] )

        self.assertEqual( T.TagToPathParts( 'a..b:x' ), [ 'a', 'b', 'x' ] )


class TestBuildTagTree( unittest.TestCase ):

    def test_user_example( self ):

        roots = T.BuildTagTree( USER_EXAMPLE_TAGS )

        self.assertEqual(
            RenderLines( roots ),
            [
                '+ artist',
                '    ar1',
                '+ character',
                '    ch1',
                '    ch2',
                '+ ns',
                '    aaa',
                '    + subns',
                '        bbb',
                '        ccc',
            ]
        )


    def test_user_example_snapshot( self ):

        roots = T.BuildTagTree( USER_EXAMPLE_TAGS )

        self.assertEqual(
            TreeToTuple( roots ),
            (
                ( 'artist', None, ( ( 'ar1', 'artist:ar1', () ), ) ),
                (
                    'character',
                    None,
                    (
                        ( 'ch1', 'character:ch1', () ),
                        ( 'ch2', 'character:ch2', () ),
                    ),
                ),
                (
                    'ns',
                    None,
                    (
                        ( 'aaa', 'ns:aaa', () ),
                        (
                            'subns',
                            None,
                            (
                                ( 'bbb', 'ns.subns:bbb', () ),
                                ( 'ccc', 'ns.subns:ccc', () ),
                            ),
                        ),
                    ),
                ),
            )
        )


    def test_siblings_sort_case_insensitively_not_folders_first( self ):

        # leaves and grouping nodes interleave alphabetically: 'aaa'
        # before 'subns'; 'B' sorts between 'a' and 'c' case-insensitively

        roots = T.BuildTagTree( [ 'ns:aaa', 'ns.subns:z', 'B:y', 'a:x', 'c:w' ] )

        self.assertEqual(
            [ node.label for node in roots ],
            [ 'a', 'B', 'c', 'ns' ]
        )

        self.assertEqual(
            [ node.label for node in roots[ -1 ].children ],
            [ 'aaa', 'subns' ]
        )


    def test_unnamespaced_tags_are_root_leaves( self ):

        roots = T.BuildTagTree( [ 'dog', 'artist:x', 'cat' ] )

        self.assertEqual(
            TreeToTuple( roots ),
            (
                ( 'artist', None, ( ( 'x', 'artist:x', () ), ) ),
                ( 'cat', 'cat', () ),
                ( 'dog', 'dog', () ),
            )
        )


    def test_tag_that_coincides_with_a_namespace( self ):

        # both 'ns' and 'ns:x' exist: one node carries the tag AND the child

        roots = T.BuildTagTree( [ 'ns:aaa', 'ns' ] )

        self.assertEqual(
            TreeToTuple( roots ),
            ( ( 'ns', 'ns', ( ( 'aaa', 'ns:aaa', () ), ) ), )
        )

        node = roots[ 0 ]

        self.assertEqual( node.kind, 'tag+namespace' )

        self.assertEqual( list( node.IterTags() ), [ 'ns', 'ns:aaa' ] )


    def test_duplicates_collapse( self ):

        roots = T.BuildTagTree( [ 'x:1', 'x:1', 'x:1' ] )

        self.assertEqual( TreeToTuple( roots ), ( ( 'x', None, ( ( '1', 'x:1', () ), ) ), ) )

        self.assertEqual( T.CountTagNodes( roots ), 1 )


    def test_input_order_does_not_matter( self ):

        one = T.BuildTagTree( USER_EXAMPLE_TAGS )

        two = T.BuildTagTree( reversed( USER_EXAMPLE_TAGS ) )

        self.assertEqual( TreeToTuple( one ), TreeToTuple( two ) )


    def test_empty_input( self ):

        self.assertEqual( T.BuildTagTree( [] ), [] )

        self.assertEqual( T.BuildTagTree( [ '', None ] ), [] )


    def test_iter_nodes_and_counts( self ):

        roots = T.BuildTagTree( USER_EXAMPLE_TAGS )

        labels = [ node.label for node in T.IterNodes( roots ) ]

        self.assertEqual(
            labels,
            [ 'artist', 'ar1', 'character', 'ch1', 'ch2', 'ns', 'aaa', 'subns', 'bbb', 'ccc' ]
        )

        self.assertEqual( T.CountTagNodes( roots ), 6 )

        # grouping paths are dotted namespace prefixes, tag paths the tag

        by_label = { node.label: node for node in T.IterNodes( roots ) }

        self.assertEqual( by_label[ 'subns' ].GetPath(), 'ns.subns' )

        self.assertEqual( by_label[ 'bbb' ].GetPath(), 'ns.subns:bbb' )


if __name__ == '__main__':

    unittest.main()
