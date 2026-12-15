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



class TestTimestampExtras( unittest.TestCase ):
    """The 0.2.0 timestamp extras: explicit stored zones + fractions."""

    def test_extras_validation( self ):

        T = KVTypes.KVValueType.TIMESTAMP

        v = KVTypes.KVValue( T, 100, timestamp_tz='est' )
        self.assertEqual( v.timestamp_tz, 'EST' )

        v = KVTypes.KVValue( T, 100, timestamp_tz='GMT+05:30' )
        self.assertEqual( v.timestamp_tz, 'GMT+5:30' )

        v = KVTypes.KVValue( T, 100, timestamp_micros=250000 )
        self.assertEqual( v.timestamp_micros, 250000 )

        # a zero fraction is normalised away

        v = KVTypes.KVValue( T, 100, timestamp_micros=0 )
        self.assertIsNone( v.timestamp_micros )

        with self.assertRaises( KVTypes.KVValueTypeError ):
            KVTypes.KVValue( T, 100, timestamp_tz='MARS' )

        with self.assertRaises( KVTypes.KVValueTypeError ):
            KVTypes.KVValue( T, 100, timestamp_micros=1000000 )

        with self.assertRaises( KVTypes.KVValueTypeError ):
            KVTypes.KVValue( T, 100, timestamp_micros=True )

        # non-timestamps refuse the extras

        with self.assertRaises( KVTypes.KVValueTypeError ):
            KVTypes.KVValue( KVTypes.KVValueType.INTEGER, 1, timestamp_tz='UTC' )


    def test_instant_equality_ignores_the_zone( self ):

        T = KVTypes.KVValueType.TIMESTAMP

        a = KVTypes.KVValue( T, 1796983200, timestamp_tz='UTC' )
        b = KVTypes.KVValue( T, 1796983200, timestamp_tz='EST' )
        c = KVTypes.KVValue( T, 1796983200 )

        self.assertEqual( a, b )
        self.assertEqual( a, c )
        self.assertEqual( hash( a ), hash( b ) )

        # the fraction is part of the instant

        d = KVTypes.KVValue( T, 1796983200, timestamp_micros=1 )
        self.assertNotEqual( a, d )


    def test_full_parse_shapes( self ):

        T = KVTypes.KVValueType.TIMESTAMP

        cases = {
            '1796947200' : ( 1796947200, None, None ),
            '1796947200.5' : ( 1796947200, None, 500000 ),
            '-100.000001' : ( -100, None, 1 ),
            '2026-12-11' : ( 1796947200, None, None ),
            '2026-12-11 10:00' : ( 1796983200, None, None ),
            '2026-12-11 10:00:00.123' : ( 1796983200, None, 123000 ),
            '2026-12-11T10:00:00Z' : ( 1796983200, 'UTC', None ),
            '2026-12-11 10:00:00+03:00' : ( 1796972400, 'GMT+3', None ),
            '2026-12-11 10:00:00 EST' : ( 1797001200, 'EST', None ),
            '2026-12-11 10:00:00,5 GMT+3' : ( 1796972400, 'GMT+3', 500000 ),
        }

        for ( text, ( seconds, tz, micros ) ) in cases.items():

            parsed = KVTypes.ParseTimestampValueFromText( text )

            self.assertEqual( parsed.value, seconds, text )
            self.assertEqual( parsed.timestamp_tz, tz, text )
            self.assertEqual( parsed.timestamp_micros, micros, text )


    def test_full_parse_same_instant_any_zone( self ):

        v1 = KVTypes.ParseTimestampValueFromText( '2026-12-11 10:00:00 UTC' )
        v2 = KVTypes.ParseTimestampValueFromText( '2026-12-11 13:00:00 GMT+3' )
        v3 = KVTypes.ParseTimestampValueFromText( '2026-12-11 05:00:00 EST' )

        self.assertEqual( v1, v2 )
        self.assertEqual( v1, v3 )


    def test_full_parse_errors( self ):

        for bad in ( '', '   ', 'not a date', '2026-13-45', '2026-12-11 10:00:00 MARS', '1796947200 EST', None, 5 ):

            with self.assertRaises( KVTypes.KVValueTypeError, msg = repr( bad ) ):

                if bad is None or not isinstance( bad, str ):

                    KVTypes.ParseTimestampValueFromText( bad )

                else:

                    KVTypes.ParseTimestampValueFromText( bad )


    def test_legacy_parse_entry_point_still_answers_int( self ):

        # ParseValueFromText keeps its 0.1.0 contract: whole seconds

        T = KVTypes.KVValueType.TIMESTAMP

        self.assertEqual( KVTypes.ParseValueFromText( T, '1796947200' ), 1796947200 )
        self.assertEqual( KVTypes.ParseValueFromText( T, '2026-12-11T10:00:00Z' ), 1796983200 )
        self.assertIsInstance( KVTypes.ParseValueFromText( T, '2026-12-11 10:00:00.5' ), int )


    def test_extras_round_trip_through_sqlite_packing( self ):

        T = KVTypes.KVValueType.TIMESTAMP

        samples = [
            KVTypes.KVValue( T, 1796983200 ),
            KVTypes.KVValue( T, 1796983200, timestamp_tz='UTC' ),
            KVTypes.KVValue( T, 1796983200, timestamp_tz='GMT+3' ),
            KVTypes.KVValue( T, 1796983200, timestamp_tz='EST' ),
            KVTypes.KVValue( T, 1796983200, timestamp_micros=123456 ),
            KVTypes.KVValue( T, -100, timestamp_tz='IST', timestamp_micros=1 ),
        ]

        for kv_value in samples:

            packed = KVTypes.PackValue( kv_value )

            # the extras land in the spare columns of a timestamp row

            if kv_value.timestamp_tz is not None:

                self.assertEqual( packed.value_text, kv_value.timestamp_tz )

            if kv_value.timestamp_micros is not None:

                self.assertEqual( int( packed.value_real ), kv_value.timestamp_micros )

            unpacked = KVTypes.UnpackValue( packed.value_type, packed.value_int, packed.value_real, packed.value_text, packed.value_blob )

            self.assertEqual( unpacked, kv_value )


    def test_old_rows_without_extras_unpack_cleanly( self ):

        # a 0.1.0 row: value_int set, the other columns NULL

        unpacked = KVTypes.UnpackValue( int( KVTypes.KVValueType.TIMESTAMP ), 1796947200, None, None, None )

        self.assertEqual( unpacked.value, 1796947200 )
        self.assertIsNone( unpacked.timestamp_tz )
        self.assertIsNone( unpacked.timestamp_micros )


    def test_json_keeps_plain_ints_and_travels_rich_values( self ):

        T = KVTypes.KVValueType.TIMESTAMP

        # plain stays int (the 0.1.0 json shape)

        plain = KVTypes.KVValue( T, 1796983200 )

        self.assertEqual( KVTypes.ValueToJSONValue( plain ), 1796983200 )

        # rich values travel as ISO 8601 and come back whole

        rich = [
            KVTypes.KVValue( T, 1796983200, timestamp_tz='UTC' ),
            KVTypes.KVValue( T, 1796983200, timestamp_tz='GMT+3' ),
            KVTypes.KVValue( T, 1796983200, timestamp_tz='EST' ),
            KVTypes.KVValue( T, 1796983200, timestamp_micros=123000 ),
            KVTypes.KVValue( T, 1796983200, timestamp_tz='IST', timestamp_micros=5 ),
        ]

        for kv_value in rich:

            json_value = KVTypes.ValueToJSONValue( kv_value )

            self.assertIsInstance( json_value, str )

            restored = KVTypes.JSONValueToValue( T, json_value )

            self.assertEqual( restored, kv_value, json_value )

        # and the reader still accepts the old shapes

        self.assertEqual( KVTypes.JSONValueToValue( T, 1796983200 ).value, 1796983200 )
        self.assertEqual( KVTypes.JSONValueToValue( T, 1796983200.5 ).timestamp_micros, 500000 )


    def test_display_shows_zone_and_fraction( self ):

        T = KVTypes.KVValueType.TIMESTAMP

        self.assertEqual( KVTypes.KVValue( T, 1796947200 ).ToDisplayString(), '2026-12-11 00:00:00 UTC' )
        self.assertEqual( KVTypes.KVValue( T, 1796947200, timestamp_tz='GMT+3' ).ToDisplayString(), '2026-12-11 03:00:00 GMT+3' )
        self.assertEqual( KVTypes.KVValue( T, 1796947200, timestamp_micros=123000 ).ToDisplayString(), '2026-12-11 00:00:00.123 UTC' )
        self.assertEqual( KVTypes.KVValue( T, 1796947200, timestamp_tz='EST', timestamp_micros=5 ).ToDisplayString(), '2026-12-10 19:00:00.000005 EST' )


if __name__ == '__main__':

    unittest.main()
