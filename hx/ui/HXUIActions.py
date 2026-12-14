# Hydrus Extended — WTFPL

"""Gui entry points for Hydrus Extended.

Called from HXHooks (upstream patches) and from the 'extended' menubar
menu. Everything here runs on the qt gui thread.
"""

from qtpy import QtGui as QG
from qtpy import QtWidgets as QW

from hydrus.core import HydrusConstants as HC
from hydrus.client import ClientConstants as CC
from hydrus.client import ClientGlobals as CG
from hydrus.client.gui import ClientGUIDialogsMessage
from hydrus.client.gui import ClientGUIDialogsQuick
from hydrus.client.gui import ClientGUIMenus
from hydrus.client.gui import ClientGUITopLevelWindowsPanels
from hydrus.client.gui import QtPorting as QP

from hx import HX_VERSION
from hx import HXBootstrap
from hx.ui import HXTexts


def _GetManager():

    return HXBootstrap.GetManager()


def _GetKVMetaOrShowError( win ):

    manager = _GetManager()

    if manager is None:

        ClientGUIDialogsMessage.ShowWarning( win, 'Hydrus Extended is not running (the manager did not start this session). See the log for details.' )

        return None

    kvmeta = manager.GetKVMeta()

    if kvmeta is None:

        error = manager.GetServiceErrors().get( 'kvmeta', 'unknown error' )

        ClientGUIDialogsMessage.ShowWarning( win, f'The kvmeta service is not available this session: {error}' )

        return None

    return kvmeta


def _GetTagWikiOrShowError( win ):

    manager = _GetManager()

    if manager is None:

        ClientGUIDialogsMessage.ShowWarning( win, 'Hydrus Extended is not running (the manager did not start this session). See the log for details.' )

        return None

    tagwiki = manager.GetTagWiki()

    if tagwiki is None:

        error = manager.GetServiceErrors().get( 'tagwiki', 'unknown error' )

        ClientGUIDialogsMessage.ShowWarning( win, f'The tagwiki service is not available this session: {error}' )

        return None

    return tagwiki


# --- menubar / frame integration ---

def BuildMenubarMenu( frame ) -> None:

    menu = ClientGUIMenus.GenerateMenu( frame )

    ClientGUIMenus.AppendMenuItem( menu, 'tagwiki browser', 'Browse and maintain the tag wiki -- one markdown page per tag, per local tag domain.', LaunchTagWikiBrowser, frame )
    ClientGUIMenus.AppendMenuItem( menu, 'kvmeta browser', 'Browse, maintain, export and import all KVMeta keys and values.', LaunchKVMetaBrowser, frame )
    ClientGUIMenus.AppendMenuItem( menu, 'extended services', 'Review the installed ext-services and their versions.', LaunchServicesDialog, frame )

    ClientGUIMenus.AppendSeparator( menu )

    ClientGUIMenus.AppendMenuItem( menu, 'about hydrus extended', 'Versions and storage info for this extended build.', LaunchAboutDialog, frame )
    ClientGUIMenus.AppendMenuItem( menu, 'disclaimer', 'Read the warranty / affiliation disclaimer.', ShowDisclaimer, frame )

    frame.ReplaceMenu( 'extended', menu, '&extended' )


def MainFrameReady( frame ) -> None:

    try:

        frame.setWindowTitle( f'Hydrus Extended {HX_VERSION} ({HXTexts.GetUpstreamVersionString()})' )

    except Exception:

        pass

    # the frame is still mid-init here, so push the possible first-run
    # disclaimer a little into the future

    CG.client_controller.CallLaterQtSafe( frame, 2.0, 'hx first run disclaimer', _ShowFirstRunDisclaimerIfNeeded, frame )


def _ShowFirstRunDisclaimerIfNeeded( frame ) -> None:

    manager = _GetManager()

    if manager is None:

        return

    if manager.ReadGlobalFlag( HXBootstrap.FLAG_DISCLAIMER_ACCEPTED ) is not None:

        return

    ShowDisclaimer( frame )

    manager.WriteGlobalFlag( HXBootstrap.FLAG_DISCLAIMER_ACCEPTED, HX_VERSION )


# --- dialogs ---

# what hydrus' NewOptions.GetFrameLocation hands back for an unknown frame
# key (and what SaveTLWSizeAndPosition then writes back if the dialog was
# resized): 'remember nothing'
_FRAME_LOCATION_FALLBACK = ( False, False, None, None, ( -1, -1 ), 'topleft', False, False )

_frame_locations_seeded = set()


def _EnsureFrameLocationRegistered( frame_key: str ) -> None:

    """Give an hx dialog key a frame location in new_options.

    Upstream only registers its own frame keys: every unknown key makes
    hydrus print 'Could not find ... in the frame locations options!'
    when the dialog is built. All hx dialogs funnel through
    _LaunchNullipotentDialog, so seed a sane default here -- once per key
    and session, and only while the entry is missing or is still the
    untouched 'remember nothing' fallback.
    """

    try:

        if frame_key in _frame_locations_seeded:

            return

        new_options = CG.client_controller.new_options

        for ( key, frame_location ) in new_options.GetFrameLocations():

            if key == frame_key and frame_location != _FRAME_LOCATION_FALLBACK:

                return

        # remember size, remember position, last size, last position, default gravity, default position, maximised, fullscreen
        new_options.SetFrameLocation( frame_key, True, True, None, None, ( -1, -1 ), 'topleft', False, False )

        _frame_locations_seeded.add( frame_key )

    except Exception:

        pass # frame-location bookkeeping must never break a dialog


def _LaunchNullipotentDialog( win, title: str, frame_key: str, panel_factory ):

    _EnsureFrameLocationRegistered( frame_key )

    with ClientGUITopLevelWindowsPanels.DialogNullipotent( win, title, frame_key = frame_key ) as dlg:

        panel = panel_factory( dlg )

        dlg.SetPanel( panel )

        dlg.exec()


def LaunchManageKVMetaDialog( win, medias ) -> None:

    """Media 'manage' menu action: edit kvmeta for the current selection."""

    kvmeta = _GetKVMetaOrShowError( win )

    if kvmeta is None:

        return

    hashes = set()

    for media in medias:

        try:

            hashes.update( media.GetHashes() )

        except Exception:

            continue

    if not hashes:

        ClientGUIDialogsMessage.ShowInformation( win, 'No files in this selection!' )

        return

    from hx.ui import HXDialogManageKVMeta

    def factory( dlg ):

        return HXDialogManageKVMeta.ManageKVMetaPanel( dlg, kvmeta, hashes )

    _LaunchNullipotentDialog( win, 'manage key-value metadata', 'hx_manage_kvmeta_dialog', factory )


def LaunchKVMetaBrowser( win ) -> None:

    kvmeta = _GetKVMetaOrShowError( win )

    if kvmeta is None:

        return

    from hx.ui import HXDialogKVMetaBrowser

    def factory( dlg ):

        return HXDialogKVMetaBrowser.KVMetaBrowserPanel( dlg, kvmeta )

    _LaunchNullipotentDialog( win, 'kvmeta browser', 'hx_kvmeta_browser_dialog', factory )


def LaunchTagWikiBrowser( win ) -> None:

    tagwiki = _GetTagWikiOrShowError( win )

    if tagwiki is None:

        return

    from hx.ui import HXDialogTagWikiBrowser

    def factory( dlg ):

        return HXDialogTagWikiBrowser.TagWikiBrowserPanel( dlg, tagwiki )

    _LaunchNullipotentDialog( win, 'tagwiki browser', 'hx_tagwiki_browser_dialog', factory )

def LaunchManageTagParentsTree( win, tags = None ) -> None:
    """The tags-menu 'parents' action: the tree editor (a manage dialog
    with OK / cancel, exactly like the built-in two-column one)."""

    from hx.ui import HXDialogManageTagParents

    with ClientGUITopLevelWindowsPanels.DialogManage( win, 'manage tag parents' ) as dlg:

        panel = HXDialogManageTagParents.ManageTagParentsTree( dlg, tags = tags )

        dlg.SetPanel( panel )

        dlg.exec()


def LaunchTagWikiPage( win, tag, tag_service_key = None ) -> None:

    """Open the wiki page dialog for one tag (creating it if needed)."""

    tagwiki = _GetTagWikiOrShowError( win )

    if tagwiki is None:

        return

    if tag is None:

        tag = ''

    # clean the tag the hydrus way where possible, so 'Species:Dog' and
    # 'species:dog' land on the same page

    try:

        from hydrus.core import HydrusTags

        tag = HydrusTags.CleanTag( tag )

    except Exception:

        pass

    from hx.ui import HXDialogTagWikiPage

    def factory( dlg ):

        return HXDialogTagWikiPage.TagWikiPagePanel( dlg, tagwiki, tag, tag_service_key = tag_service_key )

    display_tag = tag if tag else 'new page'

    _LaunchNullipotentDialog( win, f'tag wiki -- {display_tag}', 'hx_tagwiki_page_dialog', factory )


def AddTagWikiMenuItems( listbox, menu, tag ) -> None:

    """Called from HXHooks while a tag listbox context menu is built:
    add the tagwiki entry for the single selected tag."""

    if not tag:

        return

    try:

        ClientGUIMenus.AppendMenuItem(
            menu,
            'tag wiki' + HC.UNICODE_ELLIPSIS,
            f"Open the TagWiki page for '{tag}' (view, edit or create it).",
            LaunchTagWikiPage,
            listbox,
            tag
        )

    except Exception:

        pass # must never break the tag context menu


def LaunchServicesDialog( win ) -> None:

    from hx.ui import HXDialogServices

    manager = _GetManager()

    if manager is None:

        ClientGUIDialogsMessage.ShowWarning( win, 'Hydrus Extended is not running (the manager did not start this session).' )

        return

    def factory( dlg ):

        return HXDialogServices.ServicesReviewPanel( dlg, manager )

    _LaunchNullipotentDialog( win, 'extended services', 'hx_services_dialog', factory )


def LaunchAboutDialog( win ) -> None:

    ShowTextDialog( win, 'about hydrus extended', 'hx_about_dialog', HXTexts.ABOUT_TEXT_TEMPLATE )


def ShowDisclaimer( win ) -> None:

    ShowTextDialog( win, 'hydrus extended disclaimer', 'hx_disclaimer_dialog', HXTexts.DISCLAIMER_TEXT )


def ShowTextDialog( win, title: str, frame_key: str, text: str ) -> None:

    from hydrus.client.gui.panels import ClientGUIScrolledPanels

    class TextPanel( ClientGUIScrolledPanels.ResizingScrolledPanel ):

        def __init__( self, parent ):

            super().__init__( parent )

            from hydrus.client.gui import ClientGUIFunctions

            textctrl = QW.QPlainTextEdit( parent = self )
            textctrl.setPlainText( text )
            textctrl.setReadOnly( True )
            # PySide6 wants a QTextOption.WrapMode here, not a bool
            textctrl.setWordWrapMode( QG.QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere )

            ( min_width, min_height ) = ClientGUIFunctions.ConvertTextToPixels( textctrl, ( 96, 24 ) )

            textctrl.setMinimumSize( min_width, min_height )

            vbox = QP.VBoxLayout()

            QP.AddToLayout( vbox, textctrl, CC.FLAGS_EXPAND_BOTH_WAYS )

            self.widget().setLayout( vbox )

    def factory( dlg ):

        return TextPanel( dlg )

    _LaunchNullipotentDialog( win, title, frame_key, factory )
