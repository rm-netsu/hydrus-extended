# Hydrus Extended — WTFPL

"""Where a TagWiki ``[[tag]]`` link opens (0.7.0).

The page viewer keeps a back / forward history, and by default a link
click navigates IN THE SAME WINDOW (the e621 behaviour); the context
menu on a link always offers the other choice. Which of the two a
plain click does is a setting -- it lives in the extended options
dialog (tagwiki section), stored like every other ui setting through
``HXUISettings``.

Pure module (no Qt, no hydrus imports) so the tests can exercise it
directly.
"""

from hx.ui import HXUISettings

NAV_SAME_WINDOW = 'same_window'
NAV_NEW_WINDOW = 'new_window'

SETTING_KEY = 'tagwiki_link_navigation_v1'

NAV_LABELS = {
    NAV_SAME_WINDOW: 'in this window',
    NAV_NEW_WINDOW: 'in a new window',
}


def GetLinkNavigation() -> str:
    """The default click behaviour for ``[[tag]]`` links in the page
    viewer ('same_window' unless configured otherwise)."""

    try:

        value = HXUISettings.GetUISetting( SETTING_KEY, NAV_SAME_WINDOW )

        if value in ( NAV_SAME_WINDOW, NAV_NEW_WINDOW ):

            return value

    except Exception:

        pass

    return NAV_SAME_WINDOW


def SetLinkNavigation( mode: str ) -> None:
    """Persist the default click behaviour."""

    if mode not in ( NAV_SAME_WINDOW, NAV_NEW_WINDOW ):

        raise ValueError( f'unknown tagwiki link navigation mode: {mode!r}' )

    HXUISettings.SetUISetting( SETTING_KEY, mode )
