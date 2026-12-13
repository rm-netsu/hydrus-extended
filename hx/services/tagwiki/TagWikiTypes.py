# Hydrus Extended — WTFPL

"""Types and validation for the TagWiki service.

Pure stdlib (like every hx.services module): the ui layer pre-cleans
tags with hydrus' own HydrusTags helpers where it can, but the storage
layer still validates everything it is handed.

A page is bound to ( tag, tag_service_key ). In upstream hydrus v698 a
"local tag domain" *is* a local tag service (service type HC.LOCAL_TAG),
so the binding key is simply that service's key (bytes like
b'local tags' for 'my tags').
"""

import datetime
import json
import re

from hx import HXConstants as HXC

_WHITESPACE_RUNS = re.compile( r'\s+' )


def TimestampToPretty( timestamp ) -> str:
    """Pure-stdlib pretty timestamp (the dialog layer uses it too)."""

    try:

        dt = datetime.datetime.fromtimestamp( int( timestamp ) )

        return dt.strftime( '%Y-%m-%d %H:%M' )

    except Exception:

        return 'unknown time'


class TagWikiError( Exception ):

    pass


class TagWikiTagError( TagWikiError ):

    pass


class TagWikiFieldError( TagWikiError ):

    pass


def _ContainsControlCharacters( text: str ) -> bool:

    return any( ord( character ) < 32 for character in text )


def CleanAndValidateTag( tag ) -> str:
    """Normalise and check a tag string ('namespace:subtag').

    Rules (mirroring hydrus' basics, stdlib-only):
      * must be text, stripped, lowercased, internal whitespace collapsed
      * 'namespace:subtag'; an empty namespace drops the colon
      * a non-empty subtag is always required
      * no control characters, length <= TAGWIKI_MAX_TAG_LENGTH
    """

    if not isinstance( tag, str ):

        raise TagWikiTagError( 'The tag must be text.' )

    tag = _WHITESPACE_RUNS.sub( ' ', tag ).strip().lower()

    if not tag:

        raise TagWikiTagError( 'The tag is empty.' )

    if len( tag ) > HXC.TAGWIKI_MAX_TAG_LENGTH:

        raise TagWikiTagError( f'The tag is longer than {HXC.TAGWIKI_MAX_TAG_LENGTH} characters.' )

    if _ContainsControlCharacters( tag ):

        raise TagWikiTagError( 'The tag contains control characters.' )

    if ':' in tag:

        ( namespace, subtag ) = tag.split( ':', 1 )

        if not subtag:

            raise TagWikiTagError( 'The tag has a namespace but no subtag.' )

        if not namespace:

            tag = subtag

    return tag


def ValidateServiceKey( service_key ) -> bytes:
    """The local tag domain key this page is bound to."""

    if isinstance( service_key, str ):

        try:

            service_key = bytes.fromhex( service_key )

        except ValueError:

            service_key = service_key.encode( 'utf-8' )

    if not isinstance( service_key, ( bytes, bytearray ) ):

        raise TagWikiError( 'The tag domain key must be bytes.' )

    service_key = bytes( service_key )

    if not service_key:

        raise TagWikiError( 'The tag domain key is empty.' )

    if len( service_key ) > HXC.TAGWIKI_MAX_SERVICE_KEY_BYTES:

        raise TagWikiError( f'The tag domain key is longer than {HXC.TAGWIKI_MAX_SERVICE_KEY_BYTES} bytes.' )

    return service_key


def ValidateTitle( title ) -> str:

    if title is None:

        return ''

    if not isinstance( title, str ):

        raise TagWikiFieldError( 'The title must be text.' )

    title = title.strip()

    if len( title ) > HXC.TAGWIKI_MAX_TITLE_LENGTH:

        raise TagWikiFieldError( f'The title is longer than {HXC.TAGWIKI_MAX_TITLE_LENGTH} characters.' )

    if _ContainsControlCharacters( title ):

        raise TagWikiFieldError( 'The title contains control characters.' )

    return title


def ParseOtherNamesText( text ) -> list:
    """Split the ui's comma-separated 'other names' input into names."""

    if text is None:

        return []

    if not isinstance( text, str ):

        raise TagWikiFieldError( 'Other names must be text.' )

    return [ name.strip() for name in text.split( ',' ) ]


def ValidateOtherNames( names ) -> list:
    """Clean, cap and dedupe a list of other names (aliases)."""

    if names is None:

        return []

    if isinstance( names, str ):

        names = ParseOtherNamesText( names )

    if not isinstance( names, ( list, tuple, set ) ):

        raise TagWikiFieldError( 'Other names must be a list of text.' )

    result: list[ str ] = []
    seen_lowered: set[ str ] = set()

    for name in names:

        if not isinstance( name, str ):

            raise TagWikiFieldError( 'Other names must be text.' )

        name = _WHITESPACE_RUNS.sub( ' ', name ).strip()

        if not name:

            continue

        if len( name ) > HXC.TAGWIKI_MAX_OTHER_NAME_LENGTH:

            raise TagWikiFieldError( f'An other name is longer than {HXC.TAGWIKI_MAX_OTHER_NAME_LENGTH} characters.' )

        if _ContainsControlCharacters( name ):

            raise TagWikiFieldError( 'An other name contains control characters.' )

        # aliases are case-insensitive; keep the first spelling seen

        lowered = name.lower()

        if lowered in seen_lowered:

            continue

        seen_lowered.add( lowered )

        result.append( name )

    if len( result ) > HXC.TAGWIKI_MAX_OTHER_NAMES:

        raise TagWikiFieldError( f'A page can have at most {HXC.TAGWIKI_MAX_OTHER_NAMES} other names.' )

    return result


def ValidateBody( body ) -> str:

    if body is None:

        return ''

    if not isinstance( body, str ):

        raise TagWikiFieldError( 'The page body must be text.' )

    if len( body.encode( 'utf-8' ) ) > HXC.TAGWIKI_MAX_BODY_BYTES:

        raise TagWikiFieldError( f'The page body is larger than {HXC.TAGWIKI_MAX_BODY_BYTES // 1024} KiB.' )

    return body


class TagWikiPage:

    """One wiki page: tag + domain binding + markdown content."""

    __slots__ = ( 'tag', 'tag_service_key', 'title', 'body', 'other_names', 'created', 'modified' )

    def __init__( self, tag, tag_service_key, title, body, other_names, created, modified ):

        self.tag = tag
        self.tag_service_key = tag_service_key
        self.title = title
        self.body = body
        self.other_names = tuple( other_names ) if other_names is not None else ()
        self.created = created
        self.modified = modified


    def GetOtherNames( self ) -> tuple:

        return self.other_names


    def ToExportDict( self ) -> dict:

        return {
            'tag' : self.tag,
            'service_key' : self.tag_service_key.hex(),
            'title' : self.title,
            'body' : self.body,
            'other_names' : list( self.other_names ),
            'created' : self.created,
            'modified' : self.modified,
        }


    @staticmethod
    def FromExportDict( data ) -> 'TagWikiPage':
        """Build a page from an export dict; raises TagWikiError on bad rows."""

        if not isinstance( data, dict ):

            raise TagWikiError( 'A page entry must be an object.' )

        tag = CleanAndValidateTag( data.get( 'tag' ) )
        service_key = ValidateServiceKey( data.get( 'service_key' ) )
        title = ValidateTitle( data.get( 'title' ) )
        body = ValidateBody( data.get( 'body' ) )
        other_names = ValidateOtherNames( data.get( 'other_names' ) )

        try:

            created = int( data.get( 'created', 0 ) )
            modified = int( data.get( 'modified', created ) )

        except ( TypeError, ValueError ):

            raise TagWikiError( 'A page entry has unreadable timestamps.' )

        return TagWikiPage( tag, service_key, title, body, other_names, created, modified )


def ExportDataToJSONString( export_data: dict ) -> str:

    """Pretty-print an ExportAll() dict (used by the ui's export button)."""

    return json.dumps( export_data, ensure_ascii = False, indent = 1, sort_keys = True )
