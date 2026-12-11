# Hydrus Extended — WTFPL

import datetime
import math
import uuid

import unittest

from hx.services.kvmeta import KVTypes


class TestKeys( unittest.TestCase ):

    def test_valid( self ):

        self.assertEqual( KVTypes.ValidateAndNormaliseKey( 'a' ), 'a' )
        self.assertEqual( KVTypes.ValidateAndNormaliseKey( 'A.B' ), 'a.b' )
        self.assertEqual( KVTypes.ValidateAndNormaliseKey( ' domain.sub-domain.property.specific ' ), 'domain.sub-domain.property.specific' )
        self.assertEqual( KVTypes.ValidateAndNormaliseKey( 'x_1.y-2.z9' ), 'x_1.y-2.z9' )

    def test_invalid( self ):

        for bad in (
            '', '   ', '.a', 'a.', 'a..b', 'a b', 'A B'.lower() + '!', 'ä',
            'a' * 513, '.'.join( [ 'a' ] * 17 ), 'hx.reserved'
        ):

            with self.assertRaises( KVTypes.KVKeyError, msg = f'expected KVKeyError for {bad!r}' ):

                KVTypes.ValidateAndNormaliseKey( bad )

        with self.assertRaises( KVTypes.KVKeyError ):

            KVTypes.ValidateAndNormaliseKey( 42 )


class TestValues( unittest.TestCase ):

    def test_integer( self ):

        self.assertEqual( KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 5 ).value, 5 )

        for bad in ( 2 ** 63, -( 2 ** 63 ) - 1, 1.5, '5', True ):

            with self.assertRaises( KVTypes.KVValueTypeError ):

                KVTypes.KVValue( KVTypes.KVValueType.INTEGER, bad )

        self.assertEqual( KVTypes.KVValue( KVTypes.KVValueType.INTEGER, -( 2 ** 63 ) ).value, -( 2 ** 63 ) )

    def test_string( self ):

        self.assertEqual( KVTypes.KVValue( KVTypes.KVValueType.STRING, 'hello' ).value, 'hello' )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            KVTypes.KVValue( KVTypes.KVValueType.STRING, 123 )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            KVTypes.KVValue( KVTypes.KVValueType.STRING, 'x' * 262145 )

        KVTypes.KVValue( KVTypes.KVValueType.STRING, 'x' * 262144 )

    def test_float( self ):

        self.assertEqual( KVTypes.KVValue( KVTypes.KVValueType.FLOAT, 1.25 ).value, 1.25 )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            KVTypes.KVValue( KVTypes.KVValueType.FLOAT, float( 'nan' ) )

        KVTypes.KVValue( KVTypes.KVValueType.FLOAT, float( 'inf' ) )
        KVTypes.KVValue( KVTypes.KVValueType.FLOAT, 3 )  # ints coerce

    def test_timestamp( self ):

        self.assertEqual( KVTypes.KVValue( KVTypes.KVValueType.TIMESTAMP, 1234567890 ).value, 1234567890 )

        for bad in ( 1.5, 'x', True ):

            with self.assertRaises( KVTypes.KVValueTypeError ):

                KVTypes.KVValue( KVTypes.KVValueType.TIMESTAMP, bad )

    def test_uuid( self ):

        u = uuid.uuid4()

        self.assertEqual( KVTypes.KVValue( KVTypes.KVValueType.UUID, u ).value, u )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            KVTypes.KVValue( KVTypes.KVValueType.UUID, str( u ) )

    def test_boolean( self ):

        self.assertIs( KVTypes.KVValue( KVTypes.KVValueType.BOOLEAN, True ).value, True )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            KVTypes.KVValue( KVTypes.KVValueType.BOOLEAN, 1 )


class TestParseFromText( unittest.TestCase ):

    def test_integer( self ):

        self.assertEqual( KVTypes.ParseValueFromText( KVTypes.KVValueType.INTEGER, ' 42 ' ), 42 )
        self.assertEqual( KVTypes.ParseValueFromText( KVTypes.KVValueType.INTEGER, '-7' ), -7 )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            KVTypes.ParseValueFromText( KVTypes.KVValueType.INTEGER, '12.5' )

    def test_float( self ):

        self.assertEqual( KVTypes.ParseValueFromText( KVTypes.KVValueType.FLOAT, '1.5' ), 1.5 )
        self.assertEqual( KVTypes.ParseValueFromText( KVTypes.KVValueType.FLOAT, '1e10' ), 1e10 )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            KVTypes.ParseValueFromText( KVTypes.KVValueType.FLOAT, 'nan' )

    def test_boolean( self ):

        for text in ( 'true', 'TRUE', 'yes', 'on', '1' ):

            self.assertIs( KVTypes.ParseValueFromText( KVTypes.KVValueType.BOOLEAN, text ), True )

        for text in ( 'false', 'No', 'OFF', '0' ):

            self.assertIs( KVTypes.ParseValueFromText( KVTypes.KVValueType.BOOLEAN, text ), False )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            KVTypes.ParseValueFromText( KVTypes.KVValueType.BOOLEAN, 'maybe' )

    def test_timestamp( self ):

        self.assertEqual( KVTypes.ParseValueFromText( KVTypes.KVValueType.TIMESTAMP, '1234567890' ), 1234567890 )

        parsed = KVTypes.ParseValueFromText( KVTypes.KVValueType.TIMESTAMP, '2026-12-11 00:00:00+00:00' )
        self.assertIsInstance( parsed, int )

        parsed_date_only = KVTypes.ParseValueFromText( KVTypes.KVValueType.TIMESTAMP, '2026-12-11' )
        self.assertEqual( parsed_date_only, parsed )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            KVTypes.ParseValueFromText( KVTypes.KVValueType.TIMESTAMP, 'not a date' )

    def test_uuid( self ):

        u = uuid.uuid4()

        self.assertEqual( KVTypes.ParseValueFromText( KVTypes.KVValueType.UUID, str( u ) ), u )
        self.assertEqual( KVTypes.ParseValueFromText( KVTypes.KVValueType.UUID, str( u ).upper() ), u )

        with self.assertRaises( KVTypes.KVValueTypeError ):

            KVTypes.ParseValueFromText( KVTypes.KVValueType.UUID, 'nope' )


class TestPackUnpack( unittest.TestCase ):

    def test_round_trip( self ):

        samples = [
            ( KVTypes.KVValueType.INTEGER, 123456789123 ),
            ( KVTypes.KVValueType.INTEGER, -1 ),
            ( KVTypes.KVValueType.STRING, 'hello wörld' ),
            ( KVTypes.KVValueType.FLOAT, 3.141592653589793 ),
            ( KVTypes.KVValueType.FLOAT, float( 'inf' ) ),
            ( KVTypes.KVValueType.TIMESTAMP, 1765440000 ),
            ( KVTypes.KVValueType.UUID, uuid.uuid4() ),
            ( KVTypes.KVValueType.BOOLEAN, False ),
        ]

        for ( value_type, value ) in samples:

            kv_value = KVTypes.KVValue( value_type, value )

            packed = KVTypes.PackValue( kv_value )

            unpacked = KVTypes.UnpackValue( packed.value_type, packed.value_int, packed.value_real, packed.value_text, packed.value_blob )

            self.assertEqual( unpacked, kv_value, f'round trip failed for {value_type}' )


class TestJSON( unittest.TestCase ):

    def test_round_trip( self ):

        u = uuid.uuid4()

        samples = [
            KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 7 ),
            KVTypes.KVValue( KVTypes.KVValueType.STRING, 'a string' ),
            KVTypes.KVValue( KVTypes.KVValueType.FLOAT, 2.5 ),
            KVTypes.KVValue( KVTypes.KVValueType.TIMESTAMP, 1765440000 ),
            KVTypes.KVValue( KVTypes.KVValueType.UUID, u ),
            KVTypes.KVValue( KVTypes.KVValueType.BOOLEAN, True ),
        ]

        for kv_value in samples:

            json_value = KVTypes.ValueToJSONValue( kv_value )

            restored = KVTypes.JSONValueToValue( kv_value.value_type, json_value )

            self.assertEqual( restored, kv_value )


if __name__ == '__main__':

    unittest.main()
