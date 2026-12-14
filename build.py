#!/usr/bin/env python3
# Hydrus Extended — WTFPL

"""Hydrus Extended build tool.

Commands:
    info                       show versions, paths, patch inventory
    fetch                      download + verify the pinned upstream tarball
    assemble [--out DIR]       pristine upstream + patches + hx/ -> build/hydrus-extended
    verify                     assemble to a temp dir, byte-compile, unit tests,
                               hydrus-import check (hx/ -> assembled tree),
                               cross-check patch application, standalone hx import
    portable [--zip]           assembled tree + launchers -> dist/*-portable.zip
    hotfix                     hx/-only upgrade zip -> dist/*-hotfix.zip
                               (extract over an older portable install)
    src-dist                   assembled tree -> dist/*-src.zip
    fork-dist                  this repository (patches + hx + tools) -> dist/*-fork.zip
    patch <assembled-file>     regenerate the patches/ entry for an edited build file

Upstream sources are NOT vendored: `fetch` downloads the tarball pinned in
hxmanifest.json (tag + sha256) into upstream-cache/ and extracts it to
build/upstream/. A pre-downloaded tarball can be dropped into upstream-cache/
manually; its sha256 is always verified.

Patches are applied with a small builtin unified-diff applier (no git/patch
needed). Set --patch-tool=patch|git to cross-check with the system tools.
"""

import argparse
import ast
import datetime
import difflib
import hashlib
import json
import os
import py_compile
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import urllib.request
import zipfile

REPO_ROOT = os.path.dirname( os.path.abspath( __file__ ) )

MANIFEST_PATH = os.path.join( REPO_ROOT, 'hxmanifest.json' )
PATCHES_DIR = os.path.join( REPO_ROOT, 'patches' )
CACHE_DIR = os.path.join( REPO_ROOT, 'upstream-cache' )
BUILD_DIR = os.path.join( REPO_ROOT, 'build' )
DIST_DIR = os.path.join( REPO_ROOT, 'dist' )

UPSTREAM_DIR = os.path.join( BUILD_DIR, 'upstream' )
UPSTREAM_OK_MARKER = os.path.join( BUILD_DIR, '.upstream_ok' )
ASSEMBLED_DIR = os.path.join( BUILD_DIR, 'hydrus-extended' )


class HXBuildError( Exception ):

    pass


# --- manifest ---

def LoadManifest() -> dict:

    with open( MANIFEST_PATH, encoding = 'utf-8' ) as f:

        return json.load( f )


def GetTarballPath( manifest: dict ) -> str:

    return os.path.join( CACHE_DIR, f"hydrus-{manifest['upstream']['tag']}.tar.gz" )


# --- fetch ---

def FetchUpstream( manifest: dict, url_override: str | None = None ) -> str:

    upstream_info = manifest[ 'upstream' ]

    tarball_path = GetTarballPath( manifest )

    os.makedirs( CACHE_DIR, exist_ok = True )

    if not os.path.exists( tarball_path ):

        url = url_override or upstream_info[ 'tarball_url' ]

        print( f'downloading {url} ...' )

        try:

            with urllib.request.urlopen( url, timeout = 120 ) as response, open( tarball_path + '.part', 'wb' ) as f:

                shutil.copyfileobj( response, f )

        except Exception as e:

            if os.path.exists( tarball_path + '.part' ):

                os.remove( tarball_path + '.part' )

            raise HXBuildError( f'could not download upstream tarball: {e}' )

        os.replace( tarball_path + '.part', tarball_path )

    VerifyTarball( manifest, tarball_path )

    return tarball_path


def VerifyTarball( manifest: dict, tarball_path: str ) -> None:

    expected = manifest[ 'upstream' ][ 'sha256' ]

    h = hashlib.sha256()

    with open( tarball_path, 'rb' ) as f:

        for chunk in iter( lambda: f.read( 1024 * 1024 ), b'' ):

            h.update( chunk )

    actual = h.hexdigest()

    if actual != expected:

        raise HXBuildError(
            f'sha256 mismatch for {tarball_path}!\n'
            f'  expected: {expected}\n'
            f'  actual:   {actual}\n'
            f'The file was deleted; fix hxmanifest.json (or your download) and retry.'
        )

    print( f'sha256 ok: {actual}' )


def ExtractUpstream( manifest: dict, tarball_path: str, destination: str ) -> None:

    if os.path.exists( destination ):

        shutil.rmtree( destination )

    os.makedirs( os.path.dirname( destination ), exist_ok = True )

    extract_dir = manifest[ 'upstream' ].get( 'extract_dir' )

    with tarfile.open( tarball_path, 'r:gz' ) as tar:

        try:

            tar.extractall( destination + '.extract', filter = 'data' )

        except TypeError:

            # python < 3.10.12 / 3.11.4 has no `filter` kwarg

            tar.extractall( destination + '.extract' )

    extracted_root = os.path.join( destination + '.extract', extract_dir ) if extract_dir else destination + '.extract'

    if not os.path.isdir( extracted_root ):

        raise HXBuildError( f'unexpected tarball layout: {extracted_root} not found' )

    os.replace( extracted_root, destination )

    shutil.rmtree( destination + '.extract', ignore_errors = True )

    print( f'extracted upstream to {destination}' )


def EnsureUpstream( manifest: dict ) -> str:

    if not ( os.path.isdir( UPSTREAM_DIR ) and os.path.exists( UPSTREAM_OK_MARKER ) ):

        tarball_path = FetchUpstream( manifest )

        ExtractUpstream( manifest, tarball_path, UPSTREAM_DIR )

        with open( UPSTREAM_OK_MARKER, 'w', encoding = 'utf-8' ) as f:

            f.write( manifest[ 'upstream' ][ 'sha256' ] )

    return UPSTREAM_DIR


# --- builtin unified diff applier ---

class HXPatchError( Exception ):

    pass


class FilePatch:

    __slots__ = ( 'old_path', 'new_path', 'hunks' )

    def __init__( self, old_path, new_path ):

        self.old_path = old_path
        self.new_path = new_path
        self.hunks = []  # ( old_start, old_count, new_start, new_count, lines )


def ParseUnifiedDiff( patch_text: str, patch_name: str ) -> list:

    # '#' comment lines are allowed before the first '--- ' header

    results = []

    current: FilePatch | None = None

    lines = patch_text.split( '\n' )

    i = 0

    while i < len( lines ):

        line = lines[ i ]

        if line.startswith( '--- ' ) and i + 1 < len( lines ) and lines[ i + 1 ].startswith( '+++ ' ):

            old_path = line[ 4: ].split( '\t' )[ 0 ].strip()
            new_path = lines[ i + 1 ][ 4: ].split( '\t' )[ 0 ].strip()

            current = FilePatch( old_path, new_path )

            results.append( current )

            i += 2

            continue

        if line.startswith( '@@' ) and current is not None:

            # @@ -old_start[,old_count] +new_start[,new_count] @@

            try:

                old_part = line[ line.index( '-' ) + 1 : line.index( ' +' ) ].split( ',' )
                new_part = line[ line.index( ' +' ) + 2 : line.rindex( '@@' ) ].split( ',' )

                old_start = int( old_part[ 0 ] )
                old_count = int( old_part[ 1 ] ) if len( old_part ) > 1 else 1
                new_start = int( new_part[ 0 ] )
                new_count = int( new_part[ 1 ] ) if len( new_part ) > 1 else 1

            except ( ValueError, IndexError ):

                raise HXPatchError( f'{patch_name}: cannot parse hunk header: {line!r}' )

            hunk_lines = []
            i += 1

            while i < len( lines ) and not lines[ i ].startswith( '@@' ):

                content = lines[ i ]

                if content == '' and i == len( lines ) - 1:

                    break  # trailing newline of the file

                if content.startswith( '\\' ):

                    hunk_lines.append( ( '\\', content[ 2: ] ) )

                elif content.startswith( '+' ) or content.startswith( '-' ) or content.startswith( ' ' ):

                    hunk_lines.append( ( content[ 0 ], content[ 1: ] ) )

                else:

                    raise HXPatchError( f'{patch_name}: malformed hunk line {i + 1}: {content!r}' )

                i += 1

            current.hunks.append( ( old_start, old_count, new_start, new_count, hunk_lines ) )

            continue

        if line.startswith( '#' ) or line.strip() == '' and current is None:

            i += 1

            continue

        if line.strip() == '' and current is not None and not current.hunks:

            i += 1

            continue

        i += 1

    if not results:

        raise HXPatchError( f'{patch_name}: no file sections found' )

    return results


def _StripP1( path: str ) -> str:

    if path.startswith( 'a/' ) or path.startswith( 'b/' ):

        return path[ 2: ]

    return path


def _ReadLines( path: str ) -> list:

    with open( path, encoding = 'utf-8', newline = '' ) as f:

        content = f.read()

    if content == '':

        return []

    return content.split( '\n' )


def _WriteLines( path: str, lines: list, trailing_newline: bool ) -> None:

    content = '\n'.join( lines )

    if trailing_newline and content != '':

        content += '\n'

    with open( path, 'w', encoding = 'utf-8', newline = '' ) as f:

        f.write( content )


def ApplyFilePatch( root: str, file_patch: FilePatch, patch_name: str ) -> None:

    relative_path = _StripP1( file_patch.new_path )

    path = os.path.join( root, relative_path )

    if not os.path.exists( path ):

        raise HXPatchError( f'{patch_name}: target file does not exist: {relative_path}' )

    lines = _ReadLines( path )

    # a file whose last line has no trailing newline parses to [..., 'last', '']
    # only if it ends with \n; capture that

    trailing_newline = True

    if lines and lines[ -1 ] == '':

        lines = lines[ : -1 ]

    elif lines:

        trailing_newline = False

    search_pos = 0

    result_lines = []
    copied_up_to = 0

    for ( old_start, old_count, new_start, new_count, hunk_lines ) in file_patch.hunks:

        # build the expected old block

        old_block = []
        new_block = []
        old_no_newline = False
        new_no_newline = False

        for ( tag, text ) in hunk_lines:

            if tag == ' ':

                old_block.append( text )
                new_block.append( text )

            elif tag == '-':

                old_block.append( text )

            elif tag == '+':

                new_block.append( text )

            elif tag == '\\':

                if old_block:

                    old_no_newline = True

                if new_block:

                    new_no_newline = True

        if len( old_block ) != old_count:

            raise HXPatchError( f'{patch_name}: hunk @{old_start} old line count mismatch ({len( old_block )} != {old_count})' )

        if len( new_block ) != new_count:

            raise HXPatchError( f'{patch_name}: hunk @{old_start} new line count mismatch ({len( new_block )} != {new_count})' )

        # find the position (exact match), scanning forward then backward
        # from the stated position, always after the previous hunk

        expected_pos = old_start - 1 if old_start > 0 else 0

        found = - 1

        search_order = []

        offset = 0

        while True:

            candidate = expected_pos + offset

            if candidate >= search_pos:

                search_order.append( candidate )

            if candidate != expected_pos - offset and ( expected_pos - offset ) >= search_pos:

                search_order.append( expected_pos - offset )

            offset += 1

            if expected_pos + offset > len( lines ) and expected_pos - offset < search_pos - 1:

                break

            if offset > len( lines ) + 10:

                break

        for candidate in search_order:

            if candidate + old_count > len( lines ):

                continue

            if lines[ candidate : candidate + old_count ] == old_block:

                found = candidate

                break

        if found == -1:

            raise HXPatchError(
                f'{patch_name}: could not place hunk @{old_start} '
                f'(expected old block:\n' + '\n'.join( old_block[ : 8 ] ) + '\n...)'
            )

        result_lines.extend( lines[ copied_up_to : found ] )

        result_lines.extend( new_block )

        copied_up_to = found + old_count

        search_pos = copied_up_to

    result_lines.extend( lines[ copied_up_to : ] )

    final_trailing_newline = not ( new_no_newline )

    _WriteLines( path, result_lines, final_trailing_newline )


def ApplyPatchFile( root: str, patch_path: str, tool: str = 'builtin' ) -> list:

    with open( patch_path, encoding = 'utf-8' ) as f:

        patch_text = f.read()

    patch_name = os.path.basename( patch_path )

    file_patches = ParseUnifiedDiff( patch_text, patch_name )

    if tool == 'builtin':

        for file_patch in file_patches:

            ApplyFilePatch( root, file_patch, patch_name )

    else:

        # cross-check with the system tool

        command = [ 'patch', '-p1', '--batch', '--forward', '-i', patch_path ]

        if tool == 'git':

            command = [ 'git', 'apply', '--check', patch_path ]

        result = subprocess.run( command, cwd = root, capture_output = True, text = True )

        if result.returncode != 0:

            raise HXPatchError( f'{patch_name}: {tool} failed: {result.stderr.strip()}' )

        if tool == 'patch':

            pass  # GNU patch already applied the file

        else:

            # git apply --check passed; now apply for real

            result = subprocess.run( [ 'git', 'apply', patch_path ], cwd = root, capture_output = True, text = True )

            if result.returncode != 0:

                raise HXPatchError( f'{patch_name}: git apply failed: {result.stderr.strip()}' )

    return [ _StripP1( fp.new_path ) for fp in file_patches ]


# --- assemble ---

def CopyTreeClean( source: str, destination: str, ignore_patterns = ( '__pycache__', '*.pyc', '.pytest_cache', '.hx_upstream_ok' ) ) -> None:

    def _Ignore( directory, contents ):

        ignored = []

        for name in contents:

            for pattern in ignore_patterns:

                if pattern.startswith( '*' ):

                    if name.endswith( pattern[ 1: ] ):

                        ignored.append( name )

                elif name == pattern:

                    ignored.append( name )

        return ignored

    shutil.copytree( source, destination, ignore = _Ignore )


def StampBuildInfo( assembled_root: str, manifest: dict ) -> None:

    build_info_path = os.path.join( assembled_root, 'hx', '_buildinfo.py' )

    now = datetime.datetime.now( tz = datetime.timezone.utc ).strftime( '%Y-%m-%d %H:%M:%S UTC' )

    with open( build_info_path, 'w', encoding = 'utf-8', newline = '\n' ) as f:

        f.write( '# Hydrus Extended -- WTFPL\n' )
        f.write( '\n' )
        f.write( '"""Build stamp, rewritten by build.py at assemble time."""\n' )
        f.write( '\n' )
        f.write( f"UPSTREAM_TAG = {manifest['upstream']['tag']!r}\n" )
        f.write( f"BUILD_STAMP = {now!r}\n" )


def Assemble( manifest: dict, out_dir: str = None, patch_tool: str = 'builtin', quiet: bool = False ) -> str:

    out_dir = out_dir or ASSEMBLED_DIR

    upstream_dir = EnsureUpstream( manifest )

    if os.path.exists( out_dir ):

        shutil.rmtree( out_dir )

    if not quiet:

        print( f'copying pristine upstream {upstream_dir} -> {out_dir}' )

    CopyTreeClean( upstream_dir, out_dir )

    # 1. apply patches

    patch_files = sorted(
        name for name in os.listdir( PATCHES_DIR )
        if name.endswith( '.patch' )
    )

    if not patch_files:

        raise HXBuildError( 'no patches found in patches/' )

    for patch_name in patch_files:

        patch_path = os.path.join( PATCHES_DIR, patch_name )

        if not quiet:

            print( f'applying {patch_name} ({patch_tool})' )

        ApplyPatchFile( out_dir, patch_path, tool = patch_tool )

    # 2. copy the hx package

    hx_source = os.path.join( REPO_ROOT, 'hx' )

    CopyTreeClean( hx_source, os.path.join( out_dir, 'hx' ) )

    # 3. copy the cli tool

    os.makedirs( os.path.join( out_dir, 'tools' ), exist_ok = True )

    shutil.copy2( os.path.join( REPO_ROOT, 'tools', 'kvmeta_cli.py' ), os.path.join( out_dir, 'tools', 'kvmeta_cli.py' ) )

    # 4. portable launchers

    shutil.copy2( os.path.join( REPO_ROOT, 'packaging', 'run_portable.bat' ), os.path.join( out_dir, 'run_portable.bat' ) )

    shutil.copy2( os.path.join( REPO_ROOT, 'packaging', 'run_portable.sh' ), os.path.join( out_dir, 'run_portable.sh' ) )

    os.chmod( os.path.join( out_dir, 'run_portable.sh' ), 0o755 )

    # 5. docs

    shutil.copy2( os.path.join( REPO_ROOT, 'DISCLAIMER.md' ), os.path.join( out_dir, 'DISCLAIMER.md' ) )

    with open( os.path.join( REPO_ROOT, 'packaging', 'PORTABLE-README.txt' ), encoding = 'utf-8' ) as f:

        portable_readme = f.read().replace( '{version}', manifest[ 'version' ] )

    with open( os.path.join( out_dir, 'PORTABLE-README.txt' ), 'w', encoding = 'utf-8', newline = '\n' ) as f:

        f.write( portable_readme )

    # 6. build stamp

    StampBuildInfo( out_dir, manifest )

    if not quiet:

        print( f'assembled -> {out_dir}' )

    return out_dir


# --- verify ---

def RunUnitTests( root: str ) -> None:

    sys.path.insert( 0, root )

    try:

        from hx.tests import GetSuite

        runner = unittest.TextTestRunner( verbosity = 1 )

        result = runner.run( GetSuite() )

        if not result.wasSuccessful():

            raise HXBuildError( 'unit tests failed' )

    finally:

        sys.path.remove( root )


def ByteCompileTree( root: str ) -> None:

    compiled = 0

    scratch = tempfile.mkdtemp( prefix = 'hx_pyc_' )

    try:

        for ( dirpath, dirnames, filenames ) in os.walk( root ):

            dirnames[:] = [ d for d in dirnames if d not in ( '__pycache__', 'venv', '.git' ) ]

            for filename in filenames:

                if filename.endswith( '.py' ):

                    try:

                        py_compile.compile(
                            os.path.join( dirpath, filename ),
                            doraise = True,
                            cfile = os.path.join( scratch, f'{compiled:06d}.pyc' )
                        )

                    except py_compile.PyCompileError as e:

                        raise HXBuildError( f'byte-compile failed: {e}' )

                    compiled += 1

    finally:

        shutil.rmtree( scratch, ignore_errors = True )

    print( f'byte-compiled {compiled} .py files ok' )


def CheckHydrusImports( assembled_root: str ) -> None:

    """Static check: every `from hydrus... import X` used anywhere in the
    hx package must resolve to a module (or submodule, or a name bound in
    the package __init__) that exists in the assembled tree.

    Byte-compilation cannot catch upstream module renames -- in v698
    ClientGUICommon moved from hydrus.client.gui into
    hydrus.client.gui.widgets, which only blew up inside the running
    client (0.1.1). This check catches that class of bug at build time.
    """

    problems = []

    hx_root = os.path.join( assembled_root, 'hx' )

    def _ModuleExists( dotted: str ) -> bool:

        relative = dotted.replace( '.', os.path.sep )

        return (
            os.path.exists( os.path.join( assembled_root, relative + '.py' ) ) or
            os.path.exists( os.path.join( assembled_root, relative, '__init__.py' ) )
        )

    def _InitBindsName( package_dotted: str, name: str ) -> bool:

        init_path = os.path.join( assembled_root, package_dotted.replace( '.', os.path.sep ), '__init__.py' )

        if not os.path.exists( init_path ):

            return False

        with open( init_path, encoding = 'utf-8' ) as f:

            try:

                init_tree = ast.parse( f.read() )

            except SyntaxError:

                return False

        for node in ast.walk( init_tree ):

            if isinstance( node, ( ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef ) ) and node.name == name:

                return True

            if isinstance( node, ast.Assign ):

                for target in node.targets:

                    for sub in ast.walk( target ):

                        if isinstance( sub, ast.Name ) and sub.id == name:

                            return True

            if isinstance( node, ast.AnnAssign ) and isinstance( node.target, ast.Name ) and node.target.id == name:

                return True

            if isinstance( node, ( ast.Import, ast.ImportFrom ) ):

                for alias in node.names:

                    if alias.asname == name or ( alias.asname is None and alias.name.split( '.' )[ 0 ] == name ):

                        return True

        return False

    for ( dirpath, dirnames, filenames ) in os.walk( hx_root ):

        dirnames[:] = sorted( d for d in dirnames if d != '__pycache__' )

        for filename in sorted( filenames ):

            if not filename.endswith( '.py' ):

                continue

            file_path = os.path.join( dirpath, filename )

            with open( file_path, encoding = 'utf-8' ) as f:

                tree = ast.parse( f.read(), filename = filename )

            for node in ast.walk( tree ):

                if not isinstance( node, ast.ImportFrom ):

                    continue

                if node.level > 0 or not node.module or not node.module.startswith( 'hydrus' ):

                    continue

                where = os.path.relpath( file_path, assembled_root ).replace( os.path.sep, '/' )

                if not _ModuleExists( node.module ):

                    problems.append( f'{where}:{node.lineno}: hydrus module {node.module!r} does not exist in the assembled tree' )

                    continue

                for alias in node.names:

                    if alias.name == '*':

                        continue

                    if _ModuleExists( f'{node.module}.{alias.name}' ) or _InitBindsName( node.module, alias.name ):

                        continue

                    problems.append( f'{where}:{node.lineno}: cannot import name {alias.name!r} from hydrus module {node.module!r}' )

    if problems:

        raise HXBuildError( 'broken hydrus imports in hx/ (upstream moved?):\n  ' + '\n  '.join( problems ) )

    print( f'checked every hydrus import used by hx/ against the assembled tree ok' )


def Verify( manifest: dict ) -> None:

    with tempfile.TemporaryDirectory() as temp_dir:

        assembled = Assemble( manifest, out_dir = os.path.join( temp_dir, 'tree' ), quiet = True )

        print( f'verifying assembled tree at {assembled}' )

        # 1. byte-compile everything (upstream + patches + hx)

        ByteCompileTree( assembled )

        # 1.5 every hydrus import in hx/ must resolve in the assembled tree

        CheckHydrusImports( assembled )

        # 2. standalone hx import (no hydrus/Qt involved)

        result = subprocess.run(
            [ sys.executable, '-c', 'import hx; print( "standalone import ok:", hx.HX_NAME, hx.HX_VERSION )' ],
            cwd = assembled,
            capture_output = True,
            text = True
        )

        if result.returncode != 0:

            raise HXBuildError( f'standalone hx import failed:\n{result.stderr}' )

        print( result.stdout.strip() )

        # 3. unit tests

        RunUnitTests( assembled )

        # 4. patch application cross-check with the system tool, if present

        if shutil.which( 'patch' ):

            cross_dir = os.path.join( temp_dir, 'crosscheck' )

            CopyTreeClean( UPSTREAM_DIR, cross_dir )

            for patch_name in sorted( os.listdir( PATCHES_DIR ) ):

                if patch_name.endswith( '.patch' ):

                    result = subprocess.run(
                        [ 'patch', '-p1', '--batch', '--forward', '-i', os.path.join( PATCHES_DIR, patch_name ) ],
                        cwd = cross_dir,
                        capture_output = True,
                        text = True
                    )

                    if result.returncode != 0:

                        raise HXBuildError( f'GNU patch cross-check failed for {patch_name}: {result.stderr}' )

            for patch_name in sorted( os.listdir( PATCHES_DIR ) ):

                if patch_name.endswith( '.patch' ):

                    file_patches = ParseUnifiedDiff( open( os.path.join( PATCHES_DIR, patch_name ), encoding = 'utf-8' ).read(), patch_name )

                    for file_patch in file_patches:

                        relative_path = _StripP1( file_patch.new_path )

                        with open( os.path.join( cross_dir, relative_path ), encoding = 'utf-8' ) as f:

                            cross_content = f.read()

                        with open( os.path.join( assembled, relative_path ), encoding = 'utf-8' ) as f:

                            builtin_content = f.read()

                        if cross_content != builtin_content:

                            raise HXBuildError( f'builtin patcher and GNU patch disagree on {relative_path} ({patch_name})' )

            print( 'builtin patcher output == GNU patch output' )

        else:

            print( '(GNU patch not found; skipped cross-check)' )

        # 5. no leftover conflict files

        for ( dirpath, dirnames, filenames ) in os.walk( assembled ):

            for filename in filenames:

                if filename.endswith( '.orig' ) or filename.endswith( '.rej' ):

                    raise HXBuildError( f'conflict file left behind: {os.path.join( dirpath, filename )}' )

    print( 'VERIFY OK' )


# --- dists ---

def MakeZip( source_dir: str, zip_path: str, top_folder: str | None = None ) -> None:

    os.makedirs( os.path.dirname( zip_path ), exist_ok = True )

    if os.path.exists( zip_path ):

        os.remove( zip_path )

    with zipfile.ZipFile( zip_path, 'w', compression = zipfile.ZIP_DEFLATED, compresslevel = 6 ) as zf:

        for ( dirpath, dirnames, filenames ) in os.walk( source_dir ):

            dirnames[:] = sorted( d for d in dirnames if d not in ( '__pycache__', 'venv', '.git' ) )

            for filename in sorted( filenames ):

                if filename.endswith( '.pyc' ):

                    continue

                full_path = os.path.join( dirpath, filename )

                arcname = os.path.relpath( full_path, source_dir )

                if top_folder is not None:

                    arcname = os.path.join( top_folder, arcname )

                zf.write( full_path, arcname )

    size_mb = os.path.getsize( zip_path ) / ( 1024 * 1024 )

    print( f'wrote {zip_path} ({size_mb:.1f} MB)' )


def CmdPortable( manifest: dict ) -> None:

    assembled = Assemble( manifest )

    version = manifest[ 'version' ]

    MakeZip( assembled, os.path.join( DIST_DIR, f'HydrusExtended-{version}-portable.zip' ), top_folder = f'HydrusExtended-{version}' )


def CmdHotfix( manifest: dict ) -> None:

    """hx/-only upgrade zip: extract over an older portable install.

    venv and the database are untouched -- only the extension package
    (plus a short readme) goes into the zip."""

    assembled = Assemble( manifest )

    version = manifest[ 'version' ]

    zip_path = os.path.join( DIST_DIR, f'HydrusExtended-{version}-hotfix.zip' )

    os.makedirs( DIST_DIR, exist_ok = True )

    if os.path.exists( zip_path ):

        os.remove( zip_path )

    with open( os.path.join( REPO_ROOT, 'packaging', 'HOTFIX-README.txt' ), encoding = 'utf-8' ) as f:

        readme = f.read().replace( '{version}', version )

    readme_path = os.path.join( DIST_DIR, f'.hotfix-readme-{version}.txt' )

    with open( readme_path, 'w', encoding = 'utf-8', newline = '\n' ) as f:

        f.write( readme )

    try:

        with zipfile.ZipFile( zip_path, 'w', compression = zipfile.ZIP_DEFLATED, compresslevel = 6 ) as zf:

            zf.write( readme_path, 'HOTFIX-README.txt' )

            hx_root = os.path.join( assembled, 'hx' )

            for ( dirpath, dirnames, filenames ) in os.walk( hx_root ):

                dirnames[:] = sorted( d for d in dirnames if d != '__pycache__' )

                for filename in sorted( filenames ):

                    if filename.endswith( '.pyc' ):

                        continue

                    full_path = os.path.join( dirpath, filename )

                    zf.write( full_path, os.path.relpath( full_path, assembled ) )

    finally:

        os.remove( readme_path )

    size_kb = os.path.getsize( zip_path ) / 1024

    print( f'wrote {zip_path} ({size_kb:.0f} KB)' )


def CmdSrcDist( manifest: dict ) -> None:

    assembled = Assemble( manifest )

    version = manifest[ 'version' ]

    MakeZip( assembled, os.path.join( DIST_DIR, f'HydrusExtended-{version}-src.zip' ) )


def CmdForkDist( manifest: dict ) -> None:

    version = manifest[ 'version' ]

    zip_path = os.path.join( DIST_DIR, f'hydrus-extended-{version}-fork.zip' )

    os.makedirs( DIST_DIR, exist_ok = True )

    if os.path.exists( zip_path ):

        os.remove( zip_path )

    include_top_items = [
        'hxmanifest.json', 'build.py', 'Makefile', 'README.md', 'DISCLAIMER.md', '.gitignore'
    ]

    include_dirs = [ 'patches', 'hx', 'tools', 'packaging' ]

    with zipfile.ZipFile( zip_path, 'w', compression = zipfile.ZIP_DEFLATED, compresslevel = 6 ) as zf:

        for item in include_top_items:

            path = os.path.join( REPO_ROOT, item )

            if os.path.exists( path ):

                zf.write( path, os.path.join( f'hydrus-extended-{version}', item ) )

        for directory in include_dirs:

            base = os.path.join( REPO_ROOT, directory )

            for ( dirpath, dirnames, filenames ) in os.walk( base ):

                dirnames[:] = sorted( d for d in dirnames if d != '__pycache__' )

                for filename in sorted( filenames ):

                    if filename.endswith( '.pyc' ):

                        continue

                    full_path = os.path.join( dirpath, filename )

                    arcname = os.path.join(
                        f'hydrus-extended-{version}',
                        os.path.relpath( full_path, REPO_ROOT )
                    )

                    zf.write( full_path, arcname )

    size_mb = os.path.getsize( zip_path ) / ( 1024 * 1024 )

    print( f'wrote {zip_path} ({size_mb:.1f} MB)' )


# --- patch regeneration ---

def CmdRegeneratePatch( manifest: dict, assembled_file: str ) -> None:

    """Rebuild the patches/ entry covering `assembled_file` by diffing the
    (user-edited) assembled tree against pristine upstream.

    Workflow: `python build.py assemble`, edit files under
    build/hydrus-extended/, then `python build.py patch <file>` for each
    edited upstream file. The assembled tree itself is never re-assembled
    here, so manual edits survive."""

    EnsureUpstream( manifest )

    if not os.path.isdir( ASSEMBLED_DIR ):

        Assemble( manifest )

    relative_path = os.path.relpath( os.path.abspath( assembled_file ), ASSEMBLED_DIR )

    if relative_path.startswith( '..' ):

        raise HXBuildError( f'{assembled_file} is not inside {ASSEMBLED_DIR}' )

    upstream_file = os.path.join( UPSTREAM_DIR, relative_path )

    with open( upstream_file, encoding = 'utf-8' ) as f:

        original = f.readlines()

    with open( os.path.join( ASSEMBLED_DIR, relative_path ), encoding = 'utf-8' ) as f:

        modified = f.readlines()

    if original == modified:

        print( 'no differences; nothing to do' )

        return

    diff_lines = list( difflib.unified_diff(
        original, modified,
        fromfile = 'a/' + relative_path,
        tofile = 'b/' + relative_path,
        n = 8
    ) )

    # find the existing patch for this path, or create a new one

    patch_name = None

    for name in sorted( os.listdir( PATCHES_DIR ) ):

        if not name.endswith( '.patch' ):

            continue

        with open( os.path.join( PATCHES_DIR, name ), encoding = 'utf-8' ) as f:

            if f'b/{relative_path}' in f.read():

                patch_name = name

                break

    if patch_name is None:

        index = 1 + len( [ n for n in os.listdir( PATCHES_DIR ) if n.endswith( '.patch' ) ] )

        slug = os.path.basename( relative_path ).replace( '.py', '' ).lower()

        patch_name = f'{index:04d}-{slug}-hx.patch'

    patch_path = os.path.join( PATCHES_DIR, patch_name )

    with open( patch_path, 'w', encoding = 'utf-8', newline = '\n' ) as f:

        f.write( f'# Hydrus Extended -- patch for {relative_path}\n#\n# Regenerated by `build.py patch`.\n' )

        f.writelines( diff_lines )

    print( f'regenerated {patch_path}' )
    print( 'run "python build.py verify" next!' )


# --- info ---

def CmdInfo( manifest: dict ) -> None:

    # 0.7.0: hxmanifest no longer carries name / technical_name /
    # description / license -- the product name lives in hx/__init__.py
    # (HX_NAME) and the license in the per-file headers + README

    import hx

    print( f"name          : {hx.HX_NAME} {manifest['version']}" )
    print( f"upstream      : {manifest['upstream']['repo']} @ {manifest['upstream']['tag']}" )
    print( f"tarball sha256: {manifest['upstream']['sha256']}" )
    print( f"services      : {', '.join( f'{k} {v}' for ( k, v ) in manifest['services'].items() )}" )
    print( f"patches       : {', '.join( sorted( n for n in os.listdir( PATCHES_DIR ) if n.endswith( '.patch' ) ) ) }" )

    tarball = GetTarballPath( manifest )

    print( f"tarball cached: {'yes' if os.path.exists( tarball ) else 'no'} ({tarball})" )
    print( f"upstream ready: {'yes' if os.path.isdir( UPSTREAM_DIR ) else 'no'} ({UPSTREAM_DIR})" )


# --- entry ---

def main():

    argparser = argparse.ArgumentParser( description = 'Hydrus Extended build tool' )

    argparser.add_argument( 'command', choices = [ 'info', 'fetch', 'assemble', 'verify', 'portable', 'hotfix', 'src-dist', 'fork-dist', 'patch' ] )
    argparser.add_argument( 'file', nargs = '?', help = 'for `patch`: path of the edited file inside build/hydrus-extended' )
    argparser.add_argument( '--out', help = 'assemble output directory' )
    argparser.add_argument( '--url', help = 'override the upstream tarball url for fetch' )
    argparser.add_argument( '--patch-tool', default = 'builtin', choices = [ 'builtin', 'patch', 'git' ] )

    args = argparser.parse_args()

    manifest = LoadManifest()

    try:

        if args.command == 'info':

            CmdInfo( manifest )

        elif args.command == 'fetch':

            FetchUpstream( manifest, url_override = args.url )

            ExtractUpstream( manifest, GetTarballPath( manifest ), UPSTREAM_DIR )

            with open( UPSTREAM_OK_MARKER, 'w', encoding = 'utf-8' ) as f:

                f.write( manifest[ 'upstream' ][ 'sha256' ] )

        elif args.command == 'assemble':

            Assemble( manifest, out_dir = args.out, patch_tool = args.patch_tool )

        elif args.command == 'verify':

            Verify( manifest )

        elif args.command == 'portable':

            CmdPortable( manifest )

        elif args.command == 'hotfix':

            CmdHotfix( manifest )

        elif args.command == 'src-dist':

            CmdSrcDist( manifest )

        elif args.command == 'fork-dist':

            CmdForkDist( manifest )

        elif args.command == 'patch':

            if not args.file:

                raise HXBuildError( '`patch` needs a file path inside build/hydrus-extended' )

            CmdRegeneratePatch( manifest, args.file )

    except HXBuildError as e:

        print( f'BUILD ERROR: {e}' )

        sys.exit( 1 )


if __name__ == '__main__':

    main()
