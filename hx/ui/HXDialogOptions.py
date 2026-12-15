# Hydrus Extended — WTFPL

"""The standalone Hydrus Extended options dialog (extended > options).

A clone of the native options dialog (``file > options``), holding every
Hydrus Extended setting in one place:

* the **extended** page -- the framework blurb;
* the **tag presentation** page (0.8.0, like the native one) -- how the
  file tag lists draw: per-place flat / namespace tree, the tree
  indent width and the start-collapsed option;
* one page per registered ext-service (kvmeta, tagwiki, ...) -- the
  service-section registry (``HXSettingsSections``) decides what shows
  up, so a future service adds its section without touching this
  dialog.

The clone follows the native dialog wherever it can: a
``ClientGUIListBook.ListBook`` of ``OptionsPagePanel`` pages (sorted,
'extended' first as the default), the page-remembering
(``options_last_panel_v1`` ui setting), the options search box with its
compler jump-and-highlight, and the ``ManagePanel`` /
``CommitChanges`` protocol -- the dialog's OK button calls
``UpdateOptions()`` on every page, exactly like the native one.

Opened from the 'extended' menubar menu ('options'); the search box
sits on top (0.8.0); everything runs on
the qt gui thread and a broken page can never stop the dialog (each
page build is guarded).
"""

import traceback
import typing

from qtpy import QtCore as QC
from qtpy import QtWidgets as QW

from hydrus.client import ClientConstants as CC
from hydrus.client.gui import QtPorting as QP
from hydrus.client.gui.lists import ClientGUIListBook
from hydrus.client.gui.panels import ClientGUIScrolledPanels
from hydrus.client.gui.panels.options import ClientGUIOptionsPanelBase

from hx.ui import HXOptionsPages
from hx.ui import HXSettingsSections
from hx.ui import HXUISettings

FRAME_KEY = 'hx_options_dialog'

# the framework page's listbook name -- added first, so it is the
# default page of the dialog (like the native 'gui' page)

FRAMEWORK_PAGE_NAME = 'extended'

# the tag presentation page's listbook name (0.8.0 -- the file tag
# list choices moved from the 'extended' page to their own page, named
# after the native options dialog's own 'tag presentation')

TAG_PRESENTATION_PAGE_NAME = 'tag presentation'

# which page was open when the dialog was last OK'd / left

LAST_PANEL_SETTING = 'options_last_panel_v1'


class ManageExtendedOptionsPanel( ClientGUIScrolledPanels.ManagePanel ):
    """The whole extended options dialog body (a native-options clone)."""

    def __init__( self, parent ):

        super().__init__( parent )

        self._listbook = ClientGUIListBook.ListBook( self, list_chars_width = 28 )

        # the framework page stays at the top -- it is the default page

        try:

            self._listbook.AddPage( FRAMEWORK_PAGE_NAME, HXOptionsPages.ExtendedOptionsPanel( self._listbook ) )

        except Exception:

            traceback.print_exc()

        # the tag presentation page -- like the native options dialog
        # has one (0.8.0: the file tag list choices moved here)

        try:

            self._listbook.AddPage( TAG_PRESENTATION_PAGE_NAME, HXOptionsPages.TagPresentationOptionsPanel( self._listbook ) )

        except Exception:

            traceback.print_exc()

        # one section per registered ext-service, in registration order

        for ( service_name, page_title, factory_name ) in HXSettingsSections.GetServiceSettingsPageRegistrations():

            try:

                factory = HXSettingsSections.ResolveSettingsPageFactory( factory_name )

                self._listbook.AddPage( page_title, factory( self._listbook ) )

            except Exception:

                traceback.print_exc()

        self._listbook.SortList()

        # remember the last-open page, like the native dialog remembers
        # 'last_options_window_panel'

        last_page_name = HXUISettings.GetUISetting( LAST_PANEL_SETTING )

        if isinstance( last_page_name, str ) and last_page_name:

            self._listbook.currentChanged.connect( self._RememberCurrentPage )

            self._listbook.SelectName( last_page_name )

        #
        # --- the options search box, cloned from the native dialog ---

        self._options_search = QW.QLineEdit( self )
        self._options_search.setPlaceholderText( 'Search options... (Experimental!)' )
        self._options_search.setSizePolicy( QW.QSizePolicy.Policy.Expanding, QW.QSizePolicy.Policy.Fixed )
        self._options_search.setFixedHeight( self._options_search.sizeHint().height() )

        completer_strings = []
        self._completer_map = {}

        for index, page in enumerate( self._listbook.GetPages() ):

            page_name = self._listbook.tabText( index )

            for widget in page.findChildren( QW.QWidget ):

                text = ''

                if widget.property( 'exclude_from_search' ):

                    continue

                if isinstance( widget, QW.QLabel ):

                    text = widget.text()

                elif isinstance( widget, QW.QCheckBox ):

                    text = widget.text()

                elif isinstance( widget, QW.QGroupBox ):

                    text = widget.title()

                elif isinstance( widget, QW.QComboBox ):

                    text = widget.currentText()

                if text:

                    key = f'{text} ({page_name})'

                    completer_strings.append( key )

                    self._completer_map[ key ] = ( page_name, widget )

        self._completer = QW.QCompleter( completer_strings, self._options_search )
        self._completer.setCaseSensitivity( QC.Qt.CaseSensitivity.CaseInsensitive )
        self._completer.setFilterMode( QC.Qt.MatchFlag.MatchContains )
        self._completer.setCompletionMode( QW.QCompleter.CompletionMode.PopupCompletion )
        self._completer.setMaxVisibleItems( 10 )

        self._options_search.setCompleter( self._completer )

        def on_completer_activated( text: str ):

            if text in self._completer_map:

                ( page_name, widget ) = self._completer_map[ text ]

                self._listbook.SelectName( page_name )

                self._EnsureWidgetTabShown( widget )

                widget.setStyleSheet( 'background-color: rgba( 234, 234, 0, 123 );' )
                widget.setObjectName( 'HydrusOptionsSearchHighlight' )
                widget.update()

            QC.QTimer.singleShot( 0, lambda: self._options_search.setText( '' ) )

        self._completer.activated.connect( on_completer_activated )

        #

        vbox = QP.VBoxLayout()

        # 0.8.0: the search box sits on top, above the pages (it reads
        # like a filter for what is below)

        QP.AddToLayout( vbox, self._options_search, CC.FLAGS_EXPAND_SIZER_PERPENDICULAR )
        QP.AddToLayout( vbox, self._listbook, CC.FLAGS_EXPAND_BOTH_WAYS )

        self.widget().setLayout( vbox )

        self._options_search.setFocus()


    def _RememberCurrentPage( self ):
        """Store the open page's listbook name (best effort)."""

        try:

            page_name = self._listbook.tabText( self._listbook.GetCurrentPageIndex() )

            HXUISettings.SetUISetting( LAST_PANEL_SETTING, page_name )

        except Exception:

            pass


    def _EnsureWidgetTabShown( self, target_widget: QW.QWidget ):
        """Expand every collapsed StaticBox around a search hit and raise
        the tab holding it (a straight clone of the native helper)."""

        from hydrus.client.gui.widgets import ClientGUICommon

        w = target_widget

        while w is not None and w != self._listbook:

            maybe_expandable_thing = w.parentWidget()

            if isinstance( maybe_expandable_thing, QW.QTabWidget ):

                tab_bar = maybe_expandable_thing

                for i in range( 0, tab_bar.count() ):

                    tab = tab_bar.widget( i )

                    if tab.isAncestorOf( target_widget ):

                        tab_bar.setCurrentWidget( tab )

            elif isinstance( maybe_expandable_thing, QW.QFrame ):

                if isinstance( maybe_expandable_thing, ClientGUICommon.StaticBox ):

                    if not maybe_expandable_thing.IsExpanded():

                        maybe_expandable_thing.ExpandCollapse()

            w = maybe_expandable_thing


    def CommitChanges( self ):
        """The dialog OK button lands here: every page persists itself,
        like the native options dialog's CommitChanges."""

        for page in self._listbook.GetPages():

            page = typing.cast( ClientGUIOptionsPanelBase.OptionsPagePanel, page )

            try:

                page.UpdateOptions()

            except Exception:

                traceback.print_exc()
