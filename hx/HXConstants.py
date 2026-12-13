# Hydrus Extended — WTFPL

"""Shared constants for the Hydrus Extended layer."""

INT64_MIN = -( 2 ** 63 )
INT64_MAX = ( 2 ** 63 ) - 1

# every ext-service stores its data in its own sqlite file:
#   <service_name>.ext-service.db
# the framework itself (service registry, global flags) uses:
#   hx.ext-service.db
EXT_SERVICE_DB_SUFFIX = '.ext-service.db'
FRAMEWORK_SERVICE_NAME = 'hx'
FRAMEWORK_DB_FILENAME = FRAMEWORK_SERVICE_NAME + EXT_SERVICE_DB_SUFFIX

def ExtServiceDBFilename( service_name: str ) -> str:

    return service_name + EXT_SERVICE_DB_SUFFIX


# --- kvmeta limits (0.1.0) ---

# keys look like 'domain.sub-domain.property.specific'
KEY_SEGMENT_LIMIT = 16
KEY_TOTAL_LENGTH_LIMIT = 512
KEY_SEGMENT_LENGTH_LIMIT = 128

# utf-8 byte length cap for a single string value
KV_STRING_MAX_BYTES = 262144

# safety cap of distinct keys per single file
KV_MAX_KEYS_PER_FILE = 4096

# top segments reserved for the framework itself
RESERVED_KEY_PREFIXES = ( 'hx.', )

# how many hashes a single write job may touch before it is split
KV_WRITE_BATCH_SIZE = 512

# --- tagwiki limits (0.1.0) ---

# a wiki page is bound to ( tag, tag service key ); tags are cleaned
# lowercase 'namespace:subtag' strings, service keys are the local tag
# domain (local tag service) keys
TAGWIKI_MAX_TAG_LENGTH = 1024
TAGWIKI_MAX_SERVICE_KEY_BYTES = 64

TAGWIKI_MAX_TITLE_LENGTH = 512
TAGWIKI_MAX_OTHER_NAME_LENGTH = 256
TAGWIKI_MAX_OTHER_NAMES = 64

# utf-8 byte length cap for one markdown body
TAGWIKI_MAX_BODY_BYTES = 1048576

# safety cap for search results / list widgets
TAGWIKI_SEARCH_LIMIT = 1000

# sqlite pragmas used for all ext-service connections
SQLITE_PRAGMAS = (
    ( 'journal_mode', 'WAL' ),
    ( 'synchronous', 'NORMAL' ),
    ( 'foreign_keys', 'ON' ),
    ( 'busy_timeout', '15000' ),
)
