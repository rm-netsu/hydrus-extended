#!/usr/bin/env python3
# Hydrus Extended — WTFPL

"""KVMeta command line tool (works without the gui and without hydrus running).

Operates on `<db_dir>/kvmeta.ext-service.db`. The client must NOT be
running while you write with this tool (sqlite would still allow it, but
the running client's caches would go stale).

Examples:
    python tools/kvmeta_cli.py --db-dir db info
    python tools/kvmeta_cli.py --db-dir db keys
    python tools/kvmeta_cli.py --db-dir db keys --prefix rating
    python tools/kvmeta_cli.py --db-dir db dump --hash <64-hex>
    python tools/kvmeta_cli.py --db-dir db set --hash <64-hex> --key rating.score --type integer --value 10
    python tools/kvmeta_cli.py --db-dir db set --hash <64-hex> --key meta.title --type string --value "a title"
    python tools/kvmeta_cli.py --db-dir db remove --hash <64-hex> --key rating.score
    python tools/kvmeta_cli.py --db-dir db find --key rating.score --op '>=10'
    python tools/kvmeta_cli.py --db-dir db values --key rating.score
    python tools/kvmeta_cli.py --db-dir db export --path kvmeta.json
    python tools/kvmeta_cli.py --db-dir db import --path kvmeta.json
    python tools/kvmeta_cli.py --db-dir db purge-orphans --client-db-dir db
"""

import argparse
import json
import os
import sqlite3
import sys

sys.path.insert( 0, os.path.dirname( os.path.dirname( os.path.abspath( __file__ ) ) ) )

from hx.services.kvmeta import KVStorage  # noqa: E402
from hx.services.kvmeta import KVTypes  # noqa: E402


def GetConnection( args ) -> sqlite3.Connection:

    db_path = os.path.join( args.db_dir, 'kvmeta.ext-service.db' )

    if not os.path.exists( db_path ):

        print( f'no kvmeta database at {db_path}' )
        print( '(it is created by the Hydrus Extended client on first launch)' )

        sys.exit( 1 )

    connection = sqlite3.connect( db_path, timeout = 15 )

    connection.execute( 'PRAGMA journal_mode = WAL;' )

    return connection


def ParseHash( hash_text: str ) -> bytes:

    try:

        hash_bytes = bytes.fromhex( hash_text )

    except ValueError:

        raise SystemExit( f'could not parse {hash_text!r} as hex' )

    if len( hash_bytes ) != 32:

        raise SystemExit( 'expected a 64-character sha256 hex string' )

    return hash_bytes


def ParseOperatorValue( operator_text: str ):

    """'10', '>=10', '=hello', '!=' ... -> ( operator, raw_text_or_None )"""

    if operator_text == 'exists':

        return 'exists', None

    for operator in ( '>=', '<=', '!=', '>', '<', '=' ):

        if operator_text.startswith( operator ):

            return operator, operator_text[ len( operator ) : ]

    return '=', operator_text


def CmdInfo( args ):

    connection = GetConnection( args )

    try:

        info = KVStorage.InitAndMigrate( connection )

        for ( name, value ) in sorted( info.items() ):

            print( f'{name}: {value}' )

        stats = KVStorage.GetStats( connection )

        print( f"keys: {stats['num_keys']}" )
        print( f"files with metadata: {stats['num_files']}" )
        print( f"entries: {stats['num_entries']}" )

    finally:

        connection.close()


def CmdKeys( args ):

    connection = GetConnection( args )

    try:

        prefix = args.prefix.strip().lower() if args.prefix else None

        if prefix:

            prefix = KVTypes.ValidateAndNormaliseKey( prefix )

        for stats in KVStorage.ListKeyStats( connection, prefix = prefix ):

            types = ','.join( sorted( KVTypes.TYPE_NAME_LOOKUP[ t ] for t in stats.types ) )

            print( f"{stats.key}\t{types}\t{stats.file_count} file(s)\t{stats.distinct_values} distinct" )

    finally:

        connection.close()


def CmdDump( args ):

    connection = GetConnection( args )

    try:

        hash_bytes = ParseHash( args.hash )

        values = KVStorage.GetAllForHash( connection, hash_bytes )

        if not values:

            print( 'no kvmeta entries for this file' )

            return

        for ( key, kv_value ) in sorted( values.items() ):

            print( f'{key}\t{kv_value.GetTypeString()}\t{kv_value.ToDisplayString()}' )

    finally:

        connection.close()


def CmdSet( args ):

    connection = GetConnection( args )

    try:

        hash_bytes = ParseHash( args.hash )
        key = KVTypes.ValidateAndNormaliseKey( args.key )

        type_name = args.type.strip().lower()

        if type_name not in KVTypes.NAME_TYPE_LOOKUP:

            raise SystemExit( f'unknown type {args.type!r}; expected one of: {", ".join( KVTypes.GetTypeNames() )}' )

        value_type = KVTypes.NAME_TYPE_LOOKUP[ type_name ]

        if value_type == KVTypes.KVValueType.TIMESTAMP:

            # the full parse: fractions and explicit zones
            # ('2026-12-11 10:00:00.5 EST') survive the CLI too

            kv_value = KVTypes.ParseTimestampValueFromText( args.value )

        else:

            kv_value = KVTypes.KVValue( value_type, KVTypes.ParseValueFromText( value_type, args.value ) )

        with connection:

            KVStorage.SetValues( connection, ( hash_bytes, ), key, kv_value )

        print( f'set {key} = {kv_value.ToDisplayString()} ({type_name})' )

    finally:

        connection.close()


def CmdRemove( args ):

    connection = GetConnection( args )

    try:

        hash_bytes = ParseHash( args.hash )
        key = KVTypes.ValidateAndNormaliseKey( args.key )

        with connection:

            deleted = KVStorage.RemoveValues( connection, ( hash_bytes, ), key )

        print( f'removed {deleted} entr(ies)' )

    finally:

        connection.close()


def CmdFind( args ):

    connection = GetConnection( args )

    try:

        key = KVTypes.ValidateAndNormaliseKey( args.key )

        ( operator, raw_value ) = ParseOperatorValue( args.op )

        kv_value = None

        if raw_value is not None:

            # guess the type from existing values for this key

            rows = KVStorage.GetDistinctValues( connection, key )

            if rows:

                value_type = rows[ 0 ].kv_value.value_type

            else:

                value_type = KVTypes.KVValueType.STRING

            if value_type == KVTypes.KVValueType.TIMESTAMP:

                kv_value = KVTypes.ParseTimestampValueFromText( raw_value )

            else:

                kv_value = KVTypes.KVValue( value_type, KVTypes.ParseValueFromText( value_type, raw_value ) )

        hashes = KVStorage.FindHashes( connection, key, operator, kv_value, limit = args.limit )

        for hash_bytes in hashes:

            print( hash_bytes.hex() )

        if not hashes:

            print( '(nothing found)', file = sys.stderr )

    finally:

        connection.close()


def CmdValues( args ):

    connection = GetConnection( args )

    try:

        key = KVTypes.ValidateAndNormaliseKey( args.key )

        rows = KVStorage.GetDistinctValues( connection, key )

        for row in rows:

            print( f'{row.kv_value.ToDisplayString()}\t{row.kv_value.GetTypeString()}\tx{row.count}' )

    finally:

        connection.close()


def CmdExport( args ):

    connection = GetConnection( args )

    try:

        data = KVStorage.ExportAll( connection )

        with open( args.path, 'w', encoding = 'utf-8' ) as f:

            json.dump( data, f, ensure_ascii = False, indent = 1, sort_keys = True )

        print( f'exported {sum( len( v ) for v in data.values() )} value(s) across {len( data )} file(s) to {args.path}' )

    finally:

        connection.close()


def CmdImport( args ):

    connection = GetConnection( args )

    try:

        with open( args.path, 'r', encoding = 'utf-8' ) as f:

            data = json.load( f )

        with connection:

            counters = KVStorage.ImportData( connection, data )

        print( f"imported {counters['imported_entries']} value(s) across {counters['imported_files']} file(s)" )

    finally:

        connection.close()


def CmdPurgeOrphans( args ):

    client_db_dir = args.client_db_dir or args.db_dir

    # the `hashes` table lives in client.master.db in the split-db layout

    master_db_path = os.path.join( client_db_dir, 'client.master.db' )

    if not os.path.exists( master_db_path ):

        print( f'no hydrus client.master.db at {master_db_path}: cannot check file existence' )

        sys.exit( 1 )

    connection = GetConnection( args )

    try:

        stored_hashes = KVStorage.GetHashesWithAnyEntry( connection )

        if not stored_hashes:

            print( 'nothing stored' )

            return

        # read-only peek into the main hydrus db (WAL readers are safe)

        main = sqlite3.connect( f'file:{master_db_path}?mode=ro', uri = True, timeout = 15 )

        try:

            known = { bytes( row[ 0 ] ) for row in main.execute( 'SELECT hash FROM hashes;' ) }

        finally:

            main.close()

        orphan_hashes = stored_hashes.difference( known )

        if not orphan_hashes:

            print( 'no orphans' )

            return

        with connection:

            deleted = KVStorage.PurgeHashes( connection, orphan_hashes )

        print( f'purged {deleted} orphaned entr(ies) ({len( orphan_hashes )} file(s))' )

    finally:

        connection.close()


def main():

    argparser = argparse.ArgumentParser( description = 'Hydrus Extended KVMeta command line tool' )

    argparser.add_argument( '--db-dir', default = 'db', help = 'hydrus db directory (default: ./db)' )

    subparsers = argparser.add_subparsers( dest = 'command', required = True )

    subparsers.add_parser( 'info', help = 'service version + row counts' )

    p = subparsers.add_parser( 'keys', help = 'list keys with counts' )
    p.add_argument( '--prefix', help = 'only keys under this prefix (e.g. "rating")' )

    p = subparsers.add_parser( 'dump', help = 'show all entries for one file' )
    p.add_argument( '--hash', required = True, help = 'sha256 hex (64 chars)' )

    p = subparsers.add_parser( 'set', help = 'set a key for one file' )
    p.add_argument( '--hash', required = True )
    p.add_argument( '--key', required = True )
    p.add_argument( '--type', required = True, help = 'integer|string|float|timestamp|uuid|boolean' )
    p.add_argument( '--value', required = True )

    p = subparsers.add_parser( 'remove', help = 'remove a key from one file' )
    p.add_argument( '--hash', required = True )
    p.add_argument( '--key', required = True )

    p = subparsers.add_parser( 'find', help = 'list hashes matching a key (optionally a comparison)' )
    p.add_argument( '--key', required = True )
    p.add_argument( '--op', default = 'exists', help = "exists | 10 | =x | !=x | <x | <=x | >x | >=x (type is taken from the key's existing values)" )
    p.add_argument( '--limit', type = int, default = None )

    p = subparsers.add_parser( 'values', help = 'list distinct values for a key' )
    p.add_argument( '--key', required = True )

    p = subparsers.add_parser( 'export', help = 'export everything to json' )
    p.add_argument( '--path', required = True )

    p = subparsers.add_parser( 'import', help = 'import a previous json export' )
    p.add_argument( '--path', required = True )

    p = subparsers.add_parser( 'purge-orphans', help = 'delete entries for hashes the hydrus db no longer knows' )
    p.add_argument( '--client-db-dir', default = None, help = 'dir containing client.db (default: same as --db-dir)' )

    args = argparser.parse_args()

    handlers = {
        'info' : CmdInfo,
        'keys' : CmdKeys,
        'dump' : CmdDump,
        'set' : CmdSet,
        'remove' : CmdRemove,
        'find' : CmdFind,
        'values' : CmdValues,
        'export' : CmdExport,
        'import' : CmdImport,
        'purge-orphans' : CmdPurgeOrphans,
    }

    handlers[ args.command ]( args )


if __name__ == '__main__':

    main()
