# Hydrus Extended — WTFPL

"""The exact entry points called by the upstream hook patches.

Every hook is defensive: a failure inside Hydrus Extended must never
break the vanilla client, so each call is wrapped and only prints a
traceback.

This module (and `hx/__init__`) must stay importable with nothing but
the stdlib -- no hydrus or Qt imports at module scope.
"""

import traceback


def _SafeCall( description, func, *args, **kwargs ):

    try:

        return func( *args, **kwargs )

    except Exception:

        print( f'Hydrus Extended: error in {description}: see traceback below' )

        traceback.print_exc()

        return None


def ControllerModelInitialised( controller ) -> None:

    """Patch hook: end of ClientController.InitModel -- db is up, db_dir known."""

    from hx import HXBootstrap

    _SafeCall( 'controller model init', HXBootstrap.StartManager, controller )


def ControllerShutdownBeginning( controller ) -> None:

    """Patch hook: start of ClientController.ShutdownModel."""

    from hx import HXBootstrap

    _SafeCall( 'controller shutdown', HXBootstrap.ShutdownManager )


def MainFrameInitialised( frame ) -> None:

    """Patch hook: FrameGUI just built its menubar."""

    def work():

        from hx.ui import HXUIActions

        HXUIActions.MainFrameReady( frame )

    _SafeCall( 'main frame init', work )


def InitialiseMenubarExtended( frame ) -> None:

    """Patch hook: the 'extended' menubar menu wants building."""

    def work():

        from hx.ui import HXUIActions

        HXUIActions.BuildMenubarMenu( frame )

    _SafeCall( 'extended menubar', work )


def LaunchManageKVMetaDialog( win, medias ) -> None:

    """Patch hook: media 'manage' menus -- edit kvmeta for the selection."""

    def work():

        from hx.ui import HXUIActions

        HXUIActions.LaunchManageKVMetaDialog( win, medias )

    _SafeCall( 'manage kvmeta dialog', work )


# --- hx.tagwiki: tag context menus ---

def AddTagWikiMenuItems( listbox, menu, tag ) -> None:

    """Patch hook (ClientGUIListBoxes.ListBoxTags.ShowMenuFromSignal):
    add the tagwiki entry for the single selected tag to a tag listbox
    context menu. Runs on the gui thread while the menu is being built,
    so it must stay cheap and must never raise.
    """

    def work():

        from hx.ui import HXUIActions

        HXUIActions.AddTagWikiMenuItems( listbox, menu, tag )

    _SafeCall( 'tagwiki tag menu', work )


# --- hx: tag parents tree editor ---

def ManageTagParents( win, tags = None ) -> bool:
    """Patch hook (ClientGUI._ManageTagParents and the tag listbox
    'parent' menu command): open the tree editor instead of the built-in
    two-column dialog.

    Returns True when the tree editor ran; False (any failure) tells the
    caller to fall back to the vanilla dialog, so the menu entry always
    works.
    """

    def work():

        from hx.ui import HXUIActions

        HXUIActions.LaunchManageTagParentsTree( win, tags = tags )

        return True

    result = _SafeCall( 'manage tag parents tree editor', work )

    return result is True


# --- hx.kvmeta: search predicates ---

def IsKVMetaPredicateText( text ) -> bool:

    """Patch hook (ClientSearchAutocomplete): could this search text be
    an `hx.kvmeta:` predicate? Must stay cheap -- it runs on keystrokes.
    """

    from hx.services.kvmeta import KVSearch

    return KVSearch.IsPredicateText( text )


def IsKVMetaSearchPredicate( predicate ) -> bool:

    """Patch hook (ClientGUISearch.FilterAndConvertLabelPredicates,
    ClientGUIListBoxesData.ListBoxItemPredicate.GetSearchPredicates):
    is this hydrus Predicate one of ours?

    hx.kvmeta: predicates ride as PREDICATE_TYPE_LABEL (that is how they
    survive serialisation), and both of those upstream funnels DROP
    label predicates -- which made every kvmeta predicate vanish the
    moment it was clicked in the autocomplete / opened in a new page.
    Only a fully-valid kvmeta text counts: the plain 'character tags
    (5)'-style summary labels stay dropped.
    """

    try:

        value = predicate.GetValue()

        if not isinstance( value, str ) or predicate.GetType() != _GetLabelPredicateType():

            return False

        from hx.services.kvmeta import KVSearch

        return KVSearch.IsPredicateText( value ) and KVSearch.ParsePredicateText( value ) is not None

    except Exception:

        return False


def _GetLabelPredicateType():

    from hydrus.client.search import ClientSearchPredicate

    return ClientSearchPredicate.PREDICATE_TYPE_LABEL


def ParseKVMetaPredicateString( text ):

    """Patch hook (ClientSearchParseSystemPredicates): parse one search
    string into an `hx.kvmeta:` predicate.

    Returns a label-type hydrus Predicate (they survive serialisation,
    render as their own text and flow through FileSearchContext), or
    None when the text is not / not yet a valid kvmeta predicate.
    """

    from hx.services.kvmeta import KVSearch

    try:

        spec = KVSearch.ParsePredicateText( text )

        if spec is None:

            return None

        from hydrus.client.search import ClientSearchPredicate

        return ClientSearchPredicate.Predicate(
            ClientSearchPredicate.PREDICATE_TYPE_LABEL,
            spec.ToCanonicalText(),
            spec.inclusive
        )

    except Exception:

        return None


def FilterHashIdsByKVMeta( db_module, file_search_context, query_hash_ids ):

    """Patch hook (ClientDBFilesQuery.GetHashIdsFromQuery): apply every
    `hx.kvmeta:` predicate in the search context to the running query.

    `db_module` is the ClientDBFilesQuery instance (hash lookup helpers);
    `query_hash_ids` is the set of hash ids matched so far, which must
    already be populated (the hook sits after the file-info rounds).
    Returns the filtered set, or the input unchanged when there is
    nothing to do / anything goes wrong (never breaks the search).
    """

    def work( query_hash_ids ):

        from hx.services.kvmeta import KVSearch

        specs = []

        for predicate in file_search_context.GetPredicates():

            value = predicate.GetValue()

            if not KVSearch.IsPredicateText( value ):

                continue

            spec = KVSearch.ParsePredicateText( value )

            if spec is not None:

                specs.append( spec )

        if not specs:

            return query_hash_ids

        from hx import HXBootstrap

        kvmeta = HXBootstrap.GetKVMeta()

        if kvmeta is None or not kvmeta.IsInitialised():

            print( 'Hydrus Extended: kvmeta service is not running; hx.kvmeta: predicates were skipped' )

            return query_hash_ids

        for spec in specs:

            hashes = KVSearch.ResolveSpecHashes( spec, kvmeta.FindHashes )

            # only hashes the main db still knows about; HasHash never
            # inserts, so orphaned kvmeta rows cannot pollute the db

            known_hashes = [ hash_bytes for hash_bytes in hashes if db_module.modules_hashes.HasHash( hash_bytes ) ]

            hash_ids = db_module.modules_hashes_local_cache.GetHashIds( known_hashes )

            if spec.inclusive:

                if query_hash_ids is None:

                    query_hash_ids = set( hash_ids )

                else:

                    query_hash_ids.intersection_update( hash_ids )

            else:

                if query_hash_ids is not None:

                    query_hash_ids.difference_update( hash_ids )

        return query_hash_ids

    result = _SafeCall( 'kvmeta search filter', work, query_hash_ids )

    if result is None:

        # never hand None back to the query pipeline

        return query_hash_ids

    return result


def TestKVMetaPredicateOnMediaResult( predicate, media_result ):

    """Patch hook (ClientSearchPredicate.TestMediaResult): test one media
    result against an `hx.kvmeta:` label predicate.

    Returns True / False for kvmeta predicates, None for anything else
    (the caller then raises NotImplementedError as before).
    """

    from hx.services.kvmeta import KVSearch

    value = predicate.GetValue()

    if not KVSearch.IsPredicateText( value ):

        return None

    spec = KVSearch.ParsePredicateText( value )

    if spec is None:

        return None

    from hx import HXBootstrap

    kvmeta = HXBootstrap.GetKVMeta()

    if kvmeta is None or not kvmeta.IsInitialised():

        return None

    stored_values = kvmeta.GetAllForHash( media_result.GetHash() )

    inclusive_result = spec.key in stored_values and spec.TestStoredValue( stored_values[ spec.key ] )

    if spec.inclusive:

        return inclusive_result

    else:

        return not inclusive_result


def GetKVMetaFileSystemPredicates() -> list:

    """Patch hook (ClientDB._GetFileSystemPredicates): suggest existing
    kvmeta keys (as `hx.kvmeta:<key>` predicates) in the empty-input
    autocomplete list.
    """

    def work():

        from hydrus.client.search import ClientSearchPredicate

        from hx import HXBootstrap
        from hx.services.kvmeta import KVSearch

        kvmeta = HXBootstrap.GetKVMeta()

        if kvmeta is None or not kvmeta.IsInitialised():

            return []

        try:

            key_stats = kvmeta.GetKeyStats()

        except Exception:

            return []

        key_stats = sorted( key_stats, key = lambda stats: ( - stats.file_count, stats.key ) )

        predicates = []

        for stats in key_stats[ : 12 ]:

            spec = KVSearch.KVMetaSearchSpec( stats.key, KVSearch.OPERATOR_EXISTS, None, True )

            predicates.append(
                ClientSearchPredicate.Predicate(
                    ClientSearchPredicate.PREDICATE_TYPE_LABEL,
                    spec.ToCanonicalText(),
                    True
                )
            )

        return predicates

    return _SafeCall( 'kvmeta autocomplete suggestions', work ) or []


# --- hx: file tag list namespace trees (0.7.0) ---

def SetTagsListBoxTreeLocation( listbox, location_key: str ) -> None:
    """Patch hook (the three file tag list construction sites: the
    search page sidebars, the manage tags dialog, the media viewer tags
    hover): give the fresh listbox its tree controller.

    ``location_key`` is one of HXTagListTrees.LOCATION_LABELS
    ('search_page' / 'manage_tags' / 'media_viewer'); the flat/tree mode
    itself is read from the settings on every layout, so the attach is
    static and the mode can flip any time.
    """

    def work():

        from hx.ui import HXTagListTrees

        HXTagListTrees.AttachToListBox( listbox, location_key )

    _SafeCall( 'tag list tree attach', work )


def _GetTreeController( listbox ):
    """The tree controller of a listbox, or None. Hot-path helper: no
    hx.ui import, no traceback spam -- the paint / data-change hooks
    run on every listbox, controller or not."""

    try:

        return getattr( listbox, '_hx_tree_controller', None )

    except Exception:

        return None


def ListBoxDataChanging( listbox ) -> None:
    """Patch hook (ListBox._DataHasChanged, start): re-derive the tree
    layout before the widget computes its geometry from the (now
    interleaved) terms. No-op for every listbox without a controller.
    """

    controller = _GetTreeController( listbox )

    if controller is None:

        return

    try:

        controller.Rebuild()

    except Exception:

        traceback.print_exc()


def ListBoxTagsSorted( listbox ) -> None:
    """Patch hook (ListBoxTagsMedia._Sort, end): upstream sorts the flat
    term list, which scrambles the tree -- re-apply the layout (and for
    lists that left tree mode, the flat path restores the native sort).
    """

    controller = _GetTreeController( listbox )

    if controller is None:

        return

    try:

        controller.Rebuild()

    except Exception:

        traceback.print_exc()


def GetListBoxRowIndentPixels( listbox, term ) -> int:
    """Patch hook (ListBox._Redraw): the x indent of one visible row in
    tree mode. Must stay cheap and never raise -- it runs per painted
    row; 0 for flat lists and root rows.
    """

    controller = _GetTreeController( listbox )

    if controller is None:

        return 0

    try:

        return controller.GetIndentPixels( term )

    except Exception:

        return 0


def HandleListBoxClick( listbox, event ) -> bool:
    """Patch hook (ListBox._HandleClick, start): a left click on a
    namespace grouping row toggles expand / collapse. Returns True when
    the click was consumed (upstream then skips its selection logic).
    """

    controller = _GetTreeController( listbox )

    if controller is None:

        return False

    try:

        return controller.HandleClick( event ) is True

    except Exception:

        traceback.print_exc()

        return False


def GetListBoxTermCount( listbox ):
    """Patch hook (ListBox.GetNumTerms): how many real terms the list
    holds -- namespace grouping rows are not tags, and collapsed
    branches still count. Returns None for every listbox without a
    tree controller (the caller then uses its own len())."""

    controller = _GetTreeController( listbox )

    if controller is None:

        return None

    try:

        return controller.GetRealTermCount()

    except Exception:

        traceback.print_exc()

        return None


def AddTagTreeMenuItems( listbox, menu ) -> None:
    """Patch hook (ListBoxTags.ShowMenuFromSignal, just before the menu
    pops): 'expand all' / 'collapse all' commands when this listbox is
    currently a namespace tree."""

    controller = _GetTreeController( listbox )

    if controller is None:

        return

    def work():

        from hx.ui import HXUIActions

        HXUIActions.AddTagTreeMenuItems( listbox, menu, controller )

    _SafeCall( 'tag tree menu', work )


def AdjustListBoxRowTexts( listbox, term, rows ) -> None:
    """Patch hook (ListBox._Redraw, right after _GetRowsOfTextsAndColours):
    in namespace-tree mode the namespace is already the grouping row
    above a leaf, so the leaf's own text drops its redundant 'ns:'
    prefix. Mutates `rows` in place; no-op for flat lists.
    """

    controller = _GetTreeController( listbox )

    if controller is None:

        return

    try:

        controller.StripNamespaceFromRowTexts( term, rows )

    except Exception:

        traceback.print_exc()


def DrawTagsHoverBackground( canvas, painter ) -> bool:
    """Patch hook (ClientGUICanvas._DrawTags, start): the canvas draws a
    flat copy of the file's tags in its background before the tags hover
    window pops in -- when the media viewer tag list is the namespace
    tree, paint the tree instead (same rows, indents and bare-subtag
    leaves the hover window shows).

    Returns True when the tree was painted (the caller skips its flat
    drawing); False falls back to the vanilla painting.
    """

    def work():

        from hx.ui import HXTagListTrees

        return HXTagListTrees.DrawBackgroundTreeTags( canvas, painter )

    result = _SafeCall( 'background tag tree drawing', work )

    return result is True


def DrawThumbnailKVMetaIcons( painter, media, width, thumbnail_border, current_y, icon_size, draw_background, background_colour ) -> int:
    """Patch hook (ClientGUIMediaResultsPanelThumbnails, after the rating
    rows): draw the matched kvmeta icon-rule row in the top-right corner
    and return the y the next overlay row should start at. Any failure
    inside the extension leaves `current_y` (and the thumbnail) alone.
    """

    def work():

        from hx.ui import HXKVMetaIcons

        return HXKVMetaIcons.DrawThumbnailIcons( painter, media, width, thumbnail_border, current_y, icon_size, draw_background, background_colour )

    result = _SafeCall( 'thumbnail kvmeta icons', work )

    if isinstance( result, int ) and result >= current_y:

        return result

    return current_y
