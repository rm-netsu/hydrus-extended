# Hydrus Extended — WTFPL

"""Type-specialised value editors for the KVMeta dialogs.

One editor widget per KVValueType, all sharing the same tiny interface:

    SetValue( raw )    prefill the editor with an existing value
    GetValue()         the raw value; raises KVTypes.KVValueTypeError
    Clear()            empty the editor
    SetValue/GetValue  timestamps additionally carry an optional
                       explicit zone and microsecond fraction
    IsEmpty()          True while nothing has been entered yet
    valueEdited        Signal, emitted whenever the user changes anything

    integer    64-bit spinner (QAbstractSpinBox subclass; the regular
               QSpinBox only handles 32-bit ints)
    float      double spinner that accepts scientific notation and inf
    string     multi-line text edit with a utf-8 byte counter
    timestamp  QDateTimeEdit (+ calendar popup, 'now' button) in the
               effective zone -- the value's stored zone, else the display-zone
               setting -- plus an optional microsecond fraction field and
               an explicit-zone choice, with a 'raw' fallback line edit for
               unix seconds (fractions allowed) / ISO 8601 (a zone suffix
               like ' EST' is kept with the value)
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


class _SimpleZoneChoice( QW.QComboBox ):
    """A tiny QComboBox with the SetValue / GetValue pair the editors
    use: data-based, like hydrus' BetterChoice, but kept local so this
    module stays free of hydrus imports and headless-testable.
    """

    def SetValue( self, value ):

        for index in range( self.count() ):

            if self.itemData( index ) == value:

                self.setCurrentIndex( index )

                return

        if self.count() > 0:

            self.setCurrentIndex( 0 )

    def GetValue( self ):

        return self.currentData()

class TimestampEditor( QW.QWidget ):
    """Datetime editor with optional fraction + explicit zone (0.8.0).

    The date-time picker shows the wall clock in the *effective zone*:
    the value's own stored zone when it has one, else the global
    display-zone setting (UTC headless). A separate zone choice stores an
    explicit zone with the value ('UTC', 'GMT+3', 'EST', ...); a small
    fraction field ('.ffffff', up to 6 digits) stores microseconds.
    'now' fills the current time in the effective zone.

    Values outside years 1-9999 switch to the raw line edit, which parses
    everything ``KVTypes.ParseTimestampValueFromText`` does (unix seconds
    with fractions, ISO 8601 with offsets / named zones). The editor takes
    and answers full KVValues (a plain int still works and means whole
    seconds without extras).
    """

    valueEdited = QC.Signal()

    def __init__( self, parent ):

        super().__init__( parent )

        self._min_dt = QC.QDateTime( QC.QDate( 1, 1, 1 ), QC.QTime( 0, 0, 0 ), QC.Qt.TimeSpec.UTC )
        self._max_dt = QC.QDateTime( QC.QDate( 9999, 12, 31 ), QC.QTime( 23, 59, 59 ), QC.Qt.TimeSpec.UTC )

        from hx.services.kvmeta import KVTimeZones

        self._zone_choice = _SimpleZoneChoice( self )

        self._zone_choice.addItem( 'no explicit zone (display setting)', None )

        self._zone_choice.addItem( 'UTC', 'UTC' )

        for zone in KVTimeZones.GetNamedZones():

            if zone == 'UTC':

                continue

            self._zone_choice.addItem( zone, zone )

        for gmt in KVTimeZones.GetGMTOffsetChoices():

            self._zone_choice.addItem( gmt, gmt )

        self._zone_choice.SetValue( None )

        self._zone_choice.setToolTip( 'Store an explicit time zone with this value (it is shown with it and round-trips through copy / export). Without one the value renders in the display zone from the kvmeta options.' )

        self._zone_choice.currentIndexChanged.connect( self._ZoneChoiceChanged )

        #

        self._datetime_edit = QW.QDateTimeEdit( self )
        self._datetime_edit.setCalendarPopup( True )
        self._datetime_edit.setDisplayFormat( 'yyyy-MM-dd HH:mm:ss' )

        # the edit itself always runs in utc and holds the zone's wall
        # time; the offset is applied on the way in / out (portable
        # across qt5 / qt6 -- no setOffsetFromUtc / setTimeZone dance)

        self._datetime_edit.setTimeSpec( QC.Qt.TimeSpec.UTC )
        self._datetime_edit.setDateTimeRange( self._min_dt, self._max_dt )
        self._datetime_edit.dateTimeChanged.connect( lambda dt: self.valueEdited.emit() )

        self._now_button = QW.QPushButton( 'now', self )
        self._now_button.setToolTip( 'Set the timestamp to the current time in the effective zone.' )
        self._now_button.clicked.connect( self._NowClicked )

        #

        self._fraction_edit = QW.QLineEdit( self )
        self._fraction_edit.setPlaceholderText( '.ffffff' )
        self._fraction_edit.setFixedWidth( self._fraction_edit.fontMetrics().horizontalAdvance( '0' ) * 10 )
        self._fraction_edit.setToolTip( 'An optional fractional-seconds part, up to 6 digits (milliseconds, microseconds). Empty = no fraction.' )
        self._fraction_edit.textChanged.connect( lambda text: self.valueEdited.emit() )

        self._fraction_label = QW.QLabel( 'fraction', self )

        #

        self._raw_edit = QW.QLineEdit( self )
        self._raw_edit.setPlaceholderText( 'unix seconds (fraction ok) or ISO 8601 (zone kept)' )
        self._raw_edit.textChanged.connect( lambda text: self.valueEdited.emit() )

        self._raw_toggle = QW.QPushButton( 'raw', self )
        self._raw_toggle.setCheckable( True )
        self._raw_toggle.setToolTip( 'Toggle between the date picker and raw entry (unix seconds with fractions / ISO 8601 with zones), for values outside years 1-9999.' )
        self._raw_toggle.toggled.connect( self._RawToggled )

        #

        picker_row = QW.QWidget( self )

        picker_hbox = QW.QHBoxLayout( picker_row )

        picker_hbox.setContentsMargins( 0, 0, 0, 0 )

        picker_hbox.addWidget( self._datetime_edit )
        picker_hbox.addWidget( self._now_button )
        picker_hbox.addStretch( 1 )

        extras_row = QW.QWidget( self )

        extras_hbox = QW.QHBoxLayout( extras_row )

        extras_hbox.setContentsMargins( 0, 0, 0, 0 )

        extras_hbox.addWidget( self._fraction_edit )
        extras_hbox.addWidget( self._fraction_label )
        extras_hbox.addStretch( 1 )
        extras_hbox.addWidget( self._zone_choice )
        extras_hbox.addWidget( self._raw_toggle )

        vbox = QW.QVBoxLayout( self )

        vbox.setContentsMargins( 0, 0, 0, 0 )

        vbox.addWidget( picker_row )
        vbox.addWidget( extras_row )
        vbox.addWidget( self._raw_edit )

        self._ApplyRawMode( False )

        self.setFocusProxy( self._datetime_edit )

    # --- zone handling ---

    def _EffectiveZone( self ) -> str:
        """The zone the picker shows wall time in: the chosen explicit
        zone, else the global display setting."""

        from hx.services.kvmeta import KVTimeZones

        chosen = self._zone_choice.GetValue()

        if isinstance( chosen, str ) and chosen:

            canonical = KVTimeZones.ParseTimeZone( chosen )

            if canonical is not None:

                return canonical

        return KVTimeZones.GetEffectiveZone( None )

    def _ZoneOffsetSeconds( self ) -> int:

        from hx.services.kvmeta import KVTimeZones

        zone = self._EffectiveZone()

        if zone == KVTimeZones.SYSTEM_LOCAL_ZONE:

            return KVTimeZones.GetSystemLocalOffsetSeconds()

        offset = KVTimeZones.GetZoneOffsetSeconds( zone )

        return offset if offset is not None else 0

    def _SetPickerToSeconds( self, seconds: int ) -> None:
        """Show `seconds` in the picker, wall time in the effective zone.

        The edit holds the wall clock as a plain utc QDateTime; the
        zone's offset is added on the way in and subtracted on the way
        out, so the picker needs no zone support at all.
        """

        offset = self._ZoneOffsetSeconds()

        self._datetime_edit.setDateTime(
            QC.QDateTime.fromSecsSinceEpoch( int( seconds ) + offset, QC.Qt.TimeSpec.UTC )
        )

    def _PickerSeconds( self ) -> int:

        return int( self._datetime_edit.dateTime().toSecsSinceEpoch() ) - self._ZoneOffsetSeconds()

    def _ZoneChoiceChanged( self ) -> None:
        """The explicit-zone choice changed. The picker holds the wall
        time as typed and is only re-interpreted under the new offset
        (data-entry semantics -- the fields say what they say, in the
        chosen zone), so the shown time simply stays."""

        self.valueEdited.emit()

    # --- mode handling ---

    def _ApplyRawMode( self, raw: bool ):

        self._raw_edit.setVisible( raw )
        self._datetime_edit.setVisible( not raw )
        self._now_button.setVisible( not raw )
        self._fraction_edit.setVisible( not raw )
        self._fraction_label.setVisible( not raw )
        self._zone_choice.setVisible( not raw )

        if raw:

            self.setFocusProxy( self._raw_edit )

        else:

            self.setFocusProxy( self._datetime_edit )

    def _RawToggled( self, checked: bool ):

        self._ApplyRawMode( checked )

        self.valueEdited.emit()

    def _NowClicked( self ):

        self._raw_toggle.setChecked( False )

        self._SetPickerToSeconds( int( QC.QDateTime.currentDateTimeUtc().toSecsSinceEpoch() ) )

    def _InDateTimeRange( self, raw: int ) -> bool:

        dt = QC.QDateTime.fromSecsSinceEpoch( raw, QC.Qt.TimeSpec.UTC )

        return dt.isValid() and dt >= self._min_dt and dt <= self._max_dt

    # --- fraction ---

    def _FractionMicros( self ):

        text = self._fraction_edit.text().strip().lstrip( '.' )

        if not text:

            return None

        if not text.isdigit() or len( text ) > 6:

            raise KVTypes.KVValueTypeError( "The fraction must be 1-6 digits (e.g. '5' = .500000 seconds)." )

        return int( ( text + '000000' )[ : 6 ] )

    # --- editor interface ---

    def SetValue( self, raw ):
        """Accepts a whole-seconds int (no extras) or a full KVValue."""

        kv_value = raw if isinstance( raw, KVTypes.KVValue ) else KVTypes.KVValue( KVTypes.KVValueType.TIMESTAMP, raw )

        if kv_value.value_type != KVTypes.KVValueType.TIMESTAMP:

            raise KVTypes.KVValueTypeError( 'The timestamp editor only takes timestamp values.' )

        if self._InDateTimeRange( kv_value.value ):

            self._raw_toggle.setChecked( False )

            self._zone_choice.SetValue( kv_value.timestamp_tz )

            self._SetPickerToSeconds( kv_value.value )

            fraction_text = ''

            if kv_value.timestamp_micros is not None:

                fraction_text = f'{kv_value.timestamp_micros:06d}'.rstrip( '0' )

            self._fraction_edit.setText( fraction_text )

        else:

            self._raw_toggle.setChecked( True )

            text = str( kv_value.value )

            if kv_value.timestamp_micros is not None:

                text += f'.{kv_value.timestamp_micros:06d}'.rstrip( '0' )

            if kv_value.timestamp_tz is not None:

                text += f' {kv_value.timestamp_tz}'

            self._raw_edit.setText( text )

    def GetValue( self ) -> KVTypes.KVValue:

        if self._raw_toggle.isChecked():

            text = self._raw_edit.text().strip()

            if text == '':

                raise KVTypes.KVValueTypeError( 'Please enter a timestamp (unix seconds or ISO 8601).' )

            return KVTypes.ParseTimestampValueFromText( text )

        return KVTypes.KVValue(
            KVTypes.KVValueType.TIMESTAMP,
            self._PickerSeconds(),
            timestamp_tz = self._zone_choice.GetValue(),
            timestamp_micros = self._FractionMicros()
        )

    def Clear( self ):

        self._raw_toggle.setChecked( False )

        self._zone_choice.SetValue( None )

        self._SetPickerToSeconds( int( QC.QDateTime.currentDateTimeUtc().toSecsSinceEpoch() ) )

        self._fraction_edit.clear()

        self._raw_edit.clear()

    def IsEmpty( self ) -> bool:

        if not self._raw_toggle.isChecked():

            return False # the picker always holds a value

        return self._raw_edit.text().strip() == ''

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

        editor = self._editors[ kv_value.value_type ]

        if kv_value.value_type == KVTypes.KVValueType.TIMESTAMP:

            # the timestamp editor takes the whole value (zone + fraction)

            editor.SetValue( kv_value )

        else:

            editor.SetValue( kv_value.value )

    def GetValue( self ) -> KVTypes.KVValue:

        value_type = self.GetType()

        editor = self._editors[ value_type ]

        if value_type == KVTypes.KVValueType.TIMESTAMP:

            # already a full KVValue (zone + fraction)

            return editor.GetValue()

        return KVTypes.KVValue( value_type, editor.GetValue() )

    def Clear( self ):

        self._editors[ self.GetType() ].Clear()

    def IsEmpty( self ) -> bool:

        return self._editors[ self.GetType() ].IsEmpty()

    def FocusActiveEditor( self ):

        self.currentWidget().setFocus()
