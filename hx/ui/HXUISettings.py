# Hydrus Extended — WTFPL

"""Persistence of UI element sizes and small UI state.

Two storage layers:

* dialog geometry (size / position) goes through hydrus' own frame-key
  system -- `EnsureFrameLocationRegistered` seeds a 'remember size and
  position' entry for an hx dialog key once per session so
  `DialogThatResizes` never prints 'Could not find ... in the frame
  locations options!' and always remembers the size the user leaves;
* everything else (view modes, splitter sizes, column widths, last
  tabs) is one JSON blob under the `ui_settings_v1` global flag in the
  hx framework db. Reads are sync and cheap; writes happen when a
  dialog closes, never per keystroke.

Every call is guarded: a storage problem must never break a dialog.
"""

import traceback

from hx import HXBootstrap

UI_SETTINGS_FLAG = 'ui_settings_v1'

# what hydrus' NewOptions.GetFrameLocation hands back for an unknown
# frame key (and what SaveTLWSizeAndPosition then writes back if the
# dialog was resized): 'remember nothing'
_FRAME_LOCATION_FALLBACK = ( False, False, None, None, ( -1, -1 ), 'topleft', False, False )

_frame_locations_seeded = set()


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


def _ReadAll() -> dict:
    """The whole settings dict from the framework db."""

    try:

        manager = HXBootstrap.GetManager()

        if manager is None:

            return {}

        import json

        raw = manager.ReadGlobalFlag( UI_SETTINGS_FLAG )

        if raw is None:

            return {}

        data = json.loads( raw )

        return data if isinstance( data, dict ) else {}

    except Exception:

        traceback.print_exc()

        return {}


def _WriteAll( data: dict ) -> None:
    """Store the whole settings dict (called when a dialog closes)."""

    try:

        manager = HXBootstrap.GetManager()

        if manager is None:

            return

        import json

        manager.WriteGlobalFlag( UI_SETTINGS_FLAG, json.dumps( data ) )

    except Exception:

        traceback.print_exc()


def GetUISetting( key: str, default = None ):
    """One named setting (any JSON type)."""

    data = _ReadAll()

    return data.get( key, default )


def SetUISetting( key: str, value ) -> None:
    """Set one named setting; the whole blob is rewritten."""

    data = _ReadAll()

    data[ key ] = value

    _WriteAll( data )


def UpdateUISettings( updates: dict ) -> None:
    """Set several named settings in one write (dialog close time)."""

    if not updates:

        return

    data = _ReadAll()

    data.update( updates )

    _WriteAll( data )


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
