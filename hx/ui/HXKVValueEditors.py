# Hydrus Extended — WTFPL

"""Type-specialised value editors for the KVMeta dialogs.

One editor widget per KVValueType, all sharing the same tiny interface:

    SetValue( raw )    prefill the editor with an existing value
    GetValue()         the raw value; raises KVTypes.KVValueTypeError
    Clear()            empty the editor
    IsEmpty()          True while nothing has been entered yet
    valueEdited        Signal, emitted whenever the user changes anything

    integer    64-bit spinner (QAbstractSpinBox subclass; the regular
               QSpinBox only handles 32-bit ints)
    float      double spinner that accepts scientific notation and inf
    string     multi-line text edit with a utf-8 byte counter
    timestamp  utc QDateTimeEdit (+ calendar popup, 'now' button) with a
               'raw' fallback line edit for unix seconds / ISO 8601
    uuid       line edit with validation and a 'generate' button
    boolean    true/false choice

KVValueEditorStack wraps one editor per type in a QStackedWidget and
switches pages on demand.

This module deliberately imports no hydrus code -- only qtpy, KVTypes and
HXConstants -- so it stays unit-testable headless (QT_QPA_PLATFORM=offscreen).
"""

import math
import re
import sys
import uuid as uuid_module

from qtpy import QtCore as QC
from qtpy import QtGui as QG
from qtpy import QtWidgets as QW

from hx import HXConstants as HXC
from hx.services.kvmeta import KVTypes

_INT_TEXT_RE = re.compile( r'[+-]?[0-9]+' )
_INT_PARTIAL_RE = re.compile( r'[+-]?[0-9]*' )

_FLOAT_TEXT_RE = re.compile( r'[+-]?((inf(inity)?)|([0-9]+(\.[0-9]*)?)|(\.[0-9]+))(e[+-]?[0-9]+)?', re.IGNORECASE )
_FLOAT_PARTIAL_RE = re.compile( r'[+-]?((inf)|(infinit)|(in)|(i)|([0-9]+(\.[0-9]*)?)|(\.[0-9]*))(e[+-]?[0-9]*)?', re.IGNORECASE )

_UUID_PLACEHOLDER = 'xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx'


class _AbstractSpinEditor( QW.QAbstractSpinBox ):
    """Shared plumbing for the int/float spinners.

    The line edit is always the source of truth: GetValue() re-parses it,
    and _value only exists so the step arrows know where to start.
    """

    valueEdited = QC.Signal()

    def __init__( self, parent ):

        super().__init__( parent )

        self._value = self._Default()
        self._setting = False

        self.setAccelerated( True )
        self.lineEdit().textChanged.connect( self._TextEdited )

    # --- to override ---

    def _Default( self ):

        return 0

    def _Parse( self, text: str ):
        """Parsed value or None when the text is not (yet) a value."""

        raise NotImplementedError()

    def _Clamp( self, value ):

        return value

    def _StepSize( self, value ) -> int:
        """Single-step for the arrows, adapted to the current magnitude."""

        return 1

    # --- QAbstractSpinBox overrides ---

    def stepBy( self, steps ):

        stepped = self._Clamp( self._value + steps * self._StepSize( self._value ) )

        self._SetValueInternal( stepped )

        self.selectAll()

    def fixup( self, text: str ) -> str:

        return text.strip()

    # --- internals ---

    def _TextEdited( self, text: str ):

        if self._setting:

            return

        parsed = self._Parse( text )

        if parsed is not None:

            self._value = parsed

        self.valueEdited.emit()

    def _SetValueInternal( self, value ):

        self._setting = True

        try:

            self._value = value

            self.lineEdit().setText( self._Text( value ) )

        finally:

            self._setting = False

    def _Text( self, value ) -> str:

        return str( value )

    # --- editor interface ---

    def SetValue( self, raw ):

        self._SetValueInternal( self._Clamp( raw ) )

    def Clear( self ):

        self._setting = True

        try:

            self._value = self._Default()

            self.lineEdit().setText( '' )

        finally:

            self._setting = False

    def IsEmpty( self ) -> bool:

        return self.lineEdit().text().strip() == ''

    def GetValue( self ):

        text = self.lineEdit().text().strip()

        if text == '':

            raise KVTypes.KVValueTypeError( self._EMPTY_MESSAGE )

        parsed = self._Parse( text )

        if parsed is None:

            raise KVTypes.KVValueTypeError( self._BAD_TEXT_MESSAGE.format( text = text ) )

        return parsed


class IntegerEditor( _AbstractSpinEditor ):
    """A real spinner over the full signed 64-bit range."""

    _EMPTY_MESSAGE = 'Please enter an integer.'
    _BAD_TEXT_MESSAGE = 'Could not parse {text!r} as a base-10 integer.'

    def _Parse( self, text: str ):

        text = text.strip()

        if not _INT_TEXT_RE.fullmatch( text ):

            return None

        try:

            return int( text, 10 )

        except ValueError:

            return None

    def _Clamp( self, value ):

        return max( HXC.INT64_MIN, min( HXC.INT64_MAX, value ) )

    def _StepSize( self, value ) -> int:

        if abs( value ) >= 100000:

            return max( 1, 10 ** ( len( str( abs( value ) ) ) - 3 ) )

        return 1

    def validate( self, text, pos ):

        stripped = text.strip()

        # keep any pure digit run acceptable, even beyond int64 -- the user
        # then gets a clear range error from GetValue() instead of the text
        # silently snapping back to the old value

        if _INT_TEXT_RE.fullmatch( stripped ):

            return ( QG.QValidator.State.Acceptable, text, pos )

        if _INT_PARTIAL_RE.fullmatch( stripped ):

            return ( QG.QValidator.State.Intermediate, text, pos )

        return ( QG.QValidator.State.Invalid, text, pos )

    def valueFromText( self, text ):

        return self._Clamp( self._Parse( text ) if self._Parse( text ) is not None else 0 )

    def textFromValue( self, value ):

        return str( value )

    def GetValue( self ):

        value = super().GetValue()

        if value < HXC.INT64_MIN or value > HXC.INT64_MAX:

            raise KVTypes.KVValueTypeError( 'Integer value does not fit in a signed 64-bit integer.' )

        return value


class FloatEditor( _AbstractSpinEditor ):
    """A double spinner that also accepts scientific notation and inf."""

    _EMPTY_MESSAGE = 'Please enter a float.'
    _BAD_TEXT_MESSAGE = 'Could not parse {text!r} as a float (nan is not supported).'

    def _Default( self ):

        return 0.0

    def _Parse( self, text: str ):

        text = text.strip()

        if not _FLOAT_TEXT_RE.fullmatch( text ):

            return None

        try:

            value = float( text )

        except ValueError:

            return None

        if math.isnan( value ):

            return None

        return value

    def _Clamp( self, value ):

        return max( -sys.float_info.max, min( sys.float_info.max, value ) )

    def _StepSize( self, value ) -> int:

        magnitude = abs( value )

        if magnitude >= 1000:

            # ~1% of the current order of magnitude

            return 10.0 ** ( math.floor( math.log10( magnitude ) ) - 2 )

        return 1.0

    def _Text( self, value ) -> str:

        return repr( value )

    def validate( self, text, pos ):

        stripped = text.strip()

        if self._Parse( stripped ) is not None:

            return ( QG.QValidator.State.Acceptable, text, pos )

        if _FLOAT_PARTIAL_RE.fullmatch( stripped ):

            return ( QG.QValidator.State.Intermediate, text, pos )

        return ( QG.QValidator.State.Invalid, text, pos )

    def valueFromText( self, text ):

        parsed = self._Parse( text )

        return self._Clamp( parsed ) if parsed is not None else self._Default()

    def textFromValue( self, value ):

        return repr( value )


class BooleanEditor( QW.QWidget ):
    """A plain true/false choice; it always holds a value."""

    valueEdited = QC.Signal()

    def __init__( self, parent ):

        super().__init__( parent )

        self._choice = QW.QComboBox( self )
        self._choice.addItem( 'true', True )
        self._choice.addItem( 'false', False )
        self._choice.currentIndexChanged.connect( lambda idx: self.valueEdited.emit() )

        self.setFocusProxy( self._choice )

        hbox = QW.QHBoxLayout( self )
        hbox.setContentsMargins( 0, 0, 0, 0 )
        hbox.addWidget( self._choice )
        hbox.addStretch( 1 )

    def SetValue( self, raw ):

        self._choice.setCurrentIndex( 0 if bool( raw ) else 1 )

    def GetValue( self ) -> bool:

        return bool( self._choice.currentData() )

    def Clear( self ):

        self._choice.setCurrentIndex( 0 )

    def IsEmpty( self ) -> bool:

        return False


class TimestampEditor( QW.QWidget ):
    """UTC datetime editor with a raw-seconds/ISO fallback.

    Values that QDateTimeEdit cannot represent (year outside 1..9999)
    automatically switch to the raw line edit.
    """

    valueEdited = QC.Signal()

    def __init__( self, parent ):

        super().__init__( parent )

        self._min_dt = QC.QDateTime( QC.QDate( 1, 1, 1 ), QC.QTime( 0, 0, 0 ), QC.Qt.TimeSpec.UTC )
        self._max_dt = QC.QDateTime( QC.QDate( 9999, 12, 31 ), QC.QTime( 23, 59, 59 ), QC.Qt.TimeSpec.UTC )

        #

        self._datetime_edit = QW.QDateTimeEdit( self )
        self._datetime_edit.setTimeSpec( QC.Qt.TimeSpec.UTC )
        self._datetime_edit.setDisplayFormat( 'yyyy-MM-dd HH:mm:ss' )
        self._datetime_edit.setCalendarPopup( True )
        self._datetime_edit.setDateTimeRange( self._min_dt, self._max_dt )
        self._datetime_edit.setDateTime( QC.QDateTime.currentDateTimeUtc() )
        self._datetime_edit.dateTimeChanged.connect( lambda dt: self.valueEdited.emit() )

        self._now_button = QW.QPushButton( 'now', self )
        self._now_button.setToolTip( 'Set the timestamp to the current time (UTC).' )
        self._now_button.clicked.connect( self._NowClicked )

        self._raw_edit = QW.QLineEdit( self )
        self._raw_edit.setPlaceholderText( 'unix seconds or ISO 8601 (utc assumed)' )
        self._raw_edit.textChanged.connect( lambda text: self.valueEdited.emit() )

        self._raw_toggle = QW.QPushButton( 'raw', self )
        self._raw_toggle.setCheckable( True )
        self._raw_toggle.setToolTip( 'Toggle between the date picker and raw entry (unix seconds or ISO 8601), for values outside years 1-9999.' )
        self._raw_toggle.toggled.connect( self._RawToggled )

        #

        hbox = QW.QHBoxLayout( self )
        hbox.setContentsMargins( 0, 0, 0, 0 )
        hbox.addWidget( self._raw_edit )
        hbox.addWidget( self._datetime_edit )
        hbox.addWidget( self._now_button )
        hbox.addStretch( 1 )
        hbox.addWidget( self._raw_toggle )

        self._ApplyRawMode( False )

        self.setFocusProxy( self._datetime_edit )

    # --- mode handling ---

    def _ApplyRawMode( self, raw: bool ):

        self._raw_edit.setVisible( raw )
        self._datetime_edit.setVisible( not raw )
        self._now_button.setVisible( not raw )

        if raw:

            self.setFocusProxy( self._raw_edit )

        else:

            self.setFocusProxy( self._datetime_edit )

    def _RawToggled( self, checked: bool ):

        self._ApplyRawMode( checked )

        self.valueEdited.emit()

    def _NowClicked( self ):

        self._raw_toggle.setChecked( False )

        self._datetime_edit.setDateTime( QC.QDateTime.currentDateTimeUtc() )

    def _InDateTimeRange( self, raw: int ) -> bool:

        dt = QC.QDateTime.fromSecsSinceEpoch( raw, QC.Qt.TimeSpec.UTC )

        return dt.isValid() and dt >= self._min_dt and dt <= self._max_dt

    # --- editor interface ---

    def SetValue( self, raw ):

        if self._InDateTimeRange( raw ):

            self._raw_toggle.setChecked( False )

            self._datetime_edit.setDateTime( QC.QDateTime.fromSecsSinceEpoch( raw, QC.Qt.TimeSpec.UTC ) )

        else:

            self._raw_toggle.setChecked( True )

            self._raw_edit.setText( str( raw ) )

    def GetValue( self ) -> int:

        if self._raw_toggle.isChecked():

            text = self._raw_edit.text().strip()

            if text == '':

                raise KVTypes.KVValueTypeError( 'Please enter a timestamp (unix seconds or ISO 8601).' )

            return KVTypes.ParseValueFromText( KVTypes.KVValueType.TIMESTAMP, text )

        return int( self._datetime_edit.dateTime().toSecsSinceEpoch() )

    def Clear( self ):

        self._raw_toggle.setChecked( False )

        self._datetime_edit.setDateTime( QC.QDateTime.currentDateTimeUtc() )

        self._raw_edit.clear()

    def IsEmpty( self ) -> bool:

        return self._raw_toggle.isChecked() and self._raw_edit.text().strip() == ''


class UuidEditor( QW.QWidget ):
    """Uuid line edit with live validation and a random-uuid button."""

    valueEdited = QC.Signal()

    def __init__( self, parent ):

        super().__init__( parent )

        self._edit = QW.QLineEdit( self )
        self._edit.setPlaceholderText( _UUID_PLACEHOLDER )
        self._edit.textChanged.connect( lambda text: self.valueEdited.emit() )

        self._generate_button = QW.QPushButton( 'generate', self )
        self._generate_button.setToolTip( 'Generate a fresh random uuid (v4).' )
        self._generate_button.clicked.connect( self._GenerateClicked )

        #

        hbox = QW.QHBoxLayout( self )
        hbox.setContentsMargins( 0, 0, 0, 0 )
        hbox.addWidget( self._edit, 1 )
        hbox.addWidget( self._generate_button )

        self.setFocusProxy( self._edit )

    def _GenerateClicked( self ):

        self._edit.setText( str( uuid_module.uuid4() ) )

    # --- editor interface ---

    def SetValue( self, raw ):

        self._edit.setText( str( raw ) )

    def GetValue( self ) -> uuid_module.UUID:

        text = self._edit.text().strip()

        if text == '':

            raise KVTypes.KVValueTypeError( 'Please enter a uuid.' )

        try:

            return uuid_module.UUID( text )

        except ( ValueError, AttributeError ):

            raise KVTypes.KVValueTypeError( f'Could not parse {text!r} as a uuid.' )

    def Clear( self ):

        self._edit.clear()

    def IsEmpty( self ) -> bool:

        return self._edit.text().strip() == ''


class StringEditor( QW.QWidget ):
    """Multi-line text edit with a utf-8 byte counter."""

    valueEdited = QC.Signal()

    def __init__( self, parent ):

        super().__init__( parent )

        self._edit = QW.QPlainTextEdit( self )
        self._edit.setPlaceholderText( 'enter a text value' )
        self._edit.setTabChangesFocus( True )
        self._edit.textChanged.connect( self._TextEdited )

        self._byte_label = QW.QLabel( '0 bytes', self )

        #

        vbox = QW.QVBoxLayout( self )
        vbox.setContentsMargins( 0, 0, 0, 0 )
        vbox.addWidget( self._edit, 1 )
        vbox.addWidget( self._byte_label )

        self.setFocusProxy( self._edit )

    def _TextEdited( self ):

        num_bytes = len( self._edit.toPlainText().encode( 'utf-8', errors = 'strict' ) )

        if num_bytes > HXC.KV_STRING_MAX_BYTES:

            self._byte_label.setText( f'{num_bytes} bytes (over the {HXC.KV_STRING_MAX_BYTES} byte cap!)' )

        else:

            self._byte_label.setText( f'{num_bytes} bytes (cap {HXC.KV_STRING_MAX_BYTES})' )

        self.valueEdited.emit()

    # --- editor interface ---

    def SetValue( self, raw ):

        self._edit.setPlainText( raw )

    def GetValue( self ) -> str:

        text = self._edit.toPlainText()

        if len( text.encode( 'utf-8', errors = 'strict' ) ) > HXC.KV_STRING_MAX_BYTES:

            raise KVTypes.KVValueTypeError( f'String value is over the {HXC.KV_STRING_MAX_BYTES} byte cap.' )

        return text

    def Clear( self ):

        self._edit.clear()

    def IsEmpty( self ) -> bool:

        return self._edit.toPlainText() == ''


_EDITOR_FACTORIES = {
    KVTypes.KVValueType.INTEGER : IntegerEditor,
    KVTypes.KVValueType.FLOAT : FloatEditor,
    KVTypes.KVValueType.STRING : StringEditor,
    KVTypes.KVValueType.TIMESTAMP : TimestampEditor,
    KVTypes.KVValueType.UUID : UuidEditor,
    KVTypes.KVValueType.BOOLEAN : BooleanEditor,
}


class KVValueEditorStack( QW.QStackedWidget ):
    """One editor page per value type; SetType/SetValue switch pages."""

    valueEdited = QC.Signal()

    def __init__( self, parent ):

        super().__init__( parent )

        self._editors: dict[ KVTypes.KVValueType, QW.QWidget ] = {}

        for ( value_type, factory ) in _EDITOR_FACTORIES.items():

            editor = factory( self )

            # each page is a tiny container so the editors keep their
            # natural height instead of stretching with the stack

            page = QW.QWidget( self )

            page_vbox = QW.QVBoxLayout( page )
            page_vbox.setContentsMargins( 0, 0, 0, 0 )
            page_vbox.addWidget( editor )
            page_vbox.addStretch( 1 )

            page.setFocusProxy( editor )

            self._editors[ value_type ] = editor

            self.addWidget( page )

            editor.valueEdited.connect( self.valueEdited )

        self.SetType( KVTypes.KVValueType.INTEGER )

    # --- types ---

    def SetType( self, value_type: KVTypes.KVValueType ):

        editor = self._editors[ KVTypes.KVValueType( value_type ) ]

        self.setCurrentWidget( editor.parentWidget() )

    def GetType( self ) -> KVTypes.KVValueType:

        for ( value_type, editor ) in self._editors.items():

            if editor.parentWidget() is self.currentWidget():

                return value_type

        raise KVTypes.KVValueTypeError( 'No value type selected.' )

    # --- editor interface (delegates to the active page) ---

    def SetValue( self, kv_value: KVTypes.KVValue ):

        self.SetType( kv_value.value_type )

        self._editors[ kv_value.value_type ].SetValue( kv_value.value )

    def GetValue( self ) -> KVTypes.KVValue:

        return KVTypes.KVValue( self.GetType(), self._editors[ self.GetType() ].GetValue() )

    def Clear( self ):

        self._editors[ self.GetType() ].Clear()

    def IsEmpty( self ) -> bool:

        return self._editors[ self.GetType() ].IsEmpty()

    def FocusActiveEditor( self ):

        self.currentWidget().setFocus()
