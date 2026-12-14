# Hydrus Extended — WTFPL

"""DAG -> tree layout for the tag parents tree editor (pure, no Qt).

Tag parents are (child, parent) pairs: a child can have several parents,
so the raw data is a directed acyclic graph (usually). The editor shows
it as a tree where every tag appears exactly once:

- a tag with a single parent hangs directly under that parent;
- a tag with several parents hangs under a *branch* node labelled with
  the exact combination of its parents -- "each unique combination of
  parents is a new branch" -- so two tags share a branch iff they have
  the exact same parent set;
- a branch node hangs under the **nearest common ancestor** of its
  parents (in the display tree): directly under it when every parent is
  a direct child of that ancestor, otherwise under a single anonymous
  `~` node that groups the branches converging at that ancestor.

The upstream database can contain cycles (borked repository data) and
self-loops; both are handled gracefully instead of looping forever:
self-loops are dropped, and the first tag of every unplaceable cycle is
surfaced as an extra root (its in-cycle parent edges are simply not
drawn; everything below it still attaches normally).

This module is deliberately stdlib-only so hx/tests can run it without
Qt or hydrus.
"""

import heapq

KIND_TAG = 'tag'
KIND_BRANCH = 'branch'  # children whose exact parent set is node.parents
KIND_ANON = 'anon'  # the '~' node at a nearest common ancestor

ANON_LABEL = '~'


def TagSortKey( tag: str ) -> tuple:
    """Namespace first, then case-insensitive subtag (stable for equals)."""

    if ':' in tag:

        ( namespace, subtag ) = tag.split( ':', 1 )

    else:

        ( namespace, subtag ) = ( '', tag )

    return ( namespace.lower(), subtag.lower(), tag )


class TagParentsTreeNode:
    """One node of the display tree.

    KIND_TAG: `tag` is set. KIND_BRANCH: `parents` is the sorted tuple of
    the parent combination. KIND_ANON: neither (renders as '~').
    """

    __slots__ = ( 'kind', 'tag', 'parents', 'children' )

    def __init__( self, kind: str, tag: str | None = None, parents: tuple | None = None ):

        self.kind = kind
        self.tag = tag
        self.parents = parents
        self.children: list[ TagParentsTreeNode ] = []

    def GetLabel( self ) -> str:

        if self.kind == KIND_TAG:

            return self.tag

        elif self.kind == KIND_BRANCH:

            return ' + '.join( self.parents )

        return ANON_LABEL

    def __repr__( self ):

        return f'<{self.kind} {self.GetLabel()!r} children={len( self.children )}>'


class TagParentsTree:
    """The built display tree plus the lookups the editor needs."""

    def __init__(
        self,
        roots: list[ TagParentsTreeNode ],
        tag_to_node: dict[ str, TagParentsTreeNode ],
        parents_of: dict[ str, tuple[ str, ... ] ],
        num_pairs: int,
        cycle_tags: list[ str ],
        self_loop_tags: list[ str ],
    ):

        self.roots = roots
        self.tag_to_node = tag_to_node
        self.parents_of = parents_of
        self.num_pairs = num_pairs
        self.cycle_tags = cycle_tags
        self.self_loop_tags = self_loop_tags

    @property
    def num_branches( self ) -> int:

        count = 0

        for node in IterNodes( self.roots ):

            if node.kind == KIND_BRANCH:

                count += 1

        return count

    @property
    def num_tags( self ) -> int:

        return len( self.tag_to_node )


def IterNodes( roots ):
    """Depth-first iteration over every node of the tree."""

    stack = list( reversed( roots ) )

    while stack:

        node = stack.pop()

        yield node

        stack.extend( reversed( node.children ) )


def _SortChildren( node: TagParentsTreeNode ):
    """Tags first, then branches, then the '~' group last."""

    tag_children = []
    branch_children = []
    anon_children = []

    for child in node.children:

        if child.kind == KIND_TAG:

            tag_children.append( child )

        elif child.kind == KIND_BRANCH:

            branch_children.append( child )

        else:

            anon_children.append( child )

    tag_children.sort( key = lambda n: TagSortKey( n.tag ) )
    branch_children.sort( key = lambda n: tuple( TagSortKey( p ) for p in n.parents ) )

    node.children = tag_children + branch_children + anon_children


def _BranchSortKey( node: TagParentsTreeNode ) -> tuple:

    return tuple( TagSortKey( p ) for p in node.parents )


def BuildTagParentsTree( pairs ) -> TagParentsTree:
    """Lay the (child, parent) pairs out as the display tree.

    `pairs` is any iterable of (child, parent) string tuples; duplicates
    are fine. The result is deterministic for a given set of pairs.
    """

    # --- 1. collect the effective parent sets ---

    parents_of: dict[ str, set[ str ] ] = {}
    self_loop_tags = set()

    for ( child, parent ) in pairs:

        if child == parent:

            self_loop_tags.add( child )

            continue

        parents_of.setdefault( child, set() ).add( parent )

        # make sure a parent-only tag still gets a node

        parents_of.setdefault( parent, set() )

    num_pairs = sum( len( parents ) for parents in parents_of.values() )

    # --- 2. placement order ---

    # A tag can only be placed once every one of its parents already has
    # a display position (Kahn over child -> parent edges, a heap keeps
    # the order deterministic). Whatever cannot be placed is part of (or
    # hangs under) a cycle: the alphabetically-first stuck tag is cut
    # loose as an extra root and the drain resumes, until every tag has
    # an order slot. cycle_tags collects the cut-loose ones.

    remaining_parents: dict[ str, set[ str ] ] = { tag: set( parents ) for ( tag, parents ) in parents_of.items() }

    children_waiting: dict[ str, set[ str ] ] = {}

    for ( child, parents ) in parents_of.items():

        for parent in parents:

            children_waiting.setdefault( parent, set() ).add( child )

    ready: list[ tuple ] = [ ( TagSortKey( tag ), tag ) for ( tag, parents ) in parents_of.items() if len( parents ) == 0 ]

    heapq.heapify( ready )

    ordered_tags: list[ str ] = []
    cycle_tags: list[ str ] = []
    placed: set[ str ] = set()

    def drain():

        while ready:

            ( _, tag ) = heapq.heappop( ready )

            if tag in placed:

                continue

            placed.add( tag )

            ordered_tags.append( tag )

            for child in children_waiting.get( tag, set() ):

                waiting = remaining_parents[ child ]

                waiting.discard( tag )

                if len( waiting ) == 0 and child not in placed:

                    heapq.heappush( ready, ( TagSortKey( child ), child ) )

    drain()

    while len( placed ) < len( parents_of ):

        stuck = sorted( ( tag for tag in parents_of if tag not in placed ), key = TagSortKey )

        cut_tag = stuck[ 0 ]

        cycle_tags.append( cut_tag )

        remaining_parents[ cut_tag ] = set()

        heapq.heappush( ready, ( TagSortKey( cut_tag ), cut_tag ) )

        drain()

    cycle_tag_set = set( cycle_tags )

    # --- 3. place every tag exactly once ---

    display_node: dict[ str, TagParentsTreeNode ] = {}
    node_parent: dict[ int, TagParentsTreeNode | None ] = {}  # id(node) -> parent node
    branch_nodes: dict[ frozenset, TagParentsTreeNode ] = {}
    anon_nodes: dict[ int, TagParentsTreeNode ] = {}  # id(nca node) -> its '~' node

    roots: list[ TagParentsTreeNode ] = []

    def make_tag_node( tag: str, parent_node: TagParentsTreeNode | None ) -> TagParentsTreeNode:

        node = TagParentsTreeNode( KIND_TAG, tag = tag )
        node_parent[ id( node ) ] = parent_node

        if parent_node is not None:

            parent_node.children.append( node )

        return node

    def get_chain( node: TagParentsTreeNode ) -> list[ TagParentsTreeNode ]:
        """node up to its root, inclusive."""

        return _Chain( node, node_parent )

    for tag in ordered_tags:

        parents = parents_of[ tag ]

        if len( parents ) == 0 or tag in cycle_tag_set:

            display_node[ tag ] = make_tag_node( tag, None )

            roots.append( display_node[ tag ] )

            continue

        if len( parents ) == 1:

            ( parent, ) = tuple( parents )

            display_node[ tag ] = make_tag_node( tag, display_node[ parent ] )

            continue

        # several parents: one branch per unique parent combination

        key = frozenset( parents )

        branch = branch_nodes.get( key )

        if branch is None:

            sorted_parents = tuple( sorted( parents, key = TagSortKey ) )

            member_nodes = [ display_node[ parent ] for parent in sorted_parents ]

            branch = _PlaceBranch( sorted_parents, member_nodes, node_parent, anon_nodes, roots )

            branch_nodes[ key ] = branch

        display_node[ tag ] = make_tag_node( tag, branch )

    # --- 4. stable, readable child order ---

    for node in IterNodes( roots ):

        _SortChildren( node )

    root_tags = [ node for node in roots if node.kind == KIND_TAG ]
    root_branches = [ node for node in roots if node.kind == KIND_BRANCH ]

    root_tags.sort( key = lambda n: TagSortKey( n.tag ) )
    root_branches.sort( key = _BranchSortKey )

    roots = root_tags + root_branches

    sorted_parents_of = { tag: tuple( sorted( parents, key = TagSortKey ) ) for ( tag, parents ) in parents_of.items() }

    return TagParentsTree(
        roots = roots,
        tag_to_node = display_node,
        parents_of = sorted_parents_of,
        num_pairs = num_pairs,
        cycle_tags = sorted( cycle_tags, key = TagSortKey ),
        self_loop_tags = sorted( self_loop_tags, key = TagSortKey ),
    )


def ComputePertinentPairs( all_pairs, seed_tags ) -> set:
    """The pairs relevant to the seed tags (the two-pane view's filter).

    Every pair whose child OR parent is reachable from a seed tag by
    walking parents up or children down -- the whole (grand)parent and
    (grand)child chains around the seeds (the seeds themselves count).
    Empty seeds -> the empty set, which the caller reads as 'no
    narrowing; show everything'. Cycle-safe, deterministic.
    """

    seeds = { tag for tag in seed_tags if tag }

    if not seeds:

        return set()

    parents_of: dict[ str, set[ str ] ] = {}
    children_of: dict[ str, set[ str ] ] = {}

    for ( child, parent ) in all_pairs:

        parents_of.setdefault( child, set() ).add( parent )

        children_of.setdefault( parent, set() ).add( child )

    closure = set( seeds )

    stack = list( seeds )

    while stack:

        tag = stack.pop()

        for parent in parents_of.get( tag, () ):

            if parent not in closure:

                closure.add( parent )

                stack.append( parent )

        for child in children_of.get( tag, () ):

            if child not in closure:

                closure.add( child )

                stack.append( child )

    return { ( child, parent ) for ( child, parent ) in all_pairs if child in closure or parent in closure }


def _Chain( node: TagParentsTreeNode, node_parent: dict ) -> list[ TagParentsTreeNode ]:
    """node up to its root, inclusive."""

    result = []
    current = node

    while current is not None:

        result.append( current )

        current = node_parent.get( id( current ) )

    return result


def _PlaceBranch( sorted_parents, member_nodes, node_parent, anon_nodes, roots ) -> TagParentsTreeNode:
    """Create the branch node for one parent combination and attach it.

    It hangs at the nearest common ancestor of the members' display
    nodes: directly under it when every member is a direct child of that
    ancestor, otherwise under the ancestor's single anonymous '~' node.
    Parents from disconnected trees produce a top-level branch.
    """

    chains = [ _Chain( node, node_parent ) for node in member_nodes ]

    shared = set( chains[ 0 ] ).intersection( *chains[ 1 : ] )

    if len( shared ) == 0:

        branch = TagParentsTreeNode( KIND_BRANCH, parents = sorted_parents )
        node_parent[ id( branch ) ] = None

        roots.append( branch )

        return branch

    # the display tree is a tree, so the shared ancestors form a chain:
    # the deepest one is met first walking up from member 0

    nca = chains[ 0 ][ next( i for ( i, node ) in enumerate( chains[ 0 ] ) if node in shared ) ]

    every_member_is_direct_child = all( node_parent.get( id( member_node ) ) is nca for member_node in member_nodes )

    if every_member_is_direct_child:

        branch = TagParentsTreeNode( KIND_BRANCH, parents = sorted_parents )
        node_parent[ id( branch ) ] = nca

        nca.children.append( branch )

        return branch

    anon = anon_nodes.get( id( nca ) )

    if anon is None:

        anon = TagParentsTreeNode( KIND_ANON )
        node_parent[ id( anon ) ] = nca

        nca.children.append( anon )

        anon_nodes[ id( nca ) ] = anon

    branch = TagParentsTreeNode( KIND_BRANCH, parents = sorted_parents )
    node_parent[ id( branch ) ] = anon

    anon.children.append( branch )

    return branch
