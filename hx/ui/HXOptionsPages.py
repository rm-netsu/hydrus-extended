# Hydrus Extended — WTFPL

"""The pages of the Hydrus Extended options dialog (0.7.0).

The user asked for every service and framework setting to live in one
place -- a separate clone of the native options dialog
(``extended > options``, built by ``HXDialogOptions``). This module
holds that dialog's pages:

* the **extended** page -- the general hx page. Right now it holds the
  tag-list presentation section: for each of the three file tag lists
  (search page sidebar, manage tags dialog, media viewer tags hover) a
  choice between the flat list and the namespace tree, stored per place
  through ``HXTagListTrees.SetDisplayMode`` and applied live;
* one page per registered ext-service -- the service-section registry
  (``HXSettingsSections``, kept Qt-free so it is fully testable) feeds
  the dialog; a service registers a title and a panel factory, and the
  kvmeta / tagwiki pages show their version / running state, their
  dialogs and their settings.

Every page follows the upstream ``OptionsPagePanel`` protocol: the
options dialog calls ``UpdateOptions()`` on every page when it is
OK'd, so that is where the choices are persisted.
"""

import traceback

from qtpy import QtWidgets as QW

from hydrus.client import ClientConstants as CC
from hydrus.client.gui import ClientGUIFunctions
from hydrus.client.gui import QtPorting as QP
from hydrus.client.gui.panels.options import ClientGUIOptionsPanelBase
from hydrus.client.gui.widgets import ClientGUICommon

from hx import HX_VERSION
from hx import HXBootstrap
from hx.ui import HXTagListTrees
from hx.ui import HXUISettings


# --- shared helpers ---


def _MakeInfoGrid( parent, rows: list ):
    """A read-only label/value grid, like the native info panels."""

    return ClientGUICommon.WrapInGrid( parent, rows )


def _ServiceStatusLabel( service_name: str ) -> str:
    """'<version>, running' / '<version>, not running: <error>'."""

    manager = HXBootstrap.GetManager()

    try:

        if service_name == 'kvmeta':

            from hx.services.kvmeta import SERVICE_VERSION

        elif service_name == 'tagwiki':

            from hx.services.tagwiki import SERVICE_VERSION

        else:

            SERVICE_VERSION = '?'

    except Exception:

        SERVICE_VERSION = '?'

    if manager is None:

        status = 'not running (the manager did not start this session)'

    elif manager.IsServiceRunning( service_name ):

        status = 'running'

    else:

        error = manager.GetServiceErrors().get( service_name, 'unknown error' )

        status = f'not running: {error}'

    return f'{service_name} {SERVICE_VERSION} -- {status}'


# --- the pages ---


class ExtendedOptionsPanel( ClientGUIOptionsPanelBase.OptionsPagePanel ):
    """The general hx page: tag list presentation, per place."""

    def __init__( self, parent ):

        super().__init__( parent )

        self._mode_choices: dict = {}

        tag_lists_box = ClientGUICommon.StaticBox( self, 'file tag lists' )

        rows = []

        for ( location_key, location_label ) in HXTagListTrees.LOCATION_LABELS.items():

            choice = ClientGUICommon.BetterChoice( tag_lists_box )

            for mode in ( HXTagListTrees.MODE_FLAT, HXTagListTrees.MODE_TREE ):

                choice.addItem( HXTagListTrees.MODE_LABELS[ mode ], mode )

            choice.SetValue( HXTagListTrees.GetDisplayMode( location_key ) )

            choice.setToolTip( ClientGUIFunctions.WrapToolTip(
                f"How the {location_label} shows the tags of files.\n"
                f"'{HXTagListTrees.MODE_LABELS[ HXTagListTrees.MODE_TREE ]}' groups them by namespace: "
                f"every namespace is a grouping node, dotted sub-namespaces nest "
                f"('ns.subns:bbb' hangs under 'ns' -> 'subns' -> 'bbb'), and clicking "
                f"a grouping node expands / collapses its branch."
            ) )

            self._mode_choices[ location_key ] = choice

            rows.append( ( f'{location_label}: ', choice ) )

        tag_lists_box.Add( _MakeInfoGrid( tag_lists_box, rows ), CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )

        about_box = ClientGUICommon.StaticBox( self, 'about' )

        about_label = QW.QLabel( f'Hydrus Extended {HX_VERSION} -- a thin extension layer over hydrus. '
                                 f'All of its settings live in this dialog (extended > options): the framework on this page, '
                                 f'and one section per ext-service of their own.', about_box )

        about_label.setWordWrap( True )

        about_box.Add( about_label, CC.FLAGS_EXPAND_PERPENDICULAR )

        #

        vbox = QP.VBoxLayout()

        QP.AddToLayout( vbox, tag_lists_box, CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )
        QP.AddToLayout( vbox, about_box, CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )

        vbox.addStretch( 1 )

        self.setLayout( vbox )

    def UpdateOptions( self ):

        # the options dialog OK button lands here: persist every choice
        # and re-layout the tag lists that are open right now

        for ( location_key, choice ) in self._mode_choices.items():

            try:

                mode = choice.GetValue()

                if mode in ( HXTagListTrees.MODE_FLAT, HXTagListTrees.MODE_TREE ):

                    HXTagListTrees.SetDisplayMode( location_key, mode )

            except Exception:

                traceback.print_exc()


class _ServiceOptionsPanelBase( ClientGUIOptionsPanelBase.OptionsPagePanel ):
    """Base of the per-service sections: status line + action buttons.

    Subclasses fill ``self._service_name`` and build their controls in
    ``_BuildControls``; this base owns the status row and the layout.
    Settings that a service gains later slot into the same box.
    """

    def __init__( self, parent, service_name: str ):

        super().__init__( parent )

        self._service_name = service_name

        service_box = ClientGUICommon.StaticBox( self, service_name )

        self._status_label = QW.QLabel( _ServiceStatusLabel( service_name ), service_box )

        self._status_label.setWordWrap( True )

        service_box.Add( self._status_label, CC.FLAGS_EXPAND_PERPENDICULAR )

        self._BuildControls( service_box )

        #

        vbox = QP.VBoxLayout()

        QP.AddToLayout( vbox, service_box, CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )

        vbox.addStretch( 1 )

        self.setLayout( vbox )

    def _BuildControls( self, service_box ) -> None:

        pass

    def UpdateOptions( self ):

        pass # nothing to persist yet; the section is the ground work


class KVMetaOptionsPanel( _ServiceOptionsPanelBase ):
    """The kvmeta section: browsers for values and thumbnail icon rules."""

    def __init__( self, parent ):

        super().__init__( parent, 'kvmeta' )

    def _BuildControls( self, service_box ):

        from hx.ui import HXUIActions

        buttons = QW.QWidget( service_box )

        button_hbox = QP.HBoxLayout()

        browser_button = ClientGUICommon.BetterButton( buttons, 'open kvmeta browser', HXUIActions.LaunchKVMetaBrowser, buttons )
        icons_button = ClientGUICommon.BetterButton( buttons, 'kvmeta icon rules', HXUIActions.LaunchManageKVMetaIcons, buttons )

        QP.AddToLayout( button_hbox, browser_button, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( button_hbox, icons_button, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( button_hbox, QW.QWidget( buttons ), CC.FLAGS_EXPAND_BOTH_WAYS )

        buttons.setLayout( button_hbox )

        service_box.Add( buttons, CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )

        hint = QW.QLabel( 'The key-value metadata service: hx.kvmeta: search predicates, the manage-key-value-metadata dialog and the thumbnail icon rules. Its settings will grow in this section.', service_box )

        hint.setWordWrap( True )

        service_box.Add( hint, CC.FLAGS_EXPAND_PERPENDICULAR )


class TagWikiOptionsPanel( _ServiceOptionsPanelBase ):
    """The tagwiki section: the page browser, the link navigation
    default and the browser's page-list presentation."""

    def __init__( self, parent ):

        super().__init__( parent, 'tagwiki' )

    def _BuildControls( self, service_box ):

        from hx.ui import HXUIActions
        from hx.ui import HXTagWikiLinkNav

        # the default click behaviour of [[tag]] links in the page
        # viewer (0.7.0): same window + history, or a new dialog; the
        # link context menu always offers the other choice

        links_box = ClientGUICommon.StaticBox( service_box, 'tag links in the page viewer' )

        self._link_navigation_choice = ClientGUICommon.BetterChoice( links_box )

        for mode in ( HXTagWikiLinkNav.NAV_SAME_WINDOW, HXTagWikiLinkNav.NAV_NEW_WINDOW ):

            self._link_navigation_choice.addItem( HXTagWikiLinkNav.NAV_LABELS[ mode ], mode )

        self._link_navigation_choice.SetValue( HXTagWikiLinkNav.GetLinkNavigation() )

        self._link_navigation_choice.setToolTip( ClientGUIFunctions.WrapToolTip(
            "What a click on a [[tag]] link in a wiki page does. 'in this window' navigates the dialog and records a history entry (the back / forward buttons walk it); the right-click menu on a link always offers the other choice too."
        ) )

        links_box.Add( self._link_navigation_choice, CC.FLAGS_EXPAND_PERPENDICULAR )

        service_box.Add( links_box, CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )

        # the browser's page list presentation -- the same setting the
        # radio box above the list itself flips

        from hx.ui import HXDialogTagWikiBrowser

        list_box = ClientGUICommon.StaticBox( service_box, 'browser page list' )

        self._list_mode_choice = ClientGUICommon.BetterChoice( list_box )

        for ( label, mode ) in (
            ( 'flat list', HXDialogTagWikiBrowser.LIST_MODE_FLAT ),
            ( 'tree by namespace', HXDialogTagWikiBrowser.LIST_MODE_TREE ),
        ):

            self._list_mode_choice.addItem( label, mode )

        try:

            current_mode = HXUISettings.GetUISetting( HXDialogTagWikiBrowser.LIST_MODE_SETTING, HXDialogTagWikiBrowser.LIST_MODE_FLAT )

        except Exception:

            current_mode = HXDialogTagWikiBrowser.LIST_MODE_FLAT

        if current_mode not in ( HXDialogTagWikiBrowser.LIST_MODE_FLAT, HXDialogTagWikiBrowser.LIST_MODE_TREE ):

            current_mode = HXDialogTagWikiBrowser.LIST_MODE_FLAT

        self._list_mode_choice.SetValue( current_mode )

        self._list_mode_choice.setToolTip( ClientGUIFunctions.WrapToolTip(
            "How the tagwiki browser lists its pages. The radio box above the list itself flips the same setting; an open browser picks the change up the next time it opens."
        ) )

        list_box.Add( self._list_mode_choice, CC.FLAGS_EXPAND_PERPENDICULAR )

        service_box.Add( list_box, CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )

        buttons = QW.QWidget( service_box )

        button_hbox = QP.HBoxLayout()

        browser_button = ClientGUICommon.BetterButton( buttons, 'open tagwiki browser', HXUIActions.LaunchTagWikiBrowser, buttons )

        QP.AddToLayout( button_hbox, browser_button, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( button_hbox, QW.QWidget( buttons ), CC.FLAGS_EXPAND_BOTH_WAYS )

        buttons.setLayout( button_hbox )

        service_box.Add( buttons, CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )

        hint = QW.QLabel( 'One markdown wiki page per tag, per local tag domain, with tag interlinks and embedded thumbnails.', service_box )

        hint.setWordWrap( True )

        service_box.Add( hint, CC.FLAGS_EXPAND_PERPENDICULAR )

    def UpdateOptions( self ):

        try:

            from hx.ui import HXTagWikiLinkNav

            mode = self._link_navigation_choice.GetValue()

            if mode in ( HXTagWikiLinkNav.NAV_SAME_WINDOW, HXTagWikiLinkNav.NAV_NEW_WINDOW ):

                HXTagWikiLinkNav.SetLinkNavigation( mode )

        except Exception:

            traceback.print_exc()

        try:

            from hx.ui import HXDialogTagWikiBrowser

            mode = self._list_mode_choice.GetValue()

            if mode in ( HXDialogTagWikiBrowser.LIST_MODE_FLAT, HXDialogTagWikiBrowser.LIST_MODE_TREE ):

                HXUISettings.SetUISetting( HXDialogTagWikiBrowser.LIST_MODE_SETTING, mode )

        except Exception:

            traceback.print_exc()
