# Hydrus Extended — WTFPL

"""Persistence of UI state: settings, sizes and small layout memories.

Two storage layers:

* dialog geometry (size / position) goes through hydrus' own frame-key
  system -- `EnsureFrameLocationRegistered` seeds a 'remember size and
  position' entry for an hx dialog key once per session so
  `DialogThatResizes` never prints 'Could not find ... in the frame
  locations options!' and always remembers the size the user leaves;

* every other setting (view modes, splitter sizes, column widths, last
  tabs, collapsed tree branches) lives in the framework db's
  ``hx_ui_settings`` table, one row per key (0.8.0 -- 0.7.0 kept one
  JSON blob and rewrote it whole on every change). Reads go through an
  in-process cache (a sync db read only on the first miss); writes
  update the cache immediately and queue one tiny asynchronous
  upsert per changed keys -- the single db worker thread serialises
  them, so nothing is lost, and `FlushUISettings` at shutdown pushes
  anything still pending out synchronously.

Without a manager (unit tests, the CLI) everything falls back to an
in-memory store: reads answer defaults, writes stay in the process.

Every call is guarded: a storage problem must never break a dialog.
"""

import json
import traceback

from hx import HXBootstrap

UI_SETTINGS_FLAG = 'ui_settings_v1' # the 0.7.0 blob, migrated away on boot

# what hydrus' NewOptions.GetFrameLocation hands back for an unknown
# frame key (and what SaveTLWSizeAndPosition then writes back if the
# dialog was resized): 'remember nothing'

_FRAME_LOCATION_FALLBACK = ( False, False, None, None, ( -1, -1 ), 'topleft', False, False )

_frame_locations_seeded = set()

# --- the cached row store ---

_MISSING = object()

# key -> decoded value (the cache), key -> value (the no-manager
# in-memory fallback store)

_cache: dict = {}
_memory_store: dict = {}


def _GetManager():

    try:

        return HXBootstrap.GetManager()

    except Exception:

        return None


def GetUISetting( key: str, default = None ):
    """One named setting (any JSON type)."""

    try:

        if key in _cache:

            value = _cache[ key ]

        else:

            manager = _GetManager()

            raw = None

            if manager is not None:

                raw = manager.ReadUISetting( key )

            elif key in _memory_store:

                raw = _memory_store[ key ]

            if raw is None:

                return default

            value = json.loads( raw ) if isinstance( raw, str ) else raw

            _cache[ key ] = value

        return default if value is None else value

    except Exception:

        traceback.print_exc()

        return default


def SetUISetting( key: str, value ) -> None:
    """Set one named setting (cached now, on disk asynchronously)."""

    UpdateUISettings( { key : value } )


def UpdateUISettings( updates: dict ) -> None:
    """Set several named settings in one write job."""

    if not updates:

        return

    try:

        key_to_json = {}

        for ( key, value ) in updates.items():

            key_to_json[ key ] = json.dumps( value )

            _cache[ key ] = value

        manager = _GetManager()

        if manager is not None:

            manager.WriteUISettings( key_to_json )

        else:

            _memory_store.update( key_to_json )

    except Exception:

        traceback.print_exc()


def FlushUISettings() -> None:
    """Push anything still pending to disk synchronously.

    The manager calls this at shutdown. Because every UpdateUISettings
    already queued its own write job, this is belt-and-braces -- but a
    queued-job failure must not eat a setting, so the cache is re-read
    and re-submitted once, blocking.
    """

    try:

        if not _cache:

            return

        manager = _GetManager()

        if manager is None:

            return

        key_to_json = {
            key : json.dumps( value )
            for ( key, value ) in _cache.items()
        }

        manager.WriteUISettingsSync( key_to_json )

    except Exception:

        traceback.print_exc()


def ResetForTests() -> None:
    """Empty the cache and the memory fallback store (tests use this)."""

    _cache.clear()

    _memory_store.clear()


# --- frame locations (dialog geometry, unchanged since 0.5.x) ---


def EnsureFrameLocationRegistered( frame_key: str ) -> None:
    """Give an hx dialog key a frame location in new_options.

    Upstream only registers its own frame keys: every unknown key makes
    hydrus print 'Could not find ... in the frame locations options!'
    when the dialog is built. All hx dialogs should funnel through here,
    so seed a sane default -- once per key and session, and only while
    the entry is missing or is still the untouched 'remember nothing'
    fallback.
    """

    try:

        if frame_key in _frame_locations_seeded:

            return

        from hydrus.client import ClientGlobals as CG

        new_options = CG.client_controller.new_options

        for ( key, frame_location ) in new_options.GetFrameLocations():

            if key == frame_key and frame_location != _FRAME_LOCATION_FALLBACK:

                return

        # remember size, remember position, last size, last position, default gravity, default position, maximised, fullscreen
        new_options.SetFrameLocation( frame_key, True, True, None, None, ( -1, -1 ), 'topleft', False, False )

        _frame_locations_seeded.add( frame_key )

    except Exception:

        pass # frame-location bookkeeping must never break a dialog


# --- splitter sizes (QSplitter) ---


def GetSplitterSizes( key: str, count: int, default: list | None = None ) -> list | None:
    """Stored splitter sizes for a key, checked against `count` panels."""

    sizes = GetUISetting( key )

    if not isinstance( sizes, list ):

        return default

    sizes = [ int( s ) for s in sizes if isinstance( s, ( int, float ) ) ]

    if len( sizes ) != count or any( s < 8 for s in sizes ):

        return default

    return sizes


def RestoreSplitter( splitter, key: str, default: list | None = None ) -> None:
    """Push stored sizes into a QSplitter if we have any."""

    try:

        count = splitter.count()

        if count < 2:

            return

        sizes = GetSplitterSizes( key, count, default )

        if sizes is not None:

            splitter.setSizes( sizes )

    except Exception:

        pass


def SaveSplitter( splitter, key: str, updates: dict ) -> None:
    """Read a QSplitter's current sizes into an updates dict."""

    try:

        sizes = [ int( s ) for s in splitter.sizes() ]

        if len( sizes ) >= 2 and all( s >= 8 for s in sizes ):

            updates[ key ] = sizes

    except Exception:

        pass


# --- column widths (QTreeWidget / QTableWidget, 0.8.0) ---


def RestoreColumnWidths( view, key: str, minimum_width: int = 24 ) -> None:
    """Push stored column widths into a QHeaderView-equipped view."""

    try:

        widths = GetUISetting( key )

        if not isinstance( widths, list ):

            return

        header = view.header()

        for ( column, width ) in enumerate( widths ):

            if isinstance( width, ( int, float ) ) and column < header.count():

                header.resizeSection( column, max( minimum_width, int( width ) ) )

    except Exception:

        pass


def SaveColumnWidths( view, key: str, updates: dict ) -> None:
    """Read a view's current column widths into an updates dict."""

    try:

        header = view.header()

        widths = [ int( header.sectionSize( column ) ) for column in range( header.count() ) ]

        if widths and all( w > 0 for w in widths ):

            updates[ key ] = widths

    except Exception:

        pass
