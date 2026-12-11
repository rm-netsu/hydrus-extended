# Hydrus Extended — WTFPL

"""The ext-service database controller.

One daemon worker thread owns every ext-service sqlite connection
(`hx.ext-service.db`, `kvmeta.ext-service.db`, ...). All reads and writes
are funneled through it as jobs, which keeps a single writer per file and
means our databases never contend with the main hydrus db thread.

Read jobs run bare; write jobs are automatically wrapped in a transaction
(commit on success, rollback on error). Sync jobs re-raise the worker's
exception in the calling thread; async jobs optionally invoke `callback(
result, error )` from the worker thread.
"""

import os
import queue
import sqlite3
import threading
import traceback

from hx import HXConstants as HXC


class HXDBException( Exception ):

    pass


class HXDBNotRunningError( HXDBException ):

    pass


class _Job:

    __slots__ = ( 'service_name', 'fn', 'args', 'kwargs', 'write', 'done', 'result', 'error', 'callback' )

    def __init__( self, service_name, fn, args, kwargs, write: bool, callback ):

        self.service_name = service_name
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.write = write
        self.done = threading.Event()
        self.result = None
        self.error = None
        self.callback = callback


class _ShutdownSentinel:

    pass


class HXDBController:

    def __init__( self ):

        self._queue: queue.Queue = queue.Queue()
        self._registered_paths: dict[ str, str ] = {}
        self._connections: dict[ str, sqlite3.Connection ] = {}
        self._thread: threading.Thread | None = None
        self._running = False
        self._shutdown_error = None

    # --- lifecycle ---

    def RegisterDatabase( self, service_name: str, db_path: str ) -> None:

        if service_name in self._registered_paths and self._registered_paths[ service_name ] != db_path:

            raise HXDBException( f'service db {service_name!r} already registered with a different path' )

        self._registered_paths[ service_name ] = db_path

    def Start( self ) -> None:

        if self._thread is not None:

            return

        self._running = True

        self._thread = threading.Thread( target = self._Run, name = 'hx-db-worker', daemon = True )
        self._thread.start()

    def IsRunning( self ) -> bool:

        return self._running and self._thread is not None and self._thread.is_alive()

    def Shutdown( self, timeout: float = 20.0 ) -> None:

        if self._thread is None:

            return

        self._queue.put( _ShutdownSentinel() )

        self._thread.join( timeout )

        still_alive = self._thread.is_alive()

        self._thread = None
        self._running = False

        if still_alive:

            raise HXDBException( 'hx db worker did not shut down in time' )

    def _Run( self ) -> None:

        try:

            while True:

                job = self._queue.get()

                if isinstance( job, _ShutdownSentinel ):

                    break

                self._ExecuteJob( job )

        finally:

            self._CloseAllConnections()

    def _CloseAllConnections( self ) -> None:

        for connection in self._connections.values():

            try:

                connection.commit()
                connection.close()

            except Exception:

                pass

        self._connections = {}

    # --- job execution (worker thread) ---

    def _GetConnection( self, service_name: str ) -> sqlite3.Connection:

        connection = self._connections.get( service_name )

        if connection is not None:

            return connection

        path = self._registered_paths.get( service_name )

        if path is None:

            raise HXDBException( f'no database registered for service {service_name!r}' )

        os.makedirs( os.path.dirname( path ), exist_ok = True )

        connection = sqlite3.connect( path, timeout = 15.0 )

        for ( pragma, value ) in HXC.SQLITE_PRAGMAS:

            connection.execute( f'PRAGMA {pragma} = {value};' )

        self._connections[ service_name ] = connection

        return connection

    def _ExecuteJob( self, job: _Job ) -> None:

        try:

            connection = self._GetConnection( job.service_name )

            if job.write:

                with connection:

                    job.result = job.fn( connection, *job.args, **job.kwargs )

            else:

                job.result = job.fn( connection, *job.args, **job.kwargs )

        except Exception as e:

            job.error = e
            job.result = None

            traceback.print_exc()

        if job.callback is not None:

            try:

                job.callback( job.result, job.error )

            except Exception:

                traceback.print_exc()

        if job.done is not None:

            job.done.set()

    # --- public api ---

    def _Submit( self, service_name, fn, args, kwargs, write: bool, blocking: bool, callback ):

        if not self.IsRunning():

            raise HXDBNotRunningError( 'hx db worker is not running' )

        # every job gets a done event so callers of async writes (unit
        # tests, the cli) can still wait on the result when they want to

        job = _Job( service_name, fn, args, kwargs, write, callback )

        self._queue.put( job )

        if blocking:

            job.done.wait()

            if job.error is not None:

                raise job.error

            return job.result

        return job

    def ReadSync( self, service_name, fn, *args, **kwargs ):

        return self._Submit( service_name, fn, args, kwargs, write = False, blocking = True, callback = None )

    def WriteSync( self, service_name, fn, *args, **kwargs ):

        return self._Submit( service_name, fn, args, kwargs, write = True, blocking = True, callback = None )

    def Write( self, service_name, fn, *args, callback = None, **kwargs ):

        return self._Submit( service_name, fn, args, kwargs, write = True, blocking = False, callback = callback )
