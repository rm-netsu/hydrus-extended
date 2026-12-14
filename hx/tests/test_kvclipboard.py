# Hydrus Extended — WTFPL

"""Tests for the kvmeta clipboard codec (0.7.0), no Qt needed.

Round trips of every value type, the plain-text 'key: value' format
with type inference, and the never-raises problems list.
"""

import unittest
import uuid

from hx.services.kvmeta import KVClipboard
from hx.services.kvmeta.KVTypes import KVValue
from hx.services.kvmeta.KVTypes import KVValueType
from hx.services.kvmeta.KVTypes import KVValueTypeError


def _V( value_type, value ):

    return KVValue( value_type, value )


class TestCopyFormatRoundTrip( unittest.TestCase ):

    def test_every_value_type_survives_the_round_trip( self ):

        entries = [
            ( 'art.integer', _V( KVValueType.INTEGER, 42 ) ),
            ( 'art.negative', _V( KVValueType.INTEGER, -7 ) ),
            ( 'art.string', _V( KVValueType.STRING, 'hello world' ) ),
            ( 'art.string_colon', _V( KVValueType.STRING, 'key: value = x' ) ),
            ( 'art.float', _V( KVValueType.FLOAT, 1.5 ) ),
            ( 'art.timestamp', _V( KVValueType.TIMESTAMP, 1700000000 ) ),
            ( 'art.uuid', _V( KVValueType.UUID, uuid.UUID( '123e4567-e89b-12d3-a456-426614174000' ) ) ),
            ( 'art.boolean', _V( KVValueType.BOOLEAN, True ) ),
            ( 'art.boolean_false', _V( KVValueType.BOOLEAN, False ) ),
        ]

        text = KVClipboard.EntriesToText( entries )

        ( parsed, problems ) = KVClipboard.TextToEntries( text )

        self.assertEqual( problems, [] )

        self.assertEqual( dict( parsed ), dict( entries ) )

    def test_copy_format_is_sorted_readable_json( self ):

        text = KVClipboard.EntriesToText( [ ( 'b.x', _V( KVValueType.INTEGER, 1 ) ), ( 'a.x', _V( KVValueType.INTEGER, 2 ) ) ] )

        # json.loads accepts it, keys are sorted, types are explicit

        import json

        payload = json.loads( text )

        self.assertEqual( list( payload.keys() ), [ 'a.x', 'b.x' ] )

        self.assertEqual( payload[ 'a.x' ], { 'type': 'integer', 'value': 2 } )

    def test_none_values_and_duplicates_are_dropped( self ):

        text = KVClipboard.EntriesToText( [
            ( 'a.x', _V( KVValueType.INTEGER, 1 ) ),
            ( 'a.x', _V( KVValueType.INTEGER, 2 ) ),
            ( 'broken', None ),
        ] )

        import json

        self.assertEqual( json.loads( text ), { 'a.x': { 'type': 'integer', 'value': 2 } } )


class TestTextLineParsing( unittest.TestCase ):

    def test_inference_order( self ):

        ( entries, problems ) = KVClipboard.TextToEntries(
            'i: 42\n'
            'f: 1.5\n'
            'exp: 1e5\n'
            'b: true\n'
            'b2: no\n'
            't: 2024-01-02T03:04:05Z\n'
            'u: 123e4567-e89b-12d3-a456-426614174000\n'
            's: hello world\n'
        )

        self.assertEqual( problems, [] )

        parsed = dict( entries )

        self.assertEqual( parsed[ 'i' ], _V( KVValueType.INTEGER, 42 ) )
        self.assertEqual( parsed[ 'f' ], _V( KVValueType.FLOAT, 1.5 ) )
        self.assertEqual( parsed[ 'exp' ], _V( KVValueType.FLOAT, 100000.0 ) )
        self.assertEqual( parsed[ 'b' ], _V( KVValueType.BOOLEAN, True ) )
        self.assertEqual( parsed[ 'b2' ], _V( KVValueType.BOOLEAN, False ) )
        self.assertEqual( parsed[ 't' ].value_type, KVValueType.TIMESTAMP )
        self.assertEqual( parsed[ 'u' ], _V( KVValueType.UUID, uuid.UUID( '123e4567-e89b-12d3-a456-426614174000' ) ) )
        self.assertEqual( parsed[ 's' ], _V( KVValueType.STRING, 'hello world' ) )

    def test_all_three_separators_and_url_values( self ):

        ( entries, problems ) = KVClipboard.TextToEntries(
            'a.source: https://example.com/x\n'
            'b.source=https://example.com/y\n'
            'c.source\thttps://example.com/z\n'
        )

        self.assertEqual( problems, [] )

        parsed = dict( entries )

        self.assertEqual( parsed[ 'a.source' ], _V( KVValueType.STRING, 'https://example.com/x' ) )
        self.assertEqual( parsed[ 'b.source' ], _V( KVValueType.STRING, 'https://example.com/y' ) )
        self.assertEqual( parsed[ 'c.source' ], _V( KVValueType.STRING, 'https://example.com/z' ) )

    def test_keys_are_normalised_and_duplicates_last_win( self ):

        ( entries, problems ) = KVClipboard.TextToEntries(
            'Art.Source: a\n'
            'ART.SOURCE: b\n'
        )

        self.assertEqual( problems, [] )

        # lowercase normalisation makes both the same key; last wins

        self.assertEqual( entries, [ ( 'art.source', _V( KVValueType.STRING, 'b' ) ) ] )

    def test_bad_lines_become_problems_not_exceptions( self ):

        ( entries, problems ) = KVClipboard.TextToEntries(
            'good.key: 1\n'
            'bad key!: x\n'
            'a line with no separator at all\n'
            'empty.value:\n'
        )

        # the good entry survives

        self.assertEqual( entries, [ ( 'good.key', _V( KVValueType.INTEGER, 1 ) ) ] )

        # and every broken line is reported

        self.assertEqual( len( problems ), 3 )

        self.assertTrue( any( 'bad key' in problem for problem in problems ) )
        self.assertTrue( any( 'no separator' in problem for problem in problems ) )
        self.assertTrue( any( 'empty.value' in problem for problem in problems ) )

    def test_empty_and_whitespace_inputs( self ):

        self.assertEqual( KVClipboard.TextToEntries( '' ), ( [], [] ) )
        self.assertEqual( KVClipboard.TextToEntries( '   \n\n  ' ), ( [], [] ) )
        self.assertEqual( KVClipboard.TextToEntries( None ), ( [], [] ) )


class TestJSONEdgeCases( unittest.TestCase ):

    def test_broken_json_is_a_problem( self ):

        ( entries, problems ) = KVClipboard.TextToEntries( '{ this is not json' )

        self.assertEqual( entries, [] )

        self.assertEqual( len( problems ), 1 )

    def test_json_non_object_is_a_problem( self ):

        ( entries, problems ) = KVClipboard.TextToEntries( '[1, 2, 3]' )

        # does not start with '{', so it goes down the line path and
        # reports it as an unreadable pair

        self.assertEqual( entries, [] )

        self.assertEqual( problems, [ 'cannot read a "key: value" pair from: \'[1, 2, 3]\'' ] )

    def test_json_unknown_type_and_missing_value_are_problems( self ):

        import json

        payload = json.dumps( {
            'good': { 'type': 'integer', 'value': 1 },
            'unknown': { 'type': 'wibble', 'value': 1 },
            'novalue': { 'type': 'integer' },
            'badvalue': { 'type': 'integer', 'value': 'not an int' },
        } )

        ( entries, problems ) = KVClipboard.TextToEntries( payload )

        self.assertEqual( entries, [ ( 'good', _V( KVValueType.INTEGER, 1 ) ) ] )

        self.assertEqual( len( problems ), 3 )

    def test_json_bare_scalars_are_tolerated( self ):

        import json

        payload = json.dumps( {
            'a': 4,
            'b': 'text here',
            'c': True,
        } )

        ( entries, problems ) = KVClipboard.TextToEntries( payload )

        self.assertEqual( problems, [] )

        parsed = dict( entries )

        self.assertEqual( parsed[ 'a' ], _V( KVValueType.INTEGER, 4 ) )
        self.assertEqual( parsed[ 'b' ], _V( KVValueType.STRING, 'text here' ) )
        self.assertEqual( parsed[ 'c' ], _V( KVValueType.BOOLEAN, True ) )

    def test_json_bad_keys_are_problems( self ):

        import json

        payload = json.dumps( { 'UPPER KEY': { 'type': 'string', 'value': 'x' } } )

        ( entries, problems ) = KVClipboard.TextToEntries( payload )

        self.assertEqual( entries, [] )

        self.assertEqual( len( problems ), 1 )


class TestInferValueFromText( unittest.TestCase ):

    def test_string_is_the_fallback( self ):

        value = KVClipboard.InferValueFromText( 'just some words' )

        self.assertEqual( value, _V( KVValueType.STRING, 'just some words' ) )

    def test_integers_beat_booleans_and_timestamps( self ):

        self.assertEqual( KVClipboard.InferValueFromText( '1' ), _V( KVValueType.INTEGER, 1 ) )
        self.assertEqual( KVClipboard.InferValueFromText( '0' ), _V( KVValueType.INTEGER, 0 ) )
        self.assertEqual( KVClipboard.InferValueFromText( '1700000000' ), _V( KVValueType.INTEGER, 1700000000 ) )

    def test_iso_dates_become_timestamps( self ):

        value = KVClipboard.InferValueFromText( '2024-01-02' )

        self.assertEqual( value.value_type, KVValueType.TIMESTAMP )


if __name__ == '__main__':

    unittest.main()
