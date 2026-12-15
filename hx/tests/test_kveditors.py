# Hydrus Extended — WTFPL

"""Unit tests for the type-specialised KVMeta value editors.

These tests do need qtpy + a Qt binding; they run the widgets headless
(QT_QPA_PLATFORM=offscreen) and skip cleanly when Qt is not installed,
so the rest of the suite still runs anywhere.
"""

import os
import unittest

os.environ.setdefault( 'QT_QPA_PLATFORM', 'offscreen' )

try:

    from qtpy import QtWidgets as QW

    QT_AVAILABLE = True

except Exception:

    QT_AVAILABLE = False


if QT_AVAILABLE:

    import datetime
    import uuid as uuid_module

    from hx import HXConstants as HXC
    from hx.services.kvmeta import KVTypes
    from hx.ui import HXKVValueEditors as HXE

    _app = None

    def _GetApp():

        global _app

        if _app is None:

            _app = QW.QApplication.instance() or QW.QApplication( [] )

        return _app


@unittest.skipUnless( QT_AVAILABLE, 'qtpy + Qt not available' )
class TestIntegerEditor( unittest.TestCase ):

    def setUp( self ):

        _GetApp()

    def test_roundtrip_and_steps( self ):

        editor = HXE.IntegerEditor( None )

        editor.SetValue( 42 )
        self.assertEqual( editor.GetValue(), 42 )

        editor.stepBy( 3 )
        self.assertEqual( editor.GetValue(), 45 )

        editor.stepBy( -100 )
        self.assertEqual( editor.GetValue(), -55 )

    def test_full_64_bit_range( self ):

        editor = HXE.IntegerEditor( None )

        editor.SetValue( 2 ** 62 )
        self.assertEqual( editor.GetValue(), 2 ** 62 )

        editor.lineEdit().setText( str( -( 2 ** 63 ) ) )
        self.assertEqual( editor.GetValue(), HXC.INT64_MIN )

    def test_out_of_range_text_is_an_error_not_a_silent_revert( self ):

        # 10**24 parses as an int but does not fit int64 -- GetValue must
        # raise instead of the widget quietly snapping back to the old value

        editor = HXE.IntegerEditor( None )

        editor.SetValue( 10 )
        editor.lineEdit().setText( '9' * 24 )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            editor.GetValue()

    def test_validate_states( self ):

        editor = HXE.IntegerEditor( None )

        self.assertEqual( editor.validate( '123', 3 )[ 0 ].name, 'Acceptable' )
        self.assertEqual( editor.validate( '-12', 3 )[ 0 ].name, 'Acceptable' )
        self.assertEqual( editor.validate( '-', 1 )[ 0 ].name, 'Intermediate' )
        self.assertEqual( editor.validate( 'abc', 1 )[ 0 ].name, 'Invalid' )

    def test_empty( self ):

        editor = HXE.IntegerEditor( None )

        editor.Clear()
        self.assertTrue( editor.IsEmpty() )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            editor.GetValue()


@unittest.skipUnless( QT_AVAILABLE, 'qtpy + Qt not available' )
class TestFloatEditor( unittest.TestCase ):

    def setUp( self ):

        _GetApp()

    def test_roundtrip_and_steps( self ):

        editor = HXE.FloatEditor( None )

        editor.SetValue( 1.5 )
        self.assertEqual( editor.GetValue(), 1.5 )

        editor.stepBy( 2 )
        self.assertEqual( editor.GetValue(), 3.5 )

    def test_scientific_and_huge( self ):

        editor = HXE.FloatEditor( None )

        editor.SetValue( 1e-9 )
        self.assertEqual( editor.GetValue(), 1e-9 )

        editor.SetValue( 1e300 )
        self.assertEqual( editor.GetValue(), 1e300 )

        editor.lineEdit().setText( '2.5e-3' )
        self.assertAlmostEqual( editor.GetValue(), 0.0025 )

    def test_inf_allowed_nan_rejected( self ):

        editor = HXE.FloatEditor( None )

        editor.lineEdit().setText( 'inf' )
        self.assertEqual( editor.GetValue(), float( 'inf' ) )

        editor.lineEdit().setText( 'nan' )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            editor.GetValue()

    def test_adaptive_step( self ):

        editor = HXE.FloatEditor( None )

        editor.SetValue( 5000.0 )
        editor.stepBy( 1 )
        self.assertEqual( editor.GetValue(), 5010.0 )


@unittest.skipUnless( QT_AVAILABLE, 'qtpy + Qt not available' )
class TestBooleanEditor( unittest.TestCase ):

    def setUp( self ):

        _GetApp()

    def test_choice( self ):

        editor = HXE.BooleanEditor( None )

        self.assertIs( editor.GetValue(), True )

        editor.SetValue( False )
        self.assertIs( editor.GetValue(), False )

        editor.Clear()
        self.assertFalse( editor.IsEmpty() )


@unittest.skipUnless( QT_AVAILABLE, 'qtpy + Qt not available' )
class TestTimestampEditor( unittest.TestCase ):

    def setUp( self ):

        _GetApp()

    def test_datetime_mode_roundtrip( self ):

        editor = HXE.TimestampEditor( None )

        editor.SetValue( 0 )
        self.assertFalse( editor._raw_toggle.isChecked() )
        self.assertEqual( editor.GetValue(), KVTypes.KVValue( KVTypes.KVValueType.TIMESTAMP, 0 ) )

        editor.SetValue( 1765440000 )
        self.assertEqual( editor.GetValue().value, 1765440000 )
        self.assertIsNone( editor.GetValue().timestamp_tz )
        self.assertIsNone( editor.GetValue().timestamp_micros )

    def test_out_of_range_switches_to_raw( self ):

        editor = HXE.TimestampEditor( None )

        editor.SetValue( 2 ** 40 )
        self.assertTrue( editor._raw_toggle.isChecked() )
        self.assertEqual( editor.GetValue().value, 2 ** 40 )

        editor.SetValue( HXC.INT64_MIN )
        self.assertEqual( editor.GetValue().value, HXC.INT64_MIN )

    def test_raw_accepts_iso8601( self ):

        editor = HXE.TimestampEditor( None )

        editor._raw_toggle.setChecked( True )
        editor._raw_edit.setText( '2024-01-02 03:04:05' )

        expected = int( datetime.datetime( 2024, 1, 2, 3, 4, 5, tzinfo = datetime.timezone.utc ).timestamp() )

        self.assertEqual( editor.GetValue().value, expected )

        # a zone suffix and a fraction travel with the value now

        editor._raw_edit.setText( '2024-01-02 03:04:05.25 EST' )

        value = editor.GetValue()

        self.assertEqual( value.timestamp_tz, 'EST' )
        self.assertEqual( value.timestamp_micros, 250000 )
        self.assertEqual( value.value, expected + 5 * 3600 )

        editor._raw_edit.setText( '1765440000.5' )

        value = editor.GetValue()

        self.assertEqual( value.value, 1765440000 )
        self.assertEqual( value.timestamp_micros, 500000 )
        self.assertIsNone( value.timestamp_tz )

    def test_now_button( self ):

        editor = HXE.TimestampEditor( None )

        editor._raw_toggle.setChecked( True )
        editor._now_button.click()

        self.assertFalse( editor._raw_toggle.isChecked() )

        nowish = datetime.datetime.now( datetime.timezone.utc ).timestamp()

        self.assertLess( abs( editor.GetValue().value - nowish ), 5 )

    def test_zone_and_fraction_editing( self ):

        editor = HXE.TimestampEditor( None )

        # a value with an explicit zone + fraction prefills both fields

        rich = KVTypes.ParseTimestampValueFromText( '2026-12-11 10:00:00.5 GMT+3' )

        editor.SetValue( rich )

        self.assertEqual( editor._zone_choice.GetValue(), 'GMT+3' )
        self.assertEqual( editor._fraction_edit.text(), '5' )

        value = editor.GetValue()

        self.assertEqual( value, rich )

        # the picker shows the wall time in the value's own zone

        self.assertEqual( editor._datetime_edit.dateTime().toString( 'yyyy-MM-dd HH:mm:ss' ), '2026-12-11 10:00:00' )

        # clearing the zone choice drops the stored zone, keeps the
        # wall time as typed in the display zone (utc headless)

        editor._zone_choice.SetValue( None )

        value = editor.GetValue()

        self.assertIsNone( value.timestamp_tz )
        self.assertEqual( value.timestamp_micros, 500000 )
        self.assertEqual( editor._datetime_edit.dateTime().toString( 'yyyy-MM-dd HH:mm:ss' ), '2026-12-11 10:00:00' )

        # picking a named zone re-expresses the same wall time

        editor._zone_choice.SetValue( 'EST' )

        value = editor.GetValue()

        self.assertEqual( value.timestamp_tz, 'EST' )
        self.assertEqual( editor._datetime_edit.dateTime().toString( 'yyyy-MM-dd HH:mm:ss' ), '2026-12-11 10:00:00' )

        # the fraction field validates

        editor._fraction_edit.setText( '12' )

        self.assertEqual( editor.GetValue().timestamp_micros, 120000 )

        editor._fraction_edit.setText( '' )

        self.assertIsNone( editor.GetValue().timestamp_micros )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            editor._fraction_edit.setText( '1234567' )

            editor.GetValue()

    def test_zone_choice_changed_keeps_wall_time( self ):

        editor = HXE.TimestampEditor( None )

        editor.SetValue( 1796983200 ) # 2026-12-11 10:00:00 utc

        self.assertEqual( editor._datetime_edit.dateTime().toString( 'yyyy-MM-dd HH:mm:ss' ), '2026-12-11 10:00:00' )

        # switching to GMT+3 keeps the wall clock at 10:00 (data-entry
        # semantics: the fields say what they say, in the chosen zone)

        editor._zone_choice.SetValue( 'GMT+3' )

        self.assertEqual( editor._datetime_edit.dateTime().toString( 'yyyy-MM-dd HH:mm:ss' ), '2026-12-11 10:00:00' )

        # and the instant is now 10:00 at +3

        self.assertEqual( editor.GetValue().value, 1796983200 - 3 * 3600 )

    def test_plain_int_set_value_means_no_extras( self ):

        editor = HXE.TimestampEditor( None )

        editor.SetValue( 1796983200 )

        value = editor.GetValue()

        self.assertEqual( value.value, 1796983200 )
        self.assertIsNone( value.timestamp_tz )
        self.assertIsNone( value.timestamp_micros )

    def test_empty_raw( self ):

        editor = HXE.TimestampEditor( None )

        editor._raw_toggle.setChecked( True )
        editor._raw_edit.clear()

        self.assertTrue( editor.IsEmpty() )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            editor.GetValue()


@unittest.skipUnless( QT_AVAILABLE, 'qtpy + Qt not available' )
class TestUuidEditor( unittest.TestCase ):

    def setUp( self ):

        _GetApp()

    def test_roundtrip_generate_garbage( self ):

        editor = HXE.UuidEditor( None )

        u = uuid_module.uuid4()
        editor.SetValue( u )
        self.assertEqual( editor.GetValue(), u )

        editor._generate_button.click()
        self.assertEqual( editor.GetValue().version, 4 )

        editor._edit.setText( 'not-a-uuid' )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            editor.GetValue()


@unittest.skipUnless( QT_AVAILABLE, 'qtpy + Qt not available' )
class TestStringEditor( unittest.TestCase ):

    def setUp( self ):

        _GetApp()

    def test_roundtrip_and_byte_label( self ):

        editor = HXE.StringEditor( None )

        editor.SetValue( 'héllo wörld' )
        self.assertEqual( editor.GetValue(), 'héllo wörld' )
        self.assertIn( 'bytes', editor._byte_label.text() )

        editor.Clear()
        self.assertTrue( editor.IsEmpty() )


@unittest.skipUnless( QT_AVAILABLE, 'qtpy + Qt not available' )
class TestEditorStack( unittest.TestCase ):

    def setUp( self ):

        _GetApp()

    def test_type_switching( self ):

        stack = HXE.KVValueEditorStack( None )

        self.assertEqual( stack.GetType(), KVTypes.KVValueType.INTEGER )

        stack.SetValue( KVTypes.KVValue( KVTypes.KVValueType.TIMESTAMP, 1700000000 ) )
        self.assertEqual( stack.GetType(), KVTypes.KVValueType.TIMESTAMP )
        self.assertEqual( stack.GetValue().value, 1700000000 )

        stack.Clear()
        stack.SetType( KVTypes.KVValueType.STRING )
        self.assertTrue( stack.IsEmpty() )

    def test_every_type_roundtrip( self ):

        stack = HXE.KVValueEditorStack( None )

        cases = [
            ( KVTypes.KVValueType.INTEGER, -123 ),
            ( KVTypes.KVValueType.FLOAT, 3.25 ),
            ( KVTypes.KVValueType.STRING, 'hello' ),
            ( KVTypes.KVValueType.TIMESTAMP, 1700001234 ),
            ( KVTypes.KVValueType.UUID, uuid_module.uuid5( uuid_module.NAMESPACE_DNS, 'test' ) ),
            ( KVTypes.KVValueType.BOOLEAN, False ),
        ]

        for ( value_type, raw ) in cases:

            stack.SetValue( KVTypes.KVValue( value_type, raw ) )

            got = stack.GetValue()

            self.assertEqual( got.value_type, value_type )
            self.assertEqual( got.value, raw )

    def test_value_edited_signal( self ):

        stack = HXE.KVValueEditorStack( None )

        fired = []
        stack.valueEdited.connect( lambda: fired.append( 1 ) )

        stack.SetValue( KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 5 ) )
        stack._editors[ KVTypes.KVValueType.INTEGER ].lineEdit().setText( '6' )

        self.assertGreater( len( fired ), 0 )


if __name__ == '__main__':

    unittest.main()
