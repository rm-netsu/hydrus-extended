# Hydrus Extended — WTFPL

"""Namespace-tree layout for hydrus' file tag lists (0.7.0).

The three places hydrus shows the tags of files --

* the search page sidebar ('selection tags' box),
* the manage tags dialog ('tags' box),
* the media viewer tags hover window,

-- all render through ``ClientGUIListBoxes.ListBoxTagsMedia``: a flat,
custom-painted list of tag terms. This module turns that flat list into a
tree grouped by namespace, exactly like ``HXTagTree`` draws it for the
tagwiki browser:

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

Leaf rows show the bare subtag -- the namespace is already the grouping
row above them (0.7.0: the redundant 'ns:' prefix is dropped from the
painted row, and the media viewer's background copy of the list draws
the same tree).

Each of the three places has its own flat/tree setting (options dialog,
'tag presentation' page), so they can be flipped individually. Three
more presentation settings apply to every tree (0.8.0): the **indent
width** in characters of the list's font (default 4, 0..16), whether
**new namespace branches start collapsed** (default: expanded), and the
**remembered expand/collapse state** of every namespace you toggled --
per namespace path and per place, kept between dialogs and sessions
(the right-click menu also offers expand-all / collapse-all).

How it works
------------

Upstream keeps its own term list machinery (append / sort / index maps /
positional rows); the patches add five thin hooks into
``ClientGUIListBoxes`` (plus one in ``ClientGUICanvas``, for the media
viewer's background copy of the list) and one attach call per
construction site, and all logic lives here:

* ``AttachToListBox`` gives a listbox a ``TagListTreeController``;
* after every upstream sort / data change the controller REBUILDS the
  layout: it takes the real tag terms out of ``_ordered_terms``, builds
  the namespace forest with ``HXTagTree.BuildTagTree``, and writes back
  an interleaved list of real terms and ``HXNamespaceListTerm`` grouping
  rows (collapsed branches drop their real terms from the list, so
  nothing hidden is ever painted or counted as a row);
* ``GetIndentPixels`` answers the patched ``_Redraw`` with the row's
  depth indent;
* ``StripNamespaceFromRowTexts`` (also called by ``_Redraw``) drops the
  redundant ``ns:`` prefix from leaf rows -- the namespace is the
  grouping row above them;
* ``HandleClick`` toggles expand/collapse when a namespace row is
  clicked;
* ``DrawBackgroundTreeTags`` paints the tree into the media viewer
  canvas background, the copy the canvas shows before the tags hover
  window pops in.

``HXNamespaceListTerm`` is a well-behaved ``ListBoxItem``: it hashes to a
value no real tag term can collide with, its ``__lt__`` never raises
(mixed sorts are thrown away by the next rebuild anyway), and a
collapsed node's ``GetTags`` / ``GetCopyableTexts`` return the tags of
its whole branch -- so the manage-tags autocomplete context and 'copy'
commands keep seeing the complete tag set even when branches are folded.

This module is deliberately free of Qt and hydrus imports at module
scope, so hx/tests can exercise the whole layout engine without a gui.
"""

import traceback
import weakref

from hx.ui import HXTagTree

MODE_FLAT = 'flat'
MODE_TREE = 'tree'

MODE_LABELS = {
    MODE_FLAT: 'flat list',
    MODE_TREE: 'namespace tree',
}

LOCATION_SEARCH_PAGE = 'search_page'
LOCATION_MANAGE_TAGS = 'manage_tags'
LOCATION_MEDIA_VIEWER = 'media_viewer'

# every place that can be switched individually; the keys are also the
# ui-setting suffixes ('tag_list_display_<key>')

LOCATION_LABELS = {
    LOCATION_SEARCH_PAGE: 'search page tag list',
    LOCATION_MANAGE_TAGS: 'manage tags dialog tag list',
    LOCATION_MEDIA_VIEWER: 'media viewer tag list',
}

SETTING_KEY_PREFIX = 'tag_list_display_'

# --- the tree presentation settings (0.8.0) ---

# the indent of one depth level, in characters of the list's font

INDENT_SETTING = 'tag_tree_indent_chars_v1'
INDENT_DEFAULT_CHARS = 4
INDENT_MIN_CHARS = 0
INDENT_MAX_CHARS = 16

# whether namespace branches never seen before start collapsed

START_COLLAPSED_SETTING = 'tag_tree_start_collapsed_v1'

# the remembered expand/collapse state: { location: { path: expanded } }
# (an explicit toggle writes the path's state; unseen paths take the
# start-collapsed default)

TREE_STATE_SETTING = 'tag_tree_state_v1'

# the expander text prefix, drawn exactly like the user spec'd it

EXPANDER_COLLAPSED = '+'
EXPANDER_EXPANDED = '-'

# one indent step is the width of four characters of the list's font
# (the default of the tag_tree_indent_chars_v1 setting)

INDENT_STEP_CHARS = INDENT_DEFAULT_CHARS

# Qt: MouseButton.LeftButton -- compared as an int so this module needs
# no qtpy import (PyQt5/PySide2/PySide6 all agree on the value)

_QT_LEFT_BUTTON = 1

# live controllers, so an options change can re-layout open lists right
# away (weak: a destroyed listbox drops out on its own)

_controllers: 'weakref.WeakKeyDictionary' = weakref.WeakKeyDictionary()

# display-mode cache: the settings blob lives in the hx framework db and
# is read on every layout pass, so remember per-location values and
# invalidate on write (the options page is the only writer)

_mode_cache: dict = {}

# the indent width (characters) -- cached, invalidated on write

_indent_chars_cache: int | None = None

# whether unseen namespaces start collapsed -- cached, invalidated on
# write

_start_collapsed_cache: bool | None = None

# the remembered expand/collapse state -- { location: { path: bool } },
# loaded once, updated on every toggle, written back write-behind

_tree_state_cache: dict | None = None


def ResetCachesForTests() -> None:
    """Drop every cached setting (tests use this between fixtures)."""

    global _indent_chars_cache, _start_collapsed_cache, _tree_state_cache

    _mode_cache.clear()

    _indent_chars_cache = None
    _start_collapsed_cache = None
    _tree_state_cache = None


# --- the tree presentation settings (0.8.0) ---


def GetIndentStepChars() -> int:
    """The indent of one tree depth, in characters of the list font."""

    global _indent_chars_cache

    if _indent_chars_cache is None:

        from hx.ui import HXUISettings

        value = HXUISettings.GetUISetting( INDENT_SETTING, INDENT_DEFAULT_CHARS )

        if isinstance( value, bool ) or not isinstance( value, int ):

            value = INDENT_DEFAULT_CHARS

        value = max( INDENT_MIN_CHARS, min( INDENT_MAX_CHARS, value ) )

        _indent_chars_cache = value

    return _indent_chars_cache


def SetIndentStepChars( chars: int ) -> None:
    """Persist the indent width and re-layout every live tree."""

    global _indent_chars_cache

    if isinstance( chars, bool ) or not isinstance( chars, int ):

        raise ValueError( f'The indent width must be an int (characters), got {chars!r}.' )

    chars = max( INDENT_MIN_CHARS, min( INDENT_MAX_CHARS, chars ) )

    from hx.ui import HXUISettings

    HXUISettings.SetUISetting( INDENT_SETTING, chars )

    _indent_chars_cache = chars

    NotifyDisplaySettingsChanged()


def GetStartCollapsed() -> bool:
    """Whether namespace branches never seen before start collapsed."""

    global _start_collapsed_cache

    if _start_collapsed_cache is None:

        from hx.ui import HXUISettings

        _start_collapsed_cache = HXUISettings.GetUISetting( START_COLLAPSED_SETTING, False ) is True

    return _start_collapsed_cache


def SetStartCollapsed( collapsed: bool ) -> None:

    global _start_collapsed_cache

    from hx.ui import HXUISettings

    HXUISettings.SetUISetting( START_COLLAPSED_SETTING, bool( collapsed ) )

    _start_collapsed_cache = bool( collapsed )

    NotifyDisplaySettingsChanged()


def _GetTreeState() -> dict:
    """The remembered expand/collapse states, loaded once."""

    global _tree_state_cache

    if _tree_state_cache is None:

        from hx.ui import HXUISettings

        value = HXUISettings.GetUISetting( TREE_STATE_SETTING, {} )

        if not isinstance( value, dict ):

            value = {}

        _tree_state_cache = {

            location: {
                path: ( state is True )
                for ( path, state ) in paths.items()
                if isinstance( path, str )
            }

            for ( location, paths ) in value.items()
            if isinstance( location, str ) and isinstance( paths, dict )

        }

    return _tree_state_cache


def _WriteTreeState() -> None:

    if _tree_state_cache is None:

        return

    from hx.ui import HXUISettings

    HXUISettings.SetUISetting( TREE_STATE_SETTING, _tree_state_cache )


def _GetExpandedState( location_key: str, path: str ) -> bool:
    """The initial expanded state of one namespace path: what you last
    left it at, else the start-collapsed default."""

    location_state = _GetTreeState().get( location_key, {} )

    if path in location_state:

        return location_state[ path ]

    return not GetStartCollapsed()


def _RememberExpandedState( location_key: str, path: str, expanded: bool ) -> None:

    _GetTreeState().setdefault( location_key, {} )[ path ] = expanded

    _WriteTreeState()


def GetDisplayMode( location_key: str ) -> str:
    """The flat/tree mode for one place ('flat' when never set)."""

    if location_key not in LOCATION_LABELS:

        return MODE_FLAT

    if location_key in _mode_cache:

        return _mode_cache[ location_key ]

    from hx.ui import HXUISettings

    value = HXUISettings.GetUISetting( SETTING_KEY_PREFIX + location_key, MODE_FLAT )

    if value not in ( MODE_FLAT, MODE_TREE ):

        value = MODE_FLAT

    _mode_cache[ location_key ] = value

    return value


def SetDisplayMode( location_key: str, mode: str ) -> None:
    """Persist the flat/tree mode for one place and refresh live lists."""

    if location_key not in LOCATION_LABELS:

        raise ValueError( f'unknown tag list location: {location_key!r}' )

    if mode not in ( MODE_FLAT, MODE_TREE ):

        raise ValueError( f'unknown tag list display mode: {mode!r}' )

    from hx.ui import HXUISettings

    HXUISettings.SetUISetting( SETTING_KEY_PREFIX + location_key, mode )

    _mode_cache[ location_key ] = mode

    NotifyDisplaySettingsChanged()


def NotifyDisplaySettingsChanged() -> None:
    """Re-layout every live tree-capable listbox (options commit)."""

    for ( listbox, controller ) in list( _controllers.items() ):

        try:

            controller.RefreshAfterSettingsChange()

        except Exception:

            traceback.print_exc()


def AttachToListBox( listbox, location_key: str ) -> None:
    """Give one tag listbox its tree controller (patch hook funnel).

    Called right after each construction site builds its listbox (the
    two page sidebars, the manage-tags dialog, the media viewer hover);
    the list is still empty, this only wires it up.
    """

    try:

        if location_key not in LOCATION_LABELS:

            return

        controller = TagListTreeController( listbox, location_key )

        listbox._hx_tree_controller = controller

        _controllers[ listbox ] = controller

        # in case terms were set before we attached (not the case at the
        # three sites today, but harmless)

        controller.Rebuild()

    except Exception:

        traceback.print_exc()


def GetController( listbox ):
    """The controller attached to a listbox, if any (for tests)."""

    controller = getattr( listbox, '_hx_tree_controller', None )

    if isinstance( controller, TagListTreeController ):

        return controller

    return None


def _HumanInt( value: int ) -> str:

    return format( int( value ), ',' )


class HXNamespaceListTerm:
    """A grouping row of the tree: one namespace segment.

    Behaves like a hydrus ``ListBoxItem`` (hash / eq / lt / texts /
    tags / async no-ops) so it can sit in ``_ordered_terms`` next to the
    real tag terms without any upstream code noticing the difference.

    A collapsed node answers ``GetTags`` / ``GetCopyableTexts`` with the
    tags of its whole branch (see module docstring); an expanded node
    owns no tags at all -- its children are in the list themselves.
    """

    def __init__( self, path: str, label: str ):

        self.path = path # 'ns' / 'ns.subns' -- also the colour namespace
        self.label = label # the segment itself, e.g. 'subns'

        self.expanded = True
        self.depth = 0
        self.child_count = 0
        self.show_counts = False

        self.current_count = 0
        self.pending_count = 0
        self.petitioned_count = 0
        self.deleted_count = 0

        self._descendant_tags: list | None = None # only set while collapsed

    def __repr__( self ):

        return f'<HXNamespaceListTerm {self.path}>'

    def __hash__( self ):

        # a tuple hash: real terms hash their tag string, so this can
        # never collide with one

        return hash( ( '#hx-namespace#', self.path ) )

    def __eq__( self, other ):

        if isinstance( other, HXNamespaceListTerm ):

            return self.path == other.path

        return NotImplemented

    def __lt__( self, other ):

        # upstream sorts the mixed list before our rebuild throws the
        # order away; this must simply never raise (returning
        # NotImplemented for a non-pseudo other would make list.sort()
        # raise TypeError when the other side does the same)

        if isinstance( other, HXNamespaceListTerm ):

            return self._SortKey() < other._SortKey()

        try:

            texts = other.GetCopyableTexts()

        except Exception:

            return True

        if not texts:

            return True

        return self._SortKey() < ( texts[0].lower(), texts[0] )

    def __gt__( self, other ):

        # the reflected '<' of real terms: they answer NotImplemented
        # for us, and Python then asks us -- without this the mixed
        # sort raises TypeError ('<' not supported between instances)

        if isinstance( other, HXNamespaceListTerm ):

            return self._SortKey() > other._SortKey()

        try:

            texts = other.GetCopyableTexts()

        except Exception:

            return False

        if not texts:

            return False

        return self._SortKey() > ( texts[0].lower(), texts[0] )

    def _SortKey( self ):

        return ( self.label.lower(), self.label )

    # --- ListBoxItem protocol ---

    def CanFadeColours( self ):

        return False

    def GetBestTag( self ) -> str:

        return self.path

    def GetTag( self ) -> str:
        """The namespace path -- upstream calls GetTag() on every term
        (sorts, context-tag signals); a path reads like a tag string and
        is harmless there."""

        return self.path

    def GetSimpleSortText( self ):

        return None

    def GetCopyableTexts( self, with_counts = False, include_parents = False, collapse_ors = False ) -> list:

        if self.expanded:

            return []

        if self._descendant_tags is None:

            return []

        return list( self._descendant_tags )

    def GetSearchPredicates( self ) -> list:

        return []

    def GetRowCount( self, show_parent_rows: bool ) -> int:

        return 1

    def GetRowsOfPresentationTextsWithNamespaces( self, render_for_user, sibling_decoration_allowed, sibling_connector_string, sibling_connector_namespace, parent_decoration_allowed, show_parent_rows ) -> list:
        """The visible row: '<+ or -> label' plus the branch counts."""

        expander = EXPANDER_EXPANDED if self.expanded else EXPANDER_COLLAPSED

        text = f'{expander} {self.label}'

        if self.show_counts:

            if self.current_count > 0:

                text += f' ({_HumanInt( self.current_count )})'

            if self.pending_count > 0:

                text += f' (+{_HumanInt( self.pending_count )})'

            if self.petitioned_count > 0:

                text += f' (-{_HumanInt( self.petitioned_count )})'

            if self.deleted_count > 0:

                text += f' (X{_HumanInt( self.deleted_count )})'

        else:

            # mirrors ListBoxItemTextTagWithCounts without actual counts

            if self.pending_count > 0:

                text += ' (+)'

            if self.petitioned_count > 0:

                text += ' (-)'

            if self.deleted_count > 0:

                text += ' (X)'

        return [ [ ( text, 'namespace', self.path ) ] ]

    def GetTags( self ) -> set:

        if self.expanded:

            return set()

        if self._descendant_tags is None:

            return set()

        return set( self._descendant_tags )

    def SetIdealTag( self, ideal_tag ):

        pass

    def SetParents( self, parents ):

        pass

    def UpdateFromOtherTerm( self, term ):

        pass


class TagListTreeController:
    """Owns the tree layout of one listbox.

    All upstream state it touches belongs to the pinned upstream v698
    ``ListBox`` / ``ListBoxTagsMedia`` implementation.
    """

    def __init__( self, listbox, location_key: str ):

        self._listbox = listbox
        self._location_key = location_key

        self._had_tree_layout = False # was the last rebuild a tree
        self._rebuilding = False # re-entrancy guard

        self._tag_depths: dict = {} # tag string -> depth
        self._namespace_terms: dict = {} # path -> HXNamespaceListTerm (reused)

        self._indent_step_pixels: int | None = None

    @property
    def location_key( self ) -> str:

        return self._location_key

    def GetDisplayMode( self ) -> str:

        return GetDisplayMode( self._location_key )

    def GetRealTermCount( self ) -> int:
        """How many real tags the list holds -- grouping rows are not
        tags, and collapsed branches still count (the manage-tags
        dialog's tab counter and every count derived from
        ``GetNumTerms`` must not wobble when a branch folds).

        The authoritative number is the counter-derived current tag set
        (exactly what the flat list shows); listboxes without the
        counter machinery fall back to visible real terms plus the
        descendants of collapsed branches.
        """

        try:

            current_tags = self._GetCurrentTags()

            if current_tags is not None:

                return len( current_tags )

            count = 0

            for term in self._listbox._ordered_terms:

                if isinstance( term, HXNamespaceListTerm ):

                    if not term.expanded and term._descendant_tags is not None:

                        count += len( term._descendant_tags )

                else:

                    count += 1

            return count

        except Exception:

            traceback.print_exc()

            return len( self._listbox._ordered_terms )

    # --- layout ---

    def Rebuild( self ) -> None:
        """Re-derive the whole layout from the current real terms.

        Runs after every upstream sort / data change (patch hooks), and
        after a toggle; idempotent, guarded against re-entrancy.
        """

        if self._rebuilding:

            return

        self._rebuilding = True

        try:

            self._Rebuild()

        except Exception:

            traceback.print_exc()

        finally:

            self._rebuilding = False

    def _Rebuild( self ) -> None:

        listbox = self._listbox

        mode = GetDisplayMode( self._location_key )

        if mode == MODE_FLAT and not self._had_tree_layout:

            # vanilla behaviour: nothing to do, upstream state is intact

            return

        real_terms = [ term for term in listbox._ordered_terms if not isinstance( term, HXNamespaceListTerm ) ]

        if mode == MODE_FLAT:

            # leaving tree mode: the full real term set (a collapsed
            # branch's terms are not in _ordered_terms -- the counters
            # bring them back), then the native sort

            self._had_tree_layout = False
            self._tag_depths = {}

            tag_to_term = self._CollectTerms( real_terms )

            listbox._ordered_terms = list( tag_to_term.values() )

            listbox._RegenTermsToIndices()

            self._PruneSelection()

            listbox._Sort() # our _Sort hook re-enters Rebuild, which no-ops on the guard

            return

        # tree mode

        self._had_tree_layout = True

        tag_to_term = self._CollectTerms( real_terms )

        roots = HXTagTree.BuildTagTree( tag_to_term.keys() )

        show_counts = bool( getattr( listbox, '_include_counts', False ) )

        new_terms = []
        tag_depths = {}
        live_paths = set()

        self._EmitNodes( roots, 0, new_terms, tag_to_term, tag_depths, live_paths, show_counts )

        # forget grouping rows of namespaces that vanished

        for path in list( self._namespace_terms.keys() ):

            if path not in live_paths:

                del self._namespace_terms[ path ]

        self._tag_depths = tag_depths

        listbox._ordered_terms = new_terms

        listbox._RegenTermsToIndices()

        self._PruneSelection()

        listbox._last_hit_logical_index = None

    def _CollectTerms( self, real_terms: list ) -> dict:
        """tag -> term for the whole current tag set.

        The authoritative source of what belongs in a media tag list is
        its counters (upstream ``_UpdateTerms`` derives the very same
        set), NOT ``_ordered_terms``: the terms of a collapsed branch
        are not in the list, so expanding must bring them back from the
        counters. Existing term objects are reused (they keep async
        sibling / parent decorations); missing ones are regenerated
        through upstream's own ``_GenerateTermFromTag``.

        Falls back to the visible real terms for listboxes without the
        counter machinery.
        """

        listbox = self._listbox

        current_tags = self._GetCurrentTags()

        if current_tags is None:

            tag_to_term = {}

            for term in real_terms:

                try:

                    tag_to_term.setdefault( term.GetTag(), term )

                except Exception:

                    continue

            return tag_to_term

        tag_to_term = {}

        for term in real_terms:

            try:

                tag = term.GetTag()

            except Exception:

                continue

            if tag in current_tags:

                tag_to_term[ tag ] = term

        if not current_tags.issubset( tag_to_term.keys() ):

            try:

                generate = listbox._GenerateTermFromTag

            except Exception:

                generate = None

            if generate is not None:

                for tag in current_tags:

                    if tag in tag_to_term:

                        continue

                    try:

                        tag_to_term[ tag ] = generate( tag )

                        # a regenerated term starts without async
                        # sibling/parent info; queue the lookup exactly
                        # like upstream's _AppendTerms does

                        if getattr( listbox, '_has_async_text_info', False ):

                            listbox._StartAsyncTextInfoLookup( tag_to_term[ tag ] )

                    except Exception:

                        continue

        return tag_to_term

    def _GetCurrentTags( self ):
        """The set of tags that currently belong in the list, mirroring
        upstream _UpdateTerms' nonzero-count computation; None when the
        listbox has no counters (fall back to the visible terms)."""

        listbox = self._listbox

        jobs = (
            ( '_show_current', '_current_tags_to_count' ),
            ( '_show_deleted', '_deleted_tags_to_count' ),
            ( '_show_pending', '_pending_tags_to_count' ),
            ( '_show_petitioned', '_petitioned_tags_to_count' ),
        )

        any_counter = False

        current_tags = set()

        for ( show_name, counter_name ) in jobs:

            counter = getattr( listbox, counter_name, None )

            if not isinstance( counter, dict ):

                continue

            any_counter = True

            if not getattr( listbox, show_name, False ):

                continue

            current_tags.update( tag for ( tag, count ) in counter.items() if count > 0 )

        if not any_counter:

            return None

        return current_tags

    def _EmitNodes( self, nodes, depth: int, out: list, tag_to_term: dict, tag_depths: dict, live_paths: set, show_counts: bool ) -> None:
        """Depth-first emission of the visible rows."""

        for node in nodes:

            if node.tag is not None:

                # a real tag hangs on this node: its own term, in place;
                # children (rare: an unnamespaced tag that is also a
                # namespace) always stay visible under it

                term = tag_to_term.get( node.tag )

                if term is None:

                    continue

                tag_depths[ node.tag ] = depth

                out.append( term )

                if node.children:

                    self._EmitNodes( node.children, depth + 1, out, tag_to_term, tag_depths, live_paths, show_counts )

            else:

                # a grouping row: one namespace segment

                term = self._namespace_terms.get( node.path )

                if term is None:

                    term = HXNamespaceListTerm( node.path, node.label )

                    # a fresh branch opens the way you last left this
                    # namespace (per place, remembered between
                    # sessions), else per the start-collapsed option;
                    # a live term keeps its current state

                    term.expanded = _GetExpandedState( self._location_key, node.path )

                    self._namespace_terms[ node.path ] = term

                term.depth = depth
                term.child_count = len( node.children )
                term.show_counts = show_counts

                ( current, pending, petitioned, deleted, descendant_tags ) = self._SumBranch( node, tag_to_term )

                term.current_count = current
                term.pending_count = pending
                term.petitioned_count = petitioned
                term.deleted_count = deleted

                if term.expanded:

                    term._descendant_tags = None

                else:

                    term._descendant_tags = sorted( descendant_tags )

                live_paths.add( node.path )

                out.append( term )

                if term.expanded and node.children:

                    self._EmitNodes( node.children, depth + 1, out, tag_to_term, tag_depths, live_paths, show_counts )

    def _SumBranch( self, node, tag_to_term: dict ) -> tuple:
        """( current, pending, petitioned, deleted, tags ) of the whole
        branch under (and on) a node, from the real terms' counts."""

        current = 0
        pending = 0
        petitioned = 0
        deleted = 0

        tags = set()

        for tag in node.IterTags():

            tags.add( tag )

            term = tag_to_term.get( tag )

            if term is None:

                continue

            current += int( getattr( term, '_current_count', 0 ) or 0 )
            pending += int( getattr( term, '_pending_count', 0 ) or 0 )
            petitioned += int( getattr( term, '_petitioned_count', 0 ) or 0 )
            deleted += int( getattr( term, '_deleted_count', 0 ) or 0 )

        return ( current, pending, petitioned, deleted, tags )

    def _PruneSelection( self ) -> None:
        """Drop selected terms that are not in the current layout."""

        listbox = self._listbox

        try:

            alive = listbox._terms_to_logical_indices

            listbox._selected_terms = { term for term in listbox._selected_terms if term in alive }

        except Exception:

            pass

    # --- painting / input ---

    def StripNamespaceFromRowTexts( self, term, rows ) -> None:
        """Drop the redundant ``ns:`` prefix from a leaf row's own text.

        In tree mode the namespace is the grouping row above the leaf,
        so the painted leaf shows the bare subtag. The patched _Redraw
        funnels its freshly built ``rows`` (lists of
        ``[ text, ( r, g, b ) ]``) through here before painting; the
        media viewer's background copy applies the same strip.

        Only the leaf's OWN text (first text of its first row) changes:
        sibling-connector texts, ideal-tag texts, parent rows and count
        suffixes inside the text are left alone, and so are grouping
        rows, root-level leaves and every flat-mode list.
        """

        try:

            if not self._had_tree_layout:

                return

            if isinstance( term, HXNamespaceListTerm ):

                return

            tag = term.GetTag()

            if not isinstance( tag, str ) or ':' not in tag:

                return

            if not self._tag_depths.get( tag ):

                return # root leaf or unknown: nothing above to repeat

            ( namespace, subtag ) = tag.split( ':', 1 )

            if not namespace or not subtag:

                return

            first_row = rows[ 0 ] if rows else None

            if not first_row:

                return

            ( text, colour ) = first_row[ 0 ]

            # the rendered prefix is namespace + the client's namespace
            # connector (usually ':'); when the client hides namespaces
            # the text already starts with the subtag and nothing matches

            prefixes = [ f'{namespace}:' ]

            connector = self._GetNamespaceConnector()

            if connector and connector != ':':

                prefixes.append( f'{namespace}{connector}' )

            for prefix in prefixes:

                if isinstance( text, str ) and text.startswith( prefix ):

                    first_row[ 0 ] = ( text[ len( prefix ) : ], colour )

                    return

        except Exception:

            traceback.print_exc()

    def _GetNamespaceConnector( self ) -> str:
        """The client's namespace connector string (':' when unknown)."""

        try:

            from hydrus.client import ClientGlobals as CG

            return CG.client_controller.new_options.GetString( 'namespace_connector' )

        except Exception:

            return ':'

    def GetIndentPixels( self, term ) -> int:
        """The patched _Redraw asks this for every visible row."""

        try:

            if isinstance( term, HXNamespaceListTerm ):

                depth = term.depth

            else:

                depth = self._tag_depths.get( term.GetTag(), 0 )

            if not depth:

                return 0

            return depth * self._GetIndentStep()

        except Exception:

            return 0

    def _GetIndentStep( self ) -> int:

        if self._indent_step_pixels is None:

            chars = GetIndentStepChars()

            if chars <= 0:

                # a zero indent setting means flat-left rows

                self._indent_step_pixels = 0

            else:

                try:

                    metrics = self._listbox.fontMetrics()

                    self._indent_step_pixels = metrics.horizontalAdvance( 'n' * chars )

                except Exception:

                    self._indent_step_pixels = chars * 8

            if not self._indent_step_pixels:

                self._indent_step_pixels = chars * 8 if chars > 0 else 0

        return self._indent_step_pixels

    def HandleClick( self, event ) -> bool:
        """A left click on a grouping row toggles expand/collapse.

        Returns True when the click was consumed (upstream then skips
        its selection logic); any other click falls through untouched.
        """

        try:

            if GetDisplayMode( self._location_key ) != MODE_TREE:

                return False

            try:

                if int( event.button() ) != _QT_LEFT_BUTTON:

                    return False

            except Exception:

                return False

            listbox = self._listbox

            positional_index = listbox._GetPositionalIndexUnderMouse( event )

            if positional_index < 0 or positional_index >= listbox._total_positional_rows:

                return False

            ( logical_index, hit_positional_index ) = listbox._GetLogicalIndicesFromPositionalIndex( positional_index )

            if logical_index is None:

                return False

            term = listbox._GetTermFromLogicalIndex( logical_index )

            if not isinstance( term, HXNamespaceListTerm ):

                return False

            if term.child_count == 0:

                return False

            term.expanded = not term.expanded

            # the toggle is remembered for this namespace path (per
            # place), so the next dialog / session opens it the way
            # you left it

            _RememberExpandedState( self._location_key, term.path, term.expanded )

            self.Rebuild()

            listbox._SetVirtualSize()
            listbox.widget().update()

            return True

        except Exception:

            traceback.print_exc()

            return False

    # --- expand / collapse all (the tag-list context menu) ---

    def ExpandAll( self ) -> None:

        self._SetAllExpanded( True )


    def CollapseAll( self ) -> None:

        self._SetAllExpanded( False )


    def _SetAllExpanded( self, expanded: bool ) -> None:

        try:

            paths = []

            for term in self._namespace_terms.values():

                term.expanded = expanded

                paths.append( term.path )

            for path in paths:

                _RememberExpandedState( self._location_key, path, expanded )

            self.Rebuild()

            self._listbox._SetVirtualSize()

            self._listbox.widget().update()

        except Exception:

            traceback.print_exc()

    # --- settings changes ---

    def RefreshAfterSettingsChange( self ) -> None:
        """The flat/tree mode (or the indent width) of this list's place
        may have changed."""

        try:

            # the indent width may have changed: recompute the pixel
            # step from the setting on the next pass

            self._indent_step_pixels = None

            mode = GetDisplayMode( self._location_key )

            if mode == MODE_FLAT and not self._had_tree_layout:

                return

            self.Rebuild()

            if mode == MODE_FLAT:

                # _Rebuild's flat path restored the terms and re-sorted;
                # tell the widget its geometry changed

                self._listbox._SetVirtualSize()

            self._listbox.widget().update()

        except Exception:

            traceback.print_exc()


# --- the media viewer's background copy of the tags (0.7.0) ---

def DrawBackgroundTreeTags( canvas, painter ) -> bool:
    """Paint the tags hover window's list into the canvas background, tree and all.

    Before the hover window pops in, the media viewer canvas draws a
    flat copy of the file's tags in its top-left corner
    (``ClientGUICanvas._DrawTags``, the 'draw tags hover in the
    background' option, on by default). When the media viewer tag list
    is the namespace tree, that flat copy lied; the patched _DrawTags
    funnels through here instead.

    The drawing mirrors the hover window exactly -- same listbox, same
    rows (``_GetRowsOfTextsAndColours``, so colours, sibling / parent
    decorations and (+) / (-) markers all match), same depth indents,
    same bare-subtag leaves.

    Returns True when the tree was painted (the caller then skips its
    native flat drawing), False when the media viewer list is flat (or
    anything is missing), falling back to the vanilla painting.
    """

    try:

        if GetDisplayMode( LOCATION_MEDIA_VIEWER ) != MODE_TREE:

            return False

        hover = getattr( canvas, '_tags_hover', None )

        listbox = getattr( hover, '_tags', None )

        if listbox is None:

            return False

        controller = GetController( listbox )

        if controller is None:

            return False

        from qtpy import QtGui as QG

        from hydrus.client.gui import ClientGUIFunctions

        painter.save()

        try:

            painter.setFont( hover.GetListBoxFont() )

            text_height = painter.fontMetrics().height()

            try:

                frame_padding = canvas._right_notes_hover.frameWidth()

            except Exception:

                frame_padding = 2

            x = frame_padding + 5
            current_y = frame_padding + 3

            for term in list( listbox._ordered_terms ):

                rows_of_texts_and_colours = listbox._GetRowsOfTextsAndColours( term )

                controller.StripNamespaceFromRowTexts( term, rows_of_texts_and_colours )

                indent = controller.GetIndentPixels( term )

                for texts_and_colours in rows_of_texts_and_colours:

                    for ( text, ( r, g, b ) ) in texts_and_colours:

                        painter.setPen( QG.QPen( QG.QColor( r, g, b ) ) )

                        ( text_size, text ) = ClientGUIFunctions.GetTextSizeFromPainter( painter, text )

                        ClientGUIFunctions.DrawText( painter, x + indent, current_y, text )

                    current_y += text_height

        finally:

            painter.restore()

        return True

    except Exception:

        traceback.print_exc()

        return False
