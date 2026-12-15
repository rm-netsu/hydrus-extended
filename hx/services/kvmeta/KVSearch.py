# Hydrus Extended — WTFPL

"""The `hx.kvmeta:` search predicate grammar (pure stdlib).

These predicates ride along with hydrus `system:` predicates: the patched
`ClientSearchParseSystemPredicates.ParseSystemPredicateStringsToPredicates`
asks HXHooks to try this grammar first, and the patched
`ClientDBFilesQuery.GetHashIdsFromQuery` applies the resulting hash filter
at the end of the search.

Grammar (case of the `hx.kvmeta:` prefix is ignored; the key follows the
normal KVMeta key rules):

    hx.kvmeta:<key>                files that have any value for <key>
    hx.kvmeta:<key>=<value>        value equals <value>
    hx.kvmeta:<key>!=<value>       key exists and value is not <value>
    hx.kvmeta:<key><<value>        ordering over integer/float/timestamp
    hx.kvmeta:<key><=<value>             (also > and >=)
    -hx.kvmeta:<key>...            negation of any of the above

Values are parsed per KVMeta type: for `=`/`!=` every type that parses is
a match candidate (integer, float, boolean, timestamp, uuid, and always
string), so `hx.kvmeta:rating.score=10` matches an integer 10 as well as
a string "10". Ordering operators accept integer, float and timestamp
values (ISO 8601 dates parse as timestamps). A quoted value
("..." or '...') keeps its spaces.
"""

from hx.services.kvmeta import KVTypes
from hx.services.kvmeta.KVTypes import KVValueType

PREDICATE_PREFIX = 'hx.kvmeta:'

OPERATOR_EXISTS = 'exists'
EQUALITY_OPERATORS = ( '=', '!=' )
ORDERING_OPERATORS = ( '<', '<=', '>', '>=' )
ALL_OPERATORS = ( '=', '!=', '<', '<=', '>', '>=' )

# types tried, in order, when parsing a value text for '=' / '!='
EQUALITY_CANDIDATE_TYPES = (
    KVValueType.INTEGER,
    KVValueType.FLOAT,
    KVValueType.BOOLEAN,
    KVValueType.TIMESTAMP,
    KVValueType.UUID,
)

# types tried for the ordering operators
ORDERING_CANDIDATE_TYPES = (
    KVValueType.INTEGER,
    KVValueType.FLOAT,
    KVValueType.TIMESTAMP,
)

_QUOTE_PAIRS = ( ( '"', '"' ), ( "'", "'" ) )


class KVMetaSearchSpec:

    """One parsed `hx.kvmeta:` predicate."""

    __slots__ = ( 'key', 'operator', 'value_text', 'inclusive' )

    def __init__( self, key: str, operator: str, value_text: str | None, inclusive: bool ):

        self.key = key
        self.operator = operator
        self.value_text = value_text
        self.inclusive = inclusive

    def __repr__( self ):

        return f'KVMetaSearchSpec({self.ToCanonicalText()!r})'

    def __eq__( self, other ):

        return isinstance( other, KVMetaSearchSpec ) and self.ToCanonicalText() == other.ToCanonicalText()

    def __hash__( self ):

        return hash( self.ToCanonicalText() )

    def ToCanonicalText( self ) -> str:

        text = PREDICATE_PREFIX + self.key

        if self.value_text is not None:

            text += self.operator + self.value_text

        if not self.inclusive:

            text = '-' + text

        return text

    def GetEqualityCandidates( self ) -> list[ KVTypes.KVValue ]:

        """Every typed value the value_text could mean (for = / !=).

        The plain string reading is always a candidate; the numeric /
        boolean / timestamp / uuid readings are added when they parse.
        """

        candidates = []

        for value_type in EQUALITY_CANDIDATE_TYPES:

            candidate = _TryParse( value_type, self.value_text )

            if candidate is not None:

                candidates.append( candidate )

        candidates.append( KVTypes.KVValue( KVValueType.STRING, self.value_text ) )

        return candidates

    def GetOrderingCandidates( self ) -> list[ KVTypes.KVValue ]:

        candidates = []

        for value_type in ORDERING_CANDIDATE_TYPES:

            candidate = _TryParse( value_type, self.value_text )

            if candidate is not None:

                candidates.append( candidate )

        return candidates

    def TestStoredValue( self, kv_value: KVTypes.KVValue ) -> bool:
        """Test a stored value against this spec.

        Only meaningful for files that DO have the key: all operators
        require the entry to exist (matching KVStorage.FindHashes).
        """

        if self.operator == OPERATOR_EXISTS:

            return True

        elif self.operator == '=':

            return kv_value in self.GetEqualityCandidates()

        elif self.operator == '!=':

            return kv_value not in self.GetEqualityCandidates()

        else:

            for candidate in self.GetOrderingCandidates():

                if candidate.value_type != kv_value.value_type:

                    continue

                if _OrderingHolds( self.operator, _OrderingKey( kv_value ), _OrderingKey( candidate ) ):

                    return True

            return False


def _OrderingKey( kv_value: KVTypes.KVValue ):
    """The comparable of a stored value for ordering.

    Timestamps compare as ( seconds, micros ) so a fraction in the
    predicate threshold matters; every other type compares its raw
    value.
    """

    if kv_value.value_type == KVValueType.TIMESTAMP:

        return ( kv_value.value, kv_value.timestamp_micros or 0 )

    return kv_value.value


def _OrderingHolds( operator: str, stored, threshold ) -> bool:

    try:

        if operator == '<':

            return stored < threshold

        elif operator == '<=':

            return stored <= threshold

        elif operator == '>':

            return stored > threshold

        elif operator == '>=':

            return stored >= threshold

    except TypeError:

        return False

    return False


def _TryParse( value_type: KVValueType, text: str ) -> KVTypes.KVValue | None:

    try:

        if value_type == KVValueType.TIMESTAMP:

            # the full parse: a fraction and/or an explicit zone in the
            # predicate text ('>=2026-12-11 10:00:00.5 EST') travel with
            # the candidate value

            return KVTypes.ParseTimestampValueFromText( text )

        return KVTypes.KVValue( value_type, KVTypes.ParseValueFromText( value_type, text ) )

    except ( KVTypes.KVValueTypeError, ValueError ):

        return None


def _StripQuotes( text: str ) -> str:

    for ( opening, closing ) in _QUOTE_PAIRS:

        if len( text ) >= 2 and text.startswith( opening ) and text.endswith( closing ):

            return text[ 1 : -1 ]

    return text


def _SplitFirstOperator( body: str ) -> tuple[ str | None, int ]:
    """Index and text of the first operator in `body`, or (None, len)."""

    for i in range( len( body ) ):

        two_char = body[ i : i + 2 ]

        if two_char in ( '!=', '<=', '>=' ):

            return ( two_char, i )

        one_char = body[ i ]

        if one_char in ALL_OPERATORS:

            return ( one_char, i )

    return ( None, len( body ) )


def IsPredicateText( text ) -> bool:
    """Cheap check: could this text be an hx.kvmeta: predicate?

    Strips whitespace and one leading '-' (the exclusion prefix) before
    the prefix test; the prefix itself is case-insensitive.
    """

    if not isinstance( text, str ):

        return False

    body = text.strip()

    if body.startswith( '-' ):

        body = body[ 1 : ].lstrip()

    return body.lower().startswith( PREDICATE_PREFIX )


def ParsePredicateText( text ) -> KVMetaSearchSpec | None:
    """Parse `hx.kvmeta:` predicate text; None when it is not one, or
    it is one but malformed (mirrors how invalid system: predicates
    simply do not parse).
    """

    if not isinstance( text, str ):

        return None

    body = text.strip()

    inclusive = True

    if body.startswith( '-' ):

        inclusive = False

        body = body[ 1 : ].lstrip()

    if not body.lower().startswith( PREDICATE_PREFIX ):

        return None

    body = body[ len( PREDICATE_PREFIX ) : ]

    ( operator, operator_index ) = _SplitFirstOperator( body )

    if operator is None:

        key_text = body
        value_text = None
        operator = OPERATOR_EXISTS

    else:

        key_text = body[ : operator_index ]
        value_text = _StripQuotes( body[ operator_index + len( operator ) : ].strip() )

    try:

        key = KVTypes.ValidateAndNormaliseKey( key_text )

    except KVTypes.KVKeyError:

        return None

    if value_text is not None:

        if value_text == '':

            return None

        if operator in ORDERING_OPERATORS:

            # a bad number/date is a typo, not a search -- refuse to parse

            if not _HasOrderingCandidates( key, value_text ):

                return None

    return KVMetaSearchSpec( key, operator, value_text, inclusive )


def _HasOrderingCandidates( key: str, value_text: str ) -> bool:

    # the key is unused today, but a per-key type cache is an obvious
    # future extension point, so keep it in the signature

    for value_type in ORDERING_CANDIDATE_TYPES:

        if _TryParse( value_type, value_text ) is not None:

            return True

    return False


def ResolveSpecHashes( spec: KVMetaSearchSpec, find ) -> set[ bytes ]:
    """Resolve a spec to the set of (32-byte) hashes it matches.

    `find( key, operator, kv_value_or_None ) -> list[ bytes ]` is the
    storage lookup (ServiceKVMeta.FindHashes). The returned set is the
    POSITIVE match; applying spec.inclusive (include / exclude) is the
    caller's job.
    """

    if spec.operator == OPERATOR_EXISTS:

        return set( find( spec.key, OPERATOR_EXISTS, None ) )

    elif spec.operator == '=':

        result = set()

        for candidate in spec.GetEqualityCandidates():

            result.update( find( spec.key, '=', candidate ) )

        return result

    elif spec.operator == '!=':

        # matches files whose value differs from EVERY reading of the text

        candidate_sets = [ set( find( spec.key, '!=', candidate ) ) for candidate in spec.GetEqualityCandidates() ]

        if not candidate_sets:

            return set()

        result = candidate_sets[ 0 ]

        for candidate_set in candidate_sets[ 1 : ]:

            result.intersection_update( candidate_set )

        return result

    else:

        result = set()

        for candidate in spec.GetOrderingCandidates():

            try:

                result.update( find( spec.key, spec.operator, candidate ) )

            except KVTypes.KVValueTypeError:

                pass

        return result
