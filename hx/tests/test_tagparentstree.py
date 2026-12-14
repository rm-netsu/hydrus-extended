# Hydrus Extended — WTFPL

"""Unit tests for the tag parents DAG -> tree layout (no Qt, no hydrus).

The core scenario is the exact example from the feature request: ten
(parent <- child) pairs over grandparent1/parent1/parent2/child1/
child2/childchild1/childchild2/extra1, laid out as

    grandparent1
        parent1
            child1
                childchild1
        parent2
        [parent1 + parent2]      <- unique parent combination = a branch
            child2
        ~                        <- anonymous branch, nearest common ancestor
            [child1 + child2]
                childchild2
            [childchild1 + childchild2]
                extra1
"""

import random
import unittest

from hx.ui import HXTagParentsTree as T


USER_EXAMPLE_PAIRS = [
    ( 'parent1', 'grandparent1' ),
    ( 'parent2', 'grandparent1' ),
    ( 'child1', 'parent1' ),
    ( 'child2', 'parent1' ),
    ( 'child2', 'parent2' ),
    ( 'childchild1', 'child1' ),
    ( 'childchild2', 'child1' ),
    ( 'childchild2', 'child2' ),
    ( 'extra1', 'childchild1' ),
    ( 'extra1', 'childchild2' ),
]


def TreeToTuple( roots ):
    """A comparable snapshot of a tree: ( kind, label, children-tuple )."""

    return tuple(
        ( node.kind, node.GetLabel(), TreeToTuple( node.children ) )
        for node in roots
    )


def Find( roots, label ):

    for node in T.IterNodes( roots ):

        if node.GetLabel() == label:

            return node

    return None


class TestUserExample( unittest.TestCase ):

    def setUp( self ):

        self.tree = T.BuildTagParentsTree( USER_EXAMPLE_PAIRS )

    def test_structure( self ):

        self.assertEqual(
            TreeToTuple( self.tree.roots ),
            (
                (
                    T.KIND_TAG, 'grandparent1', (
                        ( T.KIND_TAG, 'parent1', (
                            ( T.KIND_TAG, 'child1', (
                                ( T.KIND_TAG, 'childchild1', () ),
                            ) ),
                        ) ),
                        ( T.KIND_TAG, 'parent2', () ),
                        ( T.KIND_BRANCH, 'parent1 + parent2', (
                            ( T.KIND_TAG, 'child2', () ),
                        ) ),
                        ( T.KIND_ANON, '~', (
                            ( T.KIND_BRANCH, 'child1 + child2', (
                                ( T.KIND_TAG, 'childchild2', () ),
                            ) ),
                            ( T.KIND_BRANCH, 'childchild1 + childchild2', (
                                ( T.KIND_TAG, 'extra1', () ),
                            ) ),
                        ) ),
                    ),
                ),
            )
        )

    def test_counts( self ):

        self.assertEqual( self.tree.num_pairs, 10 )
        self.assertEqual( self.tree.num_tags, 8 )
        self.assertEqual( self.tree.num_branches, 3 )
        self.assertEqual( self.tree.cycle_tags, [] )
        self.assertEqual( self.tree.self_loop_tags, [] )

    def test_every_tag_once( self ):

        tags = [ node.tag for node in T.IterNodes( self.tree.roots ) if node.kind == T.KIND_TAG ]

        expected = { c for ( c, p ) in USER_EXAMPLE_PAIRS } | { p for ( c, p ) in USER_EXAMPLE_PAIRS }

        self.assertEqual( sorted( tags ), sorted( expected ) )
        self.assertEqual( len( tags ), len( set( tags ) ) )

    def test_parents_of( self ):

        self.assertEqual( self.tree.parents_of[ 'child2' ], ( 'parent1', 'parent2' ) )
        self.assertEqual( self.tree.parents_of[ 'childchild2' ], ( 'child1', 'child2' ) )
        self.assertEqual( self.tree.parents_of[ 'extra1' ], ( 'childchild1', 'childchild2' ) )
        self.assertEqual( self.tree.parents_of[ 'grandparent1' ], () )

    def test_deterministic_regardless_of_input_order( self ):

        reference = TreeToTuple( self.tree.roots )

        rng = random.Random( 42 )

        for _ in range( 10 ):

            pairs = list( USER_EXAMPLE_PAIRS )

            rng.shuffle( pairs )

            pairs = pairs + pairs[ : 3 ]  # duplicates are fine too

            self.assertEqual( TreeToTuple( T.BuildTagParentsTree( pairs ).roots ), reference )


class TestBranchesAndAnon( unittest.TestCase ):

    def test_branch_shared_by_same_parent_set( self ):

        # child_a and child_b have the exact same two parents -> one branch

        tree = T.BuildTagParentsTree( [
            ( 'child_a', 'p1' ),
            ( 'child_a', 'p2' ),
            ( 'child_b', 'p1' ),
            ( 'child_b', 'p2' ),
        ] )

        branch = Find( tree.roots, 'p1 + p2' )

        self.assertIsNotNone( branch )

        self.assertEqual(
            sorted( child.tag for child in branch.children ),
            [ 'child_a', 'child_b' ]
        )

        self.assertEqual( tree.num_branches, 1 )

    def test_different_parent_sets_are_different_branches( self ):

        tree = T.BuildTagParentsTree( [
            ( 'c12', 'p1' ),
            ( 'c12', 'p2' ),
            ( 'c13', 'p1' ),
            ( 'c13', 'p3' ),
        ] )

        self.assertEqual( tree.num_branches, 2 )

        self.assertIsNotNone( Find( tree.roots, 'p1 + p2' ) )
        self.assertIsNotNone( Find( tree.roots, 'p1 + p3' ) )

    def test_disconnected_roots_and_top_level_branch( self ):

        # r1 and r2 are unrelated roots; a child of both has no common
        # ancestor -> its branch sits at the top level

        tree = T.BuildTagParentsTree( [
            ( 'a', 'r1' ),
            ( 'b', 'r2' ),
            ( 'c', 'r1' ),
            ( 'c', 'r2' ),
        ] )

        self.assertEqual( [ node.GetLabel() for node in tree.roots if node.kind == T.KIND_TAG ], [ 'r1', 'r2' ] )

        branch = Find( tree.roots, 'r1 + r2' )

        self.assertIsNotNone( branch )

        self.assertIn( branch, tree.roots )  # top level

        self.assertEqual( [ child.tag for child in branch.children ], [ 'c' ] )

    def test_branch_under_branch( self ):

        # x and y are both children of the combination p1+p2; z with
        # parents x+y gets its own branch under that combination branch

        tree = T.BuildTagParentsTree( [
            ( 'x', 'p1' ),
            ( 'x', 'p2' ),
            ( 'y', 'p1' ),
            ( 'y', 'p2' ),
            ( 'z', 'x' ),
            ( 'z', 'y' ),
        ] )

        outer = Find( tree.roots, 'p1 + p2' )

        self.assertIsNotNone( outer )

        inner = Find( tree.roots, 'x + y' )

        self.assertIsNotNone( inner )

        self.assertIn( inner, outer.children )

    def test_single_anon_per_ancestor( self ):

        # a branch whose parents live in different subtrees of g (one a
        # direct child of g, one deeper) hangs under g's '~'; a second
        # branch converging at g shares that same single '~'

        tree = T.BuildTagParentsTree( [
            ( 'a', 'g' ),
            ( 'b', 'g' ),
            ( 'b2', 'b' ),
            ( 'a2', 'g' ),
            ( 'b3', 'b' ),
            ( 'x', 'a' ),
            ( 'x', 'b2' ),
            ( 'w', 'a2' ),
            ( 'w', 'b3' ),
        ] )

        g = tree.tag_to_node[ 'g' ]

        anons = [ child for child in g.children if child.kind == T.KIND_ANON ]

        self.assertEqual( len( anons ), 1 )

        anon = anons[ 0 ]

        self.assertIsNotNone( Find( anon.children, 'a + b2' ) )

        self.assertIsNotNone( Find( anon.children, 'a2 + b3' ) )

        # a branch whose members are both direct children of g sits
        # directly under g -- covered by the user example test
        # ([parent1 + parent2] under grandparent1)

    def test_child_order_tags_then_branches( self ):

        tree = T.BuildTagParentsTree( [
            ( 'z_child', 'g' ),
            ( 'a_child', 'g' ),
            ( 'm_child', 'g' ),
            ( 'deep', 'z_child' ),
        ] )

        g = tree.tag_to_node[ 'g' ]

        # tags first, sorted; no branch or '~' under g here

        self.assertEqual(
            [ ( child.kind, child.tag ) for child in g.children ],
            [
                ( T.KIND_TAG, 'a_child' ),
                ( T.KIND_TAG, 'm_child' ),
                ( T.KIND_TAG, 'z_child' ),
            ]
        )

    def test_branch_of_two_roots_is_top_level( self ):

        # the branch spans the two unrelated roots g and g2 -> top level

        tree = T.BuildTagParentsTree( [
            ( 'combo_child', 'g' ),
            ( 'combo_child', 'g2' ),
        ] )

        self.assertEqual( [ node.tag for node in tree.roots if node.kind == T.KIND_TAG ], [ 'g', 'g2' ] )

        branch = Find( tree.roots, 'g + g2' )

        self.assertIsNotNone( branch )

        self.assertIn( branch, tree.roots )

        self.assertEqual( [ child.tag for child in branch.children ], [ 'combo_child' ] )

    def test_namespaced_sorting( self ):

        tree = T.BuildTagParentsTree( [
            ( 'series:zeta', 'series:root' ),
            ( 'character:alice', 'series:root' ),
            ( 'plain', 'series:root' ),
        ] )

        g = tree.tag_to_node[ 'series:root' ]

        # unnamespaced first, then by namespace (matches the tagwiki
        # SortTagsForDisplay convention)

        self.assertEqual(
            [ child.tag for child in g.children ],
            [ 'plain', 'character:alice', 'series:zeta' ]
        )


class TestBrokenData( unittest.TestCase ):

    def test_empty( self ):

        tree = T.BuildTagParentsTree( [] )

        self.assertEqual( tree.roots, [] )
        self.assertEqual( tree.num_pairs, 0 )
        self.assertEqual( tree.num_tags, 0 )

    def test_single_pair( self ):

        tree = T.BuildTagParentsTree( [ ( 'child', 'parent' ) ] )

        self.assertEqual(
            TreeToTuple( tree.roots ),
            ( ( T.KIND_TAG, 'parent', ( ( T.KIND_TAG, 'child', () ), ) ), )
        )

    def test_self_loop_dropped( self ):

        tree = T.BuildTagParentsTree( [ ( 'x', 'x' ), ( 'child', 'parent' ) ] )

        self.assertEqual( tree.self_loop_tags, [ 'x' ] )

        self.assertIsNone( Find( tree.roots, 'x' ) )

        self.assertEqual( tree.num_pairs, 1 )

    def test_two_cycle( self ):

        tree = T.BuildTagParentsTree( [ ( 'b', 'a' ), ( 'a', 'b' ) ] )

        self.assertEqual( tree.cycle_tags, [ 'a' ] )

        # one extra root, the other member hangs under it; no explosion

        self.assertEqual( [ node.kind for node in tree.roots ], [ T.KIND_TAG ] )

        a = tree.tag_to_node[ 'a' ]

        self.assertIn( tree.tag_to_node[ 'b' ], a.children )

    def test_deep_cycle_with_hangers( self ):

        tree = T.BuildTagParentsTree( [
            ( 'c1', 'c2' ),
            ( 'c2', 'c3' ),
            ( 'c3', 'c1' ),
            ( 'd', 'c1' ),
        ] )

        self.assertEqual( tree.cycle_tags, [ 'c1' ] )

        # every tag placed exactly once

        self.assertEqual( len( tree.tag_to_node ), 4 )

        labels = { node.tag for node in T.IterNodes( tree.roots ) if node.kind == T.KIND_TAG }

        self.assertEqual( labels, { 'c1', 'c2', 'c3', 'd' } )

        # d and c3 hang under the cycle root, the cycle chains down

        c1 = tree.tag_to_node[ 'c1' ]

        self.assertIn( tree.tag_to_node[ 'd' ], c1.children )

        self.assertIn( tree.tag_to_node[ 'c3' ], c1.children )

    def test_duplicate_pairs( self ):

        pairs = [ ( 'child', 'parent' ), ( 'child', 'parent' ), ( 'child', 'parent' ) ]

        tree = T.BuildTagParentsTree( pairs )

        self.assertEqual( tree.num_pairs, 1 )


class TestStress( unittest.TestCase ):

    def test_wide_flat_graph( self ):

        pairs = []

        for i in range( 300 ):

            for parent in ( 'p0', 'p1', 'p2' ):

                pairs.append( ( f'child_{ i }', parent ) )

        tree = T.BuildTagParentsTree( pairs )

        self.assertEqual( len( tree.tag_to_node ), 303 )

        self.assertEqual( tree.num_branches, 1 )  # everyone's parents are exactly p0+p1+p2

        branch = Find( tree.roots, 'p0 + p1 + p2' )

        self.assertIsNotNone( branch )

        self.assertEqual( len( branch.children ), 300 )

    def test_deep_chain( self ):

        pairs = [ ( f'tag_{ i + 1 }', f'tag_{ i }' ) for i in range( 500 ) ]

        tree = T.BuildTagParentsTree( pairs )

        self.assertEqual( len( tree.roots ), 1 )

        node = tree.roots[ 0 ]

        depth = 0

        while node.children:

            self.assertEqual( len( node.children ), 1 )

            node = node.children[ 0 ]

            depth += 1

        self.assertEqual( depth, 500 )

    def test_every_pair_multi_parent_random( self ):

        # random DAG, every tag has 1-3 parents from earlier tags:
        # must place everything, once, without looping

        rng = random.Random( 123 )

        tags = [ f'tag_{ i }' for i in range( 120 ) ]

        pairs = set()

        for ( index, tag ) in enumerate( tags ):

            if index == 0:

                continue

            for parent in rng.sample( tags[ : index ], rng.randint( 1, min( 3, index ) ) ):

                pairs.add( ( tag, parent ) )

        tree = T.BuildTagParentsTree( pairs )

        self.assertEqual( len( tree.tag_to_node ), len( tags ) )

        self.assertEqual( tree.num_pairs, len( pairs ) )

        self.assertEqual( tree.cycle_tags, [] )

        # every tag reachable from the roots exactly once

        seen = [ node.tag for node in T.IterNodes( tree.roots ) if node.kind == T.KIND_TAG ]

        self.assertEqual( sorted( seen ), sorted( tags ) )


class TestComputePertinentPairs( unittest.TestCase ):
    """The two-pane view's chain-closure filter (0.6.0)."""

    def test_empty_seeds_give_empty_set( self ):

        self.assertEqual( T.ComputePertinentPairs( USER_EXAMPLE_PAIRS, set() ), set() )

        self.assertEqual( T.ComputePertinentPairs( USER_EXAMPLE_PAIRS, [ '', None ] ), set() )


    def test_whole_component_reached( self ):

        # the example graph is one connected component: any seed sees
        # every pair (childchild2 bridges the two halves through child1)

        result = T.ComputePertinentPairs( USER_EXAMPLE_PAIRS, [ 'child2' ] )

        self.assertEqual( result, set( USER_EXAMPLE_PAIRS ) )


    def test_isolated_pair_narrowing( self ):

        pairs = [
            ( 'a', 'b' ),
            ( 'b', 'a' ),
            ( 'child', 'parent' ),
        ]

        self.assertEqual( T.ComputePertinentPairs( pairs, [ 'child' ] ), { ( 'child', 'parent' ) } )

        # the cycle pair: seeding a reaches b and back

        self.assertEqual( T.ComputePertinentPairs( pairs, [ 'a' ] ), { ( 'a', 'b' ), ( 'b', 'a' ) } )


    def test_chain_walk_up_and_down( self ):

        pairs = [
            ( 'greatgrand', 'gg_parent' ),
            ( 'gg_parent', 'g_parent' ),
            ( 'g_parent', 'mid' ),
            ( 'mid', 'leaf' ),
            ( 'other_root', 'unrelated' ),
        ]

        # from mid: up to g_parent/gg_parent/greatgrand, down to leaf,
        # but never the unrelated island

        expected = {
            ( 'g_parent', 'mid' ),
            ( 'mid', 'leaf' ),
            ( 'gg_parent', 'g_parent' ),
            ( 'greatgrand', 'gg_parent' ),
        }

        self.assertEqual( T.ComputePertinentPairs( pairs, [ 'mid' ] ), expected )


    def test_cycle_safe( self ):

        pairs = [
            ( 'a', 'b' ),
            ( 'b', 'c' ),
            ( 'c', 'a' ),
            ( 'x', 'a' ),
        ]

        result = T.ComputePertinentPairs( pairs, [ 'x' ] )

        self.assertEqual( result, set( pairs ) )


if __name__ == '__main__':

    unittest.main()
