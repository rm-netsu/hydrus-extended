# Hydrus Extended — WTFPL

"""Tests for hx.services.kvmeta.KVTimeZones (0.2.0)."""

import datetime
import unittest

from hx.services.kvmeta import KVTimeZones


class TestZoneParsing( unittest.TestCase ):

    def test_utc_aliases( self ):

        for text in ( 'UTC', 'utc', 'z', 'Z', 'gmt', 'GMT', '+00:00', '+0000' ):

            self.assertEqual( KVTimeZones.ParseTimeZone( text ), 'UTC', text )


    def test_gmt_offsets( self ):

        cases = {
            'GMT+3' : 'GMT+3',
            'gmt+3' : 'GMT+3',
            'GMT+03:00' : 'GMT+3',
            '+03:00' : 'GMT+3',
            '+0300' : 'GMT+3',
            '+3' : 'GMT+3',
            'GMT-8' : 'GMT-8',
            '-08:00' : 'GMT-8',
            'GMT+5:30' : 'GMT+5:30',
            'GMT+05:30' : 'GMT+5:30',
            '+0530' : 'GMT+5:30',
            'GMT+5:45' : 'GMT+5:45',
            'GMT+14' : 'GMT+14',
            'GMT-12' : 'GMT-12',
        }

        for ( text, expected ) in cases.items():

            self.assertEqual( KVTimeZones.ParseTimeZone( text ), expected, text )


    def test_named_zones( self ):

        self.assertEqual( KVTimeZones.ParseTimeZone( 'EST' ), 'EST' )
        self.assertEqual( KVTimeZones.ParseTimeZone( 'est' ), 'EST' )
        self.assertEqual( KVTimeZones.ParseTimeZone( 'msk' ), 'MSK' )
        self.assertEqual( KVTimeZones.ParseTimeZone( 'JST' ), 'JST' )
        self.assertEqual( KVTimeZones.ParseTimeZone( ' IST ' ), 'IST' )


    def test_offsets_of_zones( self ):

        self.assertEqual( KVTimeZones.GetZoneOffsetSeconds( 'EST' ), -5 * 3600 )
        self.assertEqual( KVTimeZones.GetZoneOffsetSeconds( 'MSK' ), 3 * 3600 )
        self.assertEqual( KVTimeZones.GetZoneOffsetSeconds( 'IST' ), 5 * 3600 + 30 * 60 )
        self.assertEqual( KVTimeZones.GetZoneOffsetSeconds( 'GMT+3' ), 3 * 3600 )
        self.assertEqual( KVTimeZones.GetZoneOffsetSeconds( 'GMT-8' ), -8 * 3600 )
        self.assertEqual( KVTimeZones.GetZoneOffsetSeconds( 'UTC' ), 0 )
        self.assertIsNone( KVTimeZones.GetZoneOffsetSeconds( 'system local' ) )


    def test_rejected_zones( self ):

        for text in ( '', '   ', 'MARS', 'GMT+15', 'GMT-13', 'GMT+', 'GMT', 'GMT+99:00', '+25', 'GMT+3:60', 'EST5', None, 3, 'UTC+3' ):

            # 'GMT' maps to UTC above, and 'UTC+3' is not a thing we accept

            if text == 'GMT':

                continue

            self.assertIsNone( KVTimeZones.ParseTimeZone( text ), repr( text ) )


    def test_named_zone_list_is_sorted_and_choice_lists_exist( self ):

        named = KVTimeZones.GetNamedZones()

        self.assertEqual( named, sorted( named ) )
        self.assertIn( 'EST', named )
        self.assertIn( 'MSK', named )

        gmt_choices = KVTimeZones.GetGMTOffsetChoices()

        self.assertEqual( gmt_choices[ 0 ], 'GMT-12' )
        self.assertEqual( gmt_choices[ -1 ], 'GMT+14' )
        self.assertIn( 'GMT+3', gmt_choices )


    def test_system_local_helpers( self ):

        offset = KVTimeZones.GetSystemLocalOffsetSeconds()

        # whatever this machine is on, it is inside the real bounds

        self.assertGreaterEqual( offset, -12 * 3600 )
        self.assertLessEqual( offset, 14 * 3600 )

        gmt_string = KVTimeZones.GetSystemLocalGMTString()

        self.assertTrue( gmt_string.startswith( 'GMT+' ) or gmt_string.startswith( 'GMT-' ), gmt_string )

        # and the gmt string parses back to the same offset

        self.assertEqual( KVTimeZones.GetZoneOffsetSeconds( gmt_string ), offset )



class TestFormatting( unittest.TestCase ):

    def test_fraction_formatting( self ):

        self.assertEqual( KVTimeZones.FormatFraction( None ), '' )
        self.assertEqual( KVTimeZones.FormatFraction( 0 ), '' )
        self.assertEqual( KVTimeZones.FormatFraction( 123000 ), '.123' )
        self.assertEqual( KVTimeZones.FormatFraction( 100000 ), '.1' )
        self.assertEqual( KVTimeZones.FormatFraction( 123456 ), '.123456' )
        self.assertEqual( KVTimeZones.FormatFraction( 5 ), '.000005' )
        self.assertEqual( KVTimeZones.FormatFraction( 1234567 ), '.999999' ) # clamped


    def test_format_utc_default( self ):

        # 2026-12-11 00:00:00 utc == 1796947200

        self.assertEqual(
            KVTimeZones.FormatTimestamp( 1796947200 ),
            '2026-12-11 00:00:00 UTC'
        )


    def test_format_with_fraction_and_zone( self ):

        self.assertEqual(
            KVTimeZones.FormatTimestamp( 1796947200, 123000, 'UTC' ),
            '2026-12-11 00:00:00.123 UTC'
        )

        self.assertEqual(
            KVTimeZones.FormatTimestamp( 1796947200, 5, 'GMT+3' ),
            '2026-12-11 03:00:00.000005 GMT+3'
        )

        self.assertEqual(
            KVTimeZones.FormatTimestamp( 1796947200, None, 'EST' ),
            '2026-12-10 19:00:00 EST'
        )

        self.assertEqual(
            KVTimeZones.FormatTimestamp( 1796947200, None, 'IST' ),
            '2026-12-11 05:30:00 IST'
        )


    def test_display_zone_global( self ):

        try:

            KVTimeZones.ResetDisplayZoneForTests()

            self.assertEqual( KVTimeZones.GetDisplayZone(), 'utc' )

            self.assertEqual(
                KVTimeZones.FormatTimestamp( 1796947200 ),
                '2026-12-11 00:00:00 UTC'
            )

            KVTimeZones.SetDisplayZone( 'GMT+3' )

            self.assertEqual( KVTimeZones.GetDisplayZone(), 'GMT+3' )

            self.assertEqual(
                KVTimeZones.FormatTimestamp( 1796947200 ),
                '2026-12-11 03:00:00 GMT+3'
            )

            # an explicit display_zone argument wins over the global

            self.assertEqual(
                KVTimeZones.FormatTimestamp( 1796947200, None, None, 'EST' ),
                '2026-12-10 19:00:00 EST'
            )

            # a stored zone wins over everything

            self.assertEqual(
                KVTimeZones.FormatTimestamp( 1796947200, None, 'MSK', 'EST' ),
                '2026-12-11 03:00:00 MSK'
            )

        finally:

            KVTimeZones.ResetDisplayZoneForTests()


    def test_display_zone_system_local( self ):

        try:

            KVTimeZones.SetDisplayZone( KVTimeZones.SYSTEM_LOCAL_ZONE )

            expected = datetime.datetime.fromtimestamp( 1796947200 ).astimezone()

            rendered = KVTimeZones.FormatTimestamp( 1796947200 )

            # same wall clock (up to the zone string, which is the
            # machine's own gmt form)

            self.assertIn( expected.strftime( '%Y-%m-%d %H:%M:%S' ), rendered )

            self.assertTrue( rendered.endswith( KVTimeZones.GetSystemLocalGMTString() ) )

        finally:

            KVTimeZones.ResetDisplayZoneForTests()


    def test_bad_display_zone_falls_back_to_utc( self ):

        try:

            KVTimeZones.SetDisplayZone( 'MARS' )

            self.assertEqual( KVTimeZones.GetDisplayZone(), 'utc' )

            self.assertEqual(
                KVTimeZones.FormatTimestamp( 1796947200 ),
                '2026-12-11 00:00:00 UTC'
            )

        finally:

            KVTimeZones.ResetDisplayZoneForTests()


    def test_huge_seconds_do_not_raise( self ):

        # int64 max would overflow datetime; must fall back to the number

        rendered = KVTimeZones.FormatTimestamp( 2 ** 62 )

        self.assertEqual( rendered, str( 2 ** 62 ) )



class TestEffectiveZone( unittest.TestCase ):

    def test_effective_zone_priority( self ):

        self.assertEqual( KVTimeZones.GetEffectiveZone( None, None ), 'UTC' )
        self.assertEqual( KVTimeZones.GetEffectiveZone( 'EST', None ), 'EST' )
        self.assertEqual( KVTimeZones.GetEffectiveZone( None, 'GMT+3' ), 'GMT+3' )
        self.assertEqual( KVTimeZones.GetEffectiveZone( 'EST', 'GMT+3' ), 'EST' )
        self.assertEqual( KVTimeZones.GetEffectiveZone( 'garbage', 'MSK' ), 'MSK' )



if __name__ == '__main__':

    unittest.main()
