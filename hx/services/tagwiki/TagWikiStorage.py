# Hydrus Extended — WTFPL

"""The TagWiki sqlite storage layer.

Pure functions over a sqlite3 connection; they are always executed on
the hx db worker thread. Schema v1:

    tagwiki_pages ( tag, tag_service_key, title, body,
                    other_names, created, modified )
        primary key ( tag, tag_service_key ) -- one page per tag per
        local tag domain binding
        index on tag and on tag_service_key

`tag` is a cleaned lowercase 'namespace:subtag' string;
`tag_service_key` is the raw key bytes of the local tag domain (the
local tag service) the page is bound to; `other_names` is a JSON array
of alias strings; `body` is markdown.
"""

import json
import time

from hx import HXConstants as HXC
from hx.framework import HXVersions
from hx.services.tagwiki import TagWikiTypes

SCHEMA_VERSION = 1

SERVICE_NAME = 'tagwiki'
SERVICE_VERSION = '0.3.0'

_PAGE_COLUMNS = 'tag, tag_service_key, title, body, other_names, created, modified'


# --- schema / migrations ---

def _CreateSchemaV1( connection ) -> None:

    connection.execute( '''
        CREATE TABLE IF NOT EXISTS tagwiki_pages (
            tag TEXT NOT NULL,
            tag_service_key BLOB NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            body TEXT NOT NULL DEFAULT '',
            other_names TEXT NOT NULL DEFAULT '[]',
            created INTEGER NOT NULL,
            modified INTEGER NOT NULL,
            PRIMARY KEY ( tag, tag_service_key )
        );
    ''' )

    connection.execute( 'CREATE INDEX IF NOT EXISTS tagwiki_pages_tag ON tagwiki_pages ( tag );' )

    connection.execute( 'CREATE INDEX IF NOT EXISTS tagwiki_pages_service ON tagwiki_pages ( tag_service_key );' )


def GetMigrations() -> tuple:

    return (
        ( 1, _CreateSchemaV1 ),
    )


def InitAndMigrate( connection ) -> dict:

    """Run the shared migration runner for the tagwiki service."""

    class _ServiceShim:

        SERVICE_NAME = SERVICE_NAME
        SERVICE_VERSION = SERVICE_VERSION
        SCHEMA_VERSION = SCHEMA_VERSION

        @classmethod
        def GetMigrations( cls ):

            return GetMigrations()

        @classmethod
        def GetServiceInfoExtra( cls ):

            return { 'description' : 'per-tag wiki pages (markdown), bound to local tag domains' }

    return HXVersions.RunServiceMigrations( connection, _ServiceShim )


# --- internal helpers ---

def _RowToPage( row ) -> TagWikiTypes.TagWikiPage:

    ( tag, service_key, title, body, other_names_json, created, modified ) = row

    try:

        other_names = json.loads( other_names_json )

        if not isinstance( other_names, list ):

            other_names = []

    except ValueError:

        other_names = []

    return TagWikiTypes.TagWikiPage( tag, bytes( service_key ), title, body, other_names, created, modified )


def _EscapeLike( text: str ) -> str:

    return text.replace( '\\', '\\\\' ).replace( '%', '\\%' ).replace( '_', '\\_' )


def _ChunkSequence( sequence, chunk_size ):

    sequence = list( sequence )

    for i in range( 0, len( sequence ), chunk_size ):

        yield sequence[ i : i + chunk_size ]


# --- reads ---

def GetPage( connection, tag: str, tag_service_key: bytes ) -> TagWikiTypes.TagWikiPage | None:

    row = connection.execute(
        f'SELECT {_PAGE_COLUMNS} FROM tagwiki_pages WHERE tag = ? AND tag_service_key = ?;',
        ( tag, bytes( tag_service_key ) )
    ).fetchone()

    if row is None:

        return None

    return _RowToPage( row )


def GetBindingsForTag( connection, tag: str ) -> dict:
    """Every binding of this tag: { tag_service_key(bytes): TagWikiPage }."""

    result: dict[ bytes, TagWikiTypes.TagWikiPage ] = {}

    for row in connection.execute(
        f'SELECT {_PAGE_COLUMNS} FROM tagwiki_pages WHERE tag = ?;',
        ( tag, )
    ):

        page = _RowToPage( row )

        result[ page.tag_service_key ] = page

    return result


def SearchPages( connection, tag_service_key = None, search_text = '', limit = HXC.TAGWIKI_SEARCH_LIMIT ) -> list:
    """Pages for one domain (or every domain when the key is None),
    optionally filtered by a substring over tag, title, other names and
    body. Returns TagWikiPage sorted by tag."""

    conditions = []
    parameters: list = []

    if tag_service_key is not None:

        conditions.append( 'tag_service_key = ?' )
        parameters.append( bytes( tag_service_key ) )

    search_text = ( search_text or '' ).strip()

    if search_text:

        like = f'%{_EscapeLike( search_text )}%'

        conditions.append(
            "( tag LIKE ? ESCAPE '\\' OR title LIKE ? ESCAPE '\\' OR "
            "other_names LIKE ? ESCAPE '\\' OR body LIKE ? ESCAPE '\\' )"
        )

        parameters.extend( [ like, like, like, like ] )

    if limit is None or limit <= 0:

        limit = HXC.TAGWIKI_SEARCH_LIMIT

    sql = f'SELECT {_PAGE_COLUMNS} FROM tagwiki_pages'

    if conditions:

        sql += ' WHERE ' + ' AND '.join( conditions )

    sql += ' ORDER BY tag COLLATE NOCASE, tag_service_key LIMIT ?;'
    parameters.append( int( limit ) )

    return [ _RowToPage( row ) for row in connection.execute( sql, parameters ) ]


def GetDomainStats( connection ) -> dict:
    """{ tag_service_key(bytes): number of pages } for every bound domain."""

    return {
        bytes( service_key ) : count
        for ( service_key, count ) in connection.execute(
            'SELECT tag_service_key, COUNT( * ) FROM tagwiki_pages GROUP BY tag_service_key;'
        )
    }


def GetServiceKeysWithPages( connection ) -> set:

    return {
        bytes( service_key )
        for ( service_key, ) in connection.execute(
            'SELECT DISTINCT tag_service_key FROM tagwiki_pages;'
        )
    }


def GetStats( connection ) -> dict:

    ( num_pages, ) = connection.execute( 'SELECT COUNT( * ) FROM tagwiki_pages;' ).fetchone()
    ( num_domains, ) = connection.execute( 'SELECT COUNT( DISTINCT tag_service_key ) FROM tagwiki_pages;' ).fetchone()
    ( num_tags, ) = connection.execute( 'SELECT COUNT( DISTINCT tag ) FROM tagwiki_pages;' ).fetchone()

    return {
        'num_pages' : num_pages,
        'num_domains' : num_domains,
        'num_tags' : num_tags,
    }


# --- writes ---

def SetPage( connection, tag: str, tag_service_key: bytes, title: str, body: str, other_names, now = None ) -> TagWikiTypes.TagWikiPage:
    """Insert or update the ( tag, domain ) page. Returns the stored page."""

    tag = TagWikiTypes.CleanAndValidateTag( tag )
    tag_service_key = TagWikiTypes.ValidateServiceKey( tag_service_key )
    title = TagWikiTypes.ValidateTitle( title )
    body = TagWikiTypes.ValidateBody( body )
    other_names = TagWikiTypes.ValidateOtherNames( other_names )

    if now is None:

        now = int( time.time() )

    connection.execute(
        '''
        INSERT INTO tagwiki_pages ( tag, tag_service_key, title, body, other_names, created, modified )
        VALUES ( ?, ?, ?, ?, ?, ?, ? )
        ON CONFLICT ( tag, tag_service_key ) DO UPDATE SET
            title = excluded.title,
            body = excluded.body,
            other_names = excluded.other_names,
            modified = excluded.modified;
        ''',
        ( tag, tag_service_key, title, body, json.dumps( other_names, ensure_ascii = False ), now, now )
    )

    page = GetPage( connection, tag, tag_service_key )

    assert page is not None

    return page


def DeletePages( connection, pairs ) -> int:
    """Delete pages for ( tag, tag_service_key ) pairs. Returns rows deleted."""

    deleted = 0

    for chunk in _ChunkSequence( pairs, HXC.KV_WRITE_BATCH_SIZE ):

        conditions = []
        parameters: list = []

        for ( tag, tag_service_key ) in chunk:

            conditions.append( '( tag = ? AND tag_service_key = ? )' )
            parameters.extend( [ tag, bytes( tag_service_key ) ] )

        cursor = connection.execute(
            'DELETE FROM tagwiki_pages WHERE ' + ' OR '.join( conditions ) + ';',
            parameters
        )

        deleted += cursor.rowcount

    return deleted


def PurgeOrphanServiceKeys( connection, existing_service_keys ) -> int:
    """Delete every page whose domain no longer exists. Returns rows deleted."""

    existing = { bytes( key ) for key in existing_service_keys }

    if not existing:

        cursor = connection.execute( 'DELETE FROM tagwiki_pages;' )

        return cursor.rowcount

    deleted = 0

    for chunk in _ChunkSequence( existing, 500 ):

        placeholders = ', '.join( '?' * len( chunk ) )

        cursor = connection.execute(
            f'DELETE FROM tagwiki_pages WHERE tag_service_key NOT IN ( {placeholders} );',
            [ bytes( key ) for key in chunk ]
        )

        deleted += cursor.rowcount

    return deleted


# --- export / import ---

EXPORT_VERSION = 1


def ExportAll( connection ) -> dict:

    """Returns { 'tagwiki': version, 'pages': [ page export dicts ] }."""

    pages = [
        _RowToPage( row ).ToExportDict()
        for row in connection.execute( f'SELECT {_PAGE_COLUMNS} FROM tagwiki_pages ORDER BY tag, tag_service_key;' )
    ]

    return { 'tagwiki' : EXPORT_VERSION, 'pages' : pages }


def ImportData( connection, data: dict ) -> dict:
    """Import an ExportAll()-style dict. Returns counters."""

    imported_pages = 0
    skipped_rows = 0

    if not isinstance( data, dict ):

        raise TagWikiTypes.TagWikiError( 'This file does not look like a tagwiki export.' )

    raw_pages = data.get( 'pages' )

    if raw_pages is None:

        # tolerate a legacy/flat { tag: [ pages ] } shape? no -- keep it
        # strict, the export format is versioned

        raise TagWikiTypes.TagWikiError( 'This file does not look like a tagwiki export (no "pages" list).' )

    if not isinstance( raw_pages, list ):

        raise TagWikiTypes.TagWikiError( 'This file does not look like a tagwiki export (pages is not a list).' )

    for raw_page in raw_pages:

        try:

            page = TagWikiTypes.TagWikiPage.FromExportDict( raw_page )

        except TagWikiTypes.TagWikiError:

            skipped_rows += 1

            continue

        SetPage(
            connection,
            page.tag, page.tag_service_key, page.title, page.body,
            page.other_names, now = page.modified or page.created or None
        )

        imported_pages += 1

    return { 'imported_pages' : imported_pages, 'skipped_rows' : skipped_rows }
