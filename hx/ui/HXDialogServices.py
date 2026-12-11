# Hydrus Extended — WTFPL

"""The 'extended services' review dialog: what is installed and running."""

from qtpy import QtWidgets as QW

from hydrus.client import ClientConstants as CC
from hydrus.client.gui import ClientGUIFunctions
from hydrus.client.gui import QtPorting as QP
from hydrus.client.gui.panels import ClientGUIScrolledPanels
from hydrus.client.gui.widgets import ClientGUICommon

from hx import HX_VERSION
from hx import HXBootstrap


class ServicesReviewPanel( ClientGUIScrolledPanels.ResizingScrolledPanel ):

    def __init__( self, parent, manager ):

        super().__init__( parent )

        self._manager = manager

        #

        header = ClientGUICommon.BetterStaticText(
            self,
            f'Hydrus Extended {HX_VERSION} -- ext-service framework.\n'
            'Every service keeps its data in its own database file next to client.db, '
            'so the vanilla client can safely share the same database directory.'
        )
        header.setWordWrap( True )

        listctrl = QW.QTreeWidget( self )
        listctrl.setColumnCount( 5 )
        listctrl.setHeaderLabels( [ 'service', 'version', 'schema', 'database file', 'status' ] )
        listctrl.setRootIsDecorated( False )

        ( min_width, min_height ) = ClientGUIFunctions.ConvertTextToPixels( listctrl, ( 110, 10 ) )

        listctrl.setMinimumSize( min_width, min_height )

        error_rows = []

        # framework row

        item = QW.QTreeWidgetItem( [
            'hx (framework)',
            HX_VERSION,
            'ok' if 'hx' not in manager.GetServiceErrors() else 'error',
            'hx.ext-service.db',
            'running' if 'hx' not in manager.GetServiceErrors() else manager.GetServiceErrors()[ 'hx' ]
        ] )

        listctrl.addTopLevelItem( item )

        # service rows

        for service_name in manager.GetServiceNames():

            service = manager.GetService( service_name )

            item = QW.QTreeWidgetItem( [
                service_name,
                service.SERVICE_VERSION,
                str( service.SCHEMA_VERSION ),
                f'{service_name}.ext-service.db',
                'running'
            ] )

            listctrl.addTopLevelItem( item )

        for ( service_name, error ) in sorted( manager.GetServiceErrors().items() ):

            if service_name == 'hx':

                continue

            item = QW.QTreeWidgetItem( [
                service_name,
                '?',
                '?',
                f'{service_name}.ext-service.db',
                f'failed: {error}'
            ] )

            listctrl.addTopLevelItem( item )

            error_rows.append( f'{service_name}: {error}' )

        #

        vbox = QP.VBoxLayout()

        QP.AddToLayout( vbox, header, CC.FLAGS_EXPAND_PERPENDICULAR )
        QP.AddToLayout( vbox, listctrl, CC.FLAGS_EXPAND_BOTH_WAYS )

        if error_rows:

            error_label = ClientGUICommon.BetterStaticText( self, 'services with problems:\n' + '\n'.join( error_rows ) )
            error_label.setWordWrap( True )

            QP.AddToLayout( vbox, error_label, CC.FLAGS_EXPAND_PERPENDICULAR )

        note = ClientGUICommon.BetterStaticText(
            self,
            'Notes:\n'
            '- if a database was written by a newer service version, the service refuses to start here rather than risk damaging it.\n'
            '- hydrus\' own backup routine does not include *.ext-service.db files; copy or export them yourself when backing up.'
        )
        note.setWordWrap( True )

        QP.AddToLayout( vbox, note, CC.FLAGS_EXPAND_PERPENDICULAR )

        self.widget().setLayout( vbox )
