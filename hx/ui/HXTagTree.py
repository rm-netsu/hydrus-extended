# Hydrus Extended — WTFPL

"""Flat tag list -> namespace tree layout (pure, no Qt, no hydrus).

A flat tag list

    artist:ar1
    character:ch1
    character:ch2
    ns:aaa
    ns.subns:bbb
    ns.subns:ccc

becomes a tree grouped by namespace, where dotted namespaces nest:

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

Rules:

- the namespace is everything before the FIRST colon, the subtag
  everything after it (so a subtag may itself contain dots and colons:
  ``creator:john.doe`` is ``creator`` -> ``john.doe``, never split);
- a dotted namespace splits on ``.`` into nested grouping nodes
  (``ns.subns:x`` hangs under ``ns`` -> ``subns`` -> ``x``);
- an unnamespaced tag is a root leaf next to the namespace nodes;
- siblings sort case-insensitively by label (grouping nodes and tag
  leaves interleaved, NOT folders-first), with the raw label as a
  stable tie-breaker;
- a tag can coincide with a namespace: with both ``ns`` and ``ns:x``
  stored, the ``ns`` node carries the page for ``ns`` AND the ``x``
  child below it;
- duplicate tags collapse into one node (the first wins), and so do
  two tag strings that map to the same path (``:x`` behaves like
  ``x`` -- empty namespace segments are dropped, since hydrus' own tag
  cleaning never produces them).

This module is deliberately stdlib-only so hx/tests can run it without
Qt or hydrus.
"""

KIND_TAG = 'tag'  # a node an actual tag hangs on
KIND_NAMESPACE = 'namespace'  # a grouping node (one namespace segment)


class TagTreeNode:

    """One node of the tag tree.

    Attributes:
        label: the display label -- the namespace segment for grouping
            nodes, the subtag for tag nodes (``artist``, ``subns``,
            ``ar1``);
        path: the dotted namespace path for grouping nodes (``ns``,
            ``ns.subns``), or the full original tag for tag nodes;
        tag: the full original tag string when an actual tag hangs on
            this node, else None (a node can carry a tag AND children);
        children: the sorted child nodes (set by BuildTagTree).
    """

    def __init__( self, label: str, path: str ):

        self.label = label
        self.path = path
        self.tag = None
        self.children = []

        self._children_by_label = {}  # label -> node, while building


    @property
    def kind( self ) -> str:

        if self.tag is not None and self.children:

            return KIND_TAG + '+' + KIND_NAMESPACE

        if self.tag is not None:

            return KIND_TAG

        return KIND_NAMESPACE


    def GetLabel( self ) -> str:

        return self.label


    def GetTag( self ):

        return self.tag


    def GetPath( self ) -> str:

        return self.path


    def GetChildCount( self ) -> int:

        return len( self.children )


    def IterTags( self ):
        """Every full tag string in and under this node, tree order."""

        if self.tag is not None:

            yield self.tag

        for child in self.children:

            yield from child.IterTags()


def TagToPathParts( tag ) -> list:
    """A tag's node path: namespace segments split on '.', then the
    subtag (never split).

    ``artist:ar1`` -> ``['artist', 'ar1']``; ``ns.subns:bbb`` ->
    ``['ns', 'subns', 'bbb']``; ``dog`` -> ``['dog']``; ``''`` ->
    ``[]``. A tag with nothing but separators (``':'``) keeps its raw
    string as one part so it is never lost.
    """

    if not isinstance( tag, str ) or not tag:

        return []

    if ':' in tag:

        ( namespace, subtag ) = tag.split( ':', 1 )

        parts = [ segment for segment in namespace.split( '.' ) if segment ]

        if subtag:

            parts.append( subtag )

        if not parts:

            parts = [ tag ]

        return parts

    return [ tag ]


def _NodeSortKey( node: TagTreeNode ) -> tuple:
    """Case-insensitive by label, raw label as the stable tie-breaker."""

    return ( node.label.lower(), node.label )


def BuildTagTree( tags ) -> list:
    """Build the namespace forest for an iterable of tag strings.

    Returns the sorted root nodes; every node's ``children`` list is
    sorted the same way. Tags may repeat and may be in any order.
    """

    roots_by_label: dict = {}

    for tag in tags:

        parts = TagToPathParts( tag )

        if not parts:

            continue

        # walk (creating as needed) the grouping chain above the tag

        children_map = roots_by_label
        path_segments: list = []

        for segment in parts[ : -1 ]:

            path_segments.append( segment )

            node = children_map.get( segment )

            if node is None:

                node = TagTreeNode( segment, '.'.join( path_segments ) )

                children_map[ segment ] = node

            children_map = node._children_by_label

        # the tag node itself (first tag to arrive at a path wins)

        last = parts[ -1 ]

        node = children_map.get( last )

        if node is None:

            node = TagTreeNode( last, tag )

            children_map[ last ] = node

        if node.tag is None:

            node.tag = tag

    def _Finalise( node: TagTreeNode ) -> None:

        node.children = sorted( node._children_by_label.values(), key = _NodeSortKey )

        node._children_by_label = None

        for child in node.children:

            _Finalise( child )

    roots = sorted( roots_by_label.values(), key = _NodeSortKey )

    for root in roots:

        _Finalise( root )

    return roots


def IterNodes( roots ):
    """Every node of the forest, depth-first, grouping node first."""

    for root in roots:

        yield root

        yield from IterNodes( root.children )


def CountTagNodes( roots ) -> int:
    """How many nodes carry an actual tag (duplicates collapsed)."""

    return sum( 1 for node in IterNodes( roots ) if node.tag is not None )
