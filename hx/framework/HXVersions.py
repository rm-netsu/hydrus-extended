# Hydrus Extended — WTFPL

"""Version helpers and the shared migration runner for ext-services."""

import re
import time

_VERSION_RE = re.compile( r'^[0-9]+(\.[0-9]+)*$' )


class HXVersionError( Exception ):

    pass


class HXVersionTooNewError( HXVersionError ):

    """The database was created by a newer version of the service code.

    The service is left untouched and disabled rather than risking data
    loss by an older reader.
    """

    pass


def ParseVersionString( version_string: str ) -> tuple:

    if not isinstance( version_string, str ) or not _VERSION_RE.match( version_string.strip() ):

        raise HXVersionError( f'Bad version string: {version_string!r}' )

    return tuple( int( piece ) for piece in version_string.strip().split( '.' ) )


def IsNewer( version_string_a: str, version_string_b: str ) -> bool:

    """Returns True if version a is strictly newer than version b."""

    return ParseVersionString( version_string_a ) > ParseVersionString( version_string_b )


# every ext-service database carries this table
SERVICE_INFO_TABLE_NAME = 'hx_service_info'

_SERVICE_INFO_SCHEMA = f'''
CREATE TABLE IF NOT EXISTS {SERVICE_INFO_TABLE_NAME} (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
'''


def EnsureServiceInfoTable( connection ) -> None:

    connection.execute( _SERVICE_INFO_SCHEMA )


def ReadServiceInfo( connection ) -> dict:

    EnsureServiceInfoTable( connection )

    return dict( connection.execute( f'SELECT name, value FROM {SERVICE_INFO_TABLE_NAME};' ).fetchall() )


def WriteServiceInfo( connection, name: str, value: str ) -> None:

    EnsureServiceInfoTable( connection )

    connection.execute(
        f'INSERT INTO {SERVICE_INFO_TABLE_NAME} (name, value) VALUES (?, ?) '
        f'ON CONFLICT (name) DO UPDATE SET value = excluded.value;',
        ( name, str( value ) )
    )


def RunServiceMigrations( connection, service ) -> dict:

    """Bring the service database up to the schema version of the code.

    `service` is an HXService (class or instance) exposing:
        SERVICE_NAME, SERVICE_VERSION, SCHEMA_VERSION, GetMigrations()

    Returns the final info row dict. Raises HXVersionTooNewError if the
    database is ahead of the code.
    """

    info = ReadServiceInfo( connection )

    db_name = info.get( 'service_name' )

    if db_name is not None and db_name != service.SERVICE_NAME:

        raise HXVersionError(
            f'This database belongs to service {db_name!r}, not {service.SERVICE_NAME!r}.'
        )

    current_schema_version = 0

    if 'schema_version' in info:

        try:

            current_schema_version = int( info[ 'schema_version' ] )

        except ValueError:

            raise HXVersionError( f'Unreadable schema_version: {info[ "schema_version" ]!r}' )

    if current_schema_version > service.SCHEMA_VERSION:

        raise HXVersionTooNewError(
            f'{service.SERVICE_NAME} database is schema version {current_schema_version}, '
            f'but this build of Hydrus Extended only understands up to {service.SCHEMA_VERSION}. '
            f'Your data is safe--update Hydrus Extended to a newer version before opening this database again.'
        )

    migrations = sorted( service.GetMigrations(), key = lambda m: m[ 0 ] )

    for ( schema_version, migrate_callable ) in migrations:

        if schema_version <= current_schema_version:

            continue

        if schema_version != current_schema_version + 1:

            raise HXVersionError(
                f'Broken migration chain for {service.SERVICE_NAME}: '
                f'cannot step from {current_schema_version} to {schema_version}.'
            )

        migrate_callable( connection )

        current_schema_version = schema_version

        WriteServiceInfo( connection, 'schema_version', str( schema_version ) )

    if current_schema_version != service.SCHEMA_VERSION:

        raise HXVersionError(
            f'Broken migration chain for {service.SERVICE_NAME}: '
            f'ended at {current_schema_version}, expected {service.SCHEMA_VERSION}.'
        )

    now = int( time.time() )

    WriteServiceInfo( connection, 'service_name', service.SERVICE_NAME )
    WriteServiceInfo( connection, 'service_version', service.SERVICE_VERSION )
    WriteServiceInfo( connection, 'schema_version', str( service.SCHEMA_VERSION ) )

    if 'created_utc' not in info:

        WriteServiceInfo( connection, 'created_utc', str( now ) )

    WriteServiceInfo( connection, 'updated_utc', str( now ) )

    for ( name, value ) in service.GetServiceInfoExtra().items():

        WriteServiceInfo( connection, name, value )

    return ReadServiceInfo( connection )
