# Hydrus Extended — WTFPL

"""Unit tests for the hx.kvmeta: search predicate grammar and resolver.

KVSearch is pure stdlib, so these run everywhere; the resolver tests
back the `find` callable with a real (temp sqlite) KVStorage database.
"""

import os
import sqlite3
import tempfile
import unittest

from hx.services.kvmeta import KVSearch
from hx.services.kvmeta import KVStorage
from hx.services.kvmeta import KVTypes
from hx.services.kvmeta.KVTypes import KVValueType

def H( i: int ) -> bytes:
    """Deterministic unique test hash: 32 bytes."""

    return i.to_bytes( 32, 'big' )


class TestPredicateGrammar( unittest.TestCase ):

    def test_is_predicate_text( self ):

        self.assertTrue( KVSearch.IsPredicateText( 'hx.kvmeta:rating.score' ) )
        self.assertTrue( KVSearch.IsPredicateText( 'HX.KVMeta:rating.score' ) )
        self.assertTrue( KVSearch.IsPredicateText( '-hx.kvmeta:rating.score' ) )
        self.assertTrue( KVSearch.IsPredicateText( ' - hx.kvmeta:rating.score ' ) )
        self.assertTrue( KVSearch.IsPredicateText( 'hx.kvmeta:' ) )  # prefix only: possible, not valid

        self.assertFalse( KVSearch.IsPredicateText( 'system:everything' ) )
        self.assertFalse( KVSearch.IsPredicateText( 'rating.score' ) )
        self.assertFalse( KVSearch.IsPredicateText( 'hx.kvmeta' ) )  # no trailing colon
        self.assertFalse( KVSearch.IsPredicateText( '' ) )
        self.assertFalse( KVSearch.IsPredicateText( None ) )
        self.assertFalse( KVSearch.IsPredicateText( 42 ) )


    def test_parse_exists( self ):

        spec = KVSearch.ParsePredicateText( 'hx.kvmeta:rating.score' )

        self.assertIsNotNone( spec )
        self.assertEqual( spec.key, 'rating.score' )
        self.assertEqual( spec.operator, 'exists' )
        self.assertIsNone( spec.value_text )
        self.assertTrue( spec.inclusive )
        self.assertEqual( spec.ToCanonicalText(), 'hx.kvmeta:rating.score' )

    def test_parse_normalises_key_and_prefix_case( self ):

        spec = KVSearch.ParsePredicateText( ' HX.KVMeta:Rating.Score ' )

        self.assertEqual( spec.key, 'rating.score' )
        self.assertEqual( spec.ToCanonicalText(), 'hx.kvmeta:rating.score' )

    def test_parse_operators( self ):

        cases = {
            'hx.kvmeta:k=10' : ( '=', '10' ),
            'hx.kvmeta:k!=10' : ( '!=', '10' ),
            'hx.kvmeta:k<10' : ( '<', '10' ),
            'hx.kvmeta:k<=10' : ( '<=', '10' ),
            'hx.kvmeta:k>10' : ( '>', '10' ),
            'hx.kvmeta:k>=10' : ( '>=', '10' ),
        }

        for ( text, ( operator, value_text ) ) in cases.items():

            spec = KVSearch.ParsePredicateText( text )

            self.assertIsNotNone( spec, text )
            self.assertEqual( spec.operator, operator, text )
            self.assertEqual( spec.value_text, value_text, text )
            self.assertTrue( spec.inclusive, text )

    def test_parse_first_operator_wins( self ):

        spec = KVSearch.ParsePredicateText( 'hx.kvmeta:meta.title=a=b<c' )

        self.assertEqual( spec.operator, '=' )
        self.assertEqual( spec.value_text, 'a=b<c' )

    def test_parse_negation( self ):

        spec = KVSearch.ParsePredicateText( '-hx.kvmeta:rating.score=10' )

        self.assertFalse( spec.inclusive )
        self.assertEqual( spec.operator, '=' )
        self.assertEqual( spec.value_text, '10' )
        self.assertEqual( spec.ToCanonicalText(), '-hx.kvmeta:rating.score=10' )

    def test_parse_quotes( self ):

        spec = KVSearch.ParsePredicateText( 'hx.kvmeta:meta.title="hello  world"' )

        self.assertEqual( spec.value_text, 'hello  world' )

        spec = KVSearch.ParsePredicateText( "hx.kvmeta:meta.title='single'" )

        self.assertEqual( spec.value_text, 'single' )

        # unmatched quotes are kept as literal text

        spec = KVSearch.ParsePredicateText( 'hx.kvmeta:meta.title="unclosed' )

        self.assertEqual( spec.value_text, '"unclosed' )

    def test_parse_invalid( self ):

        invalid = [
            '',
            'rating.score',
            'hx.kvmeta:',
            'hx.kvmeta:.starts-with-dot',
            'hx.kvmeta:has space',
            'hx.kvmeta:key=',
            'hx.kvmeta:key=',  # empty value
            'hx.kvmeta:key=   ',
            'hx.kvmeta:key>=not-a-number',
            'hx.kvmeta:key>2026-13-45',  # invalid date, not a number either
            'hx.meta:key',
            '-hx.kvmeta:',
            None,
        ]

        for text in invalid:

            self.assertIsNone( KVSearch.ParsePredicateText( text ), repr( text ) )

    def test_parse_valid_ordering_values( self ):

        for text in ( 'hx.kvmeta:k>=10', 'hx.kvmeta:k>=10.5', 'hx.kvmeta:k>=1e3', 'hx.kvmeta:k>=2026-12-11', 'hx.kvmeta:k>=1765440000' ):

            self.assertIsNotNone( KVSearch.ParsePredicateText( text ), text )

    def test_roundtrip_canonical( self ):

        for text in (
            'hx.kvmeta:rating.score',
            'hx.kvmeta:rating.score=10',
            '-hx.kvmeta:rating.score!=true',
            'hx.kvmeta:shot.date>=2026-12-11',
            'HX.KVMeta:Rating.Score = "Exact  Text"',
        ):

            spec = KVSearch.ParsePredicateText( text )
            reparsed = KVSearch.ParsePredicateText( spec.ToCanonicalText() )

            self.assertEqual( spec, reparsed, text )


class TestCandidates( unittest.TestCase ):

    def test_equality_candidates_multitype( self ):

        spec = KVSearch.ParsePredicateText( 'hx.kvmeta:k=10' )

        candidates = spec.GetEqualityCandidates()

        types = { candidate.value_type for candidate in candidates }

        self.assertIn( KVValueType.INTEGER, types )
        self.assertIn( KVValueType.FLOAT, types )
        self.assertIn( KVValueType.TIMESTAMP, types )
        self.assertIn( KVValueType.STRING, types )
        self.assertNotIn( KVValueType.BOOLEAN, types )  # '10' is not a boolean word
        self.assertNotIn( KVValueType.UUID, types )

        values = { ( candidate.value_type, candidate.value ) for candidate in candidates }

        self.assertIn( ( KVValueType.INTEGER, 10 ), values )
        self.assertIn( ( KVValueType.FLOAT, 10.0 ), values )
        self.assertIn( ( KVValueType.STRING, '10' ), values )

    def test_equality_candidates_string_always( self ):

        spec = KVSearch.ParsePredicateText( 'hx.kvmeta:k=whatever text' )

        candidates = spec.GetEqualityCandidates()

        # only the string reading parses

        self.assertEqual( [ candidate.value_type for candidate in candidates ], [ KVValueType.STRING ] )

    def test_ordering_candidates( self ):

        spec = KVSearch.ParsePredicateText( 'hx.kvmeta:k>=10' )

        types = { candidate.value_type for candidate in spec.GetOrderingCandidates() }

        self.assertIn( KVValueType.INTEGER, types )
        self.assertIn( KVValueType.FLOAT, types )
        self.assertIn( KVValueType.TIMESTAMP, types )
        self.assertNotIn( KVValueType.STRING, types )

        spec = KVSearch.ParsePredicateText( 'hx.kvmeta:k>=2026-12-11' )

        candidates = spec.GetOrderingCandidates()

        self.assertEqual( [ candidate.value_type for candidate in candidates ], [ KVValueType.TIMESTAMP ] )


class TestTestStoredValue( unittest.TestCase ):

    def test_exists( self ):

        spec = KVSearch.ParsePredicateText( 'hx.kvmeta:k' )

        self.assertTrue( spec.TestStoredValue( KVTypes.KVValue( KVValueType.STRING, 'anything' ) ) )

    def test_equality_multitype( self ):

        spec = KVSearch.ParsePredicateText( 'hx.kvmeta:k=10' )

        self.assertTrue( spec.TestStoredValue( KVTypes.KVValue( KVValueType.INTEGER, 10 ) ) )
        self.assertTrue( spec.TestStoredValue( KVTypes.KVValue( KVValueType.FLOAT, 10.0 ) ) )
        self.assertTrue( spec.TestStoredValue( KVTypes.KVValue( KVValueType.STRING, '10' ) ) )
        self.assertFalse( spec.TestStoredValue( KVTypes.KVValue( KVValueType.INTEGER, 11 ) ) )
        self.assertFalse( spec.TestStoredValue( KVTypes.KVValue( KVValueType.STRING, '11' ) ) )

    def test_not_equal( self ):

        spec = KVSearch.ParsePredicateText( 'hx.kvmeta:k!=10' )

        self.assertFalse( spec.TestStoredValue( KVTypes.KVValue( KVValueType.INTEGER, 10 ) ) )
        self.assertFalse( spec.TestStoredValue( KVTypes.KVValue( KVValueType.STRING, '10' ) ) )
        self.assertTrue( spec.TestStoredValue( KVTypes.KVValue( KVValueType.INTEGER, 11 ) ) )
        self.assertTrue( spec.TestStoredValue( KVTypes.KVValue( KVValueType.BOOLEAN, True ) ) )

    def test_ordering_same_type_only( self ):

        spec = KVSearch.ParsePredicateText( 'hx.kvmeta:k>=10' )

        self.assertTrue( spec.TestStoredValue( KVTypes.KVValue( KVValueType.INTEGER, 10 ) ) )
        self.assertTrue( spec.TestStoredValue( KVTypes.KVValue( KVValueType.FLOAT, 10.5 ) ) )
        self.assertFalse( spec.TestStoredValue( KVTypes.KVValue( KVValueType.INTEGER, 9 ) ) )
        self.assertFalse( spec.TestStoredValue( KVTypes.KVValue( KVValueType.STRING, '999' ) ) )  # strings never order-compare


class TestResolveSpecHashes( unittest.TestCase ):

    def setUp( self ):

        self._temp_dir = tempfile.TemporaryDirectory()

        self._db_path = os.path.join( self._temp_dir.name, 'kvmeta.ext-service.db' )

        self._connection = sqlite3.connect( self._db_path )

        KVStorage.InitAndMigrate( self._connection )

        # hash -> { key: ( type, raw value ) }
        self._data = {
            H( 1 ) : { 'rating.score' : ( KVValueType.INTEGER, 10 ), 'meta.title' : ( KVValueType.STRING, 'alpha' ) },
            H( 2 ) : { 'rating.score' : ( KVValueType.INTEGER, 7 ), 'meta.title' : ( KVValueType.STRING, '10' ) },
            H( 3 ) : { 'rating.score' : ( KVValueType.FLOAT, 12.5 ), 'shot.date' : ( KVValueType.TIMESTAMP, 1796947200 ) },  # 2026-12-11 00:00:00 UTC
            H( 4 ) : { 'meta.title' : ( KVValueType.STRING, 'beta' ), 'flag.on' : ( KVValueType.BOOLEAN, True ) },
        }

        for ( hash_bytes, entries ) in self._data.items():

            for ( key, ( value_type, value ) ) in entries.items():

                KVStorage.SetValues( self._connection, ( hash_bytes, ), key, KVTypes.KVValue( value_type, value ) )

    def tearDown( self ):

        self._connection.close()

        self._temp_dir.cleanup()

    def _Find( self, key, operator, kv_value ):

        return KVStorage.FindHashes( self._connection, key, operator, kv_value )

    def _Resolve( self, text ) -> set:

        spec = KVSearch.ParsePredicateText( text )

        self.assertIsNotNone( spec, text )

        return KVSearch.ResolveSpecHashes( spec, self._Find )

    def test_exists( self ):

        self.assertEqual( self._Resolve( 'hx.kvmeta:rating.score' ), { H( 1 ), H( 2 ), H( 3 ) } )
        self.assertEqual( self._Resolve( 'hx.kvmeta:unknown.key' ), set() )

    def test_equals_multitype( self ):

        # integer 10 AND string '10' both match

        self.assertEqual( self._Resolve( 'hx.kvmeta:rating.score=10' ), { H( 1 ) } )
        self.assertEqual( self._Resolve( 'hx.kvmeta:meta.title=10' ), { H( 2 ) } )
        self.assertEqual( self._Resolve( 'hx.kvmeta:meta.title=alpha' ), { H( 1 ) } )
        self.assertEqual( self._Resolve( 'hx.kvmeta:flag.on=true' ), { H( 4 ) } )

    def test_not_equals( self ):

        # every file with rating.score whose value is not 10 in ANY reading

        self.assertEqual( self._Resolve( 'hx.kvmeta:rating.score!=10' ), { H( 2 ), H( 3 ) } )

        # string '10' is one of the readings of '10', so hash 2 is excluded here

        self.assertEqual( self._Resolve( 'hx.kvmeta:meta.title!=10' ), { H( 1 ), H( 4 ) } )

    def test_ordering( self ):

        self.assertEqual( self._Resolve( 'hx.kvmeta:rating.score>=10' ), { H( 1 ), H( 3 ) } )
        self.assertEqual( self._Resolve( 'hx.kvmeta:rating.score>10' ), { H( 3 ) } )
        self.assertEqual( self._Resolve( 'hx.kvmeta:rating.score<10' ), { H( 2 ) } )
        self.assertEqual( self._Resolve( 'hx.kvmeta:shot.date>=1765440000' ), { H( 3 ) } )  # 2025-12-11: earlier than our value
        self.assertEqual( self._Resolve( 'hx.kvmeta:shot.date<1765440000' ), set() )

    def test_ordering_iso_date( self ):

        # 2026-12-11 00:00:00 UTC == 1796947200

        self.assertEqual( self._Resolve( 'hx.kvmeta:shot.date=2026-12-11' ), { H( 3 ) } )
        self.assertEqual( self._Resolve( 'hx.kvmeta:shot.date>=2026-12-11' ), { H( 3 ) } )
        self.assertEqual( self._Resolve( 'hx.kvmeta:shot.date<2026-12-11' ), set() )

    def test_spec_hash_roundtrip_through_storage( self ):

        # the canonical text of a resolved spec must parse back to the same spec

        for text in ( 'hx.kvmeta:rating.score>=8', 'hx.kvmeta:meta.title=beta', '-hx.kvmeta:flag.on=true' ):

            spec = KVSearch.ParsePredicateText( text )

            self.assertEqual( KVSearch.ParsePredicateText( spec.ToCanonicalText() ), spec )


if __name__ == '__main__':

    unittest.main()
