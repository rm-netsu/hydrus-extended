# Hydrus Extended — WTFPL
# You just DO WHAT THE FUCK YOU WANT TO.
# https://github.com/sirkris/WTFPL/blob/master/WTFPL.md

"""
Hydrus Extended (`hx`) — a thin extension layer over upstream hydrus.

This package is the "portable patch payload" of the Hydrus Extended thin
fork. Upstream files are only touched through the small hook patches in
`patches/`; everything else lives here.

Layout:
    HXConstants    shared constants (names, limits, db filename suffix)
    HXHooks        the exact entry points called by the upstream patches
    HXBootstrap    manager lifecycle: ext-service db worker + services
    framework/     db worker thread, service base class, versioning
    services/      ext-services; kvmeta (key-value file metadata) and
                   tagwiki (per-tag wiki pages) in 0.1.0
    ui/            Qt dialogs (uses hydrus gui helpers)
    tests/         stdlib unittest tests, runnable without Qt

Everything under `hx` intentionally imports nothing heavy at module scope:
`import hx` must never be able to break client boot.
"""

HX_NAME = 'Hydrus Extended'
HX_VERSION = '0.6.0'

# filled in by build.py at assemble time (kept as a normal module so a
# source checkout of the fork still works without a build step)
try:

    from hx import _buildinfo

except ImportError:

    _buildinfo = None


def GetUpstreamTag() -> str:

    if _buildinfo is not None and getattr( _buildinfo, 'UPSTREAM_TAG', None ):

        return _buildinfo.UPSTREAM_TAG

    return 'v698'


def GetBuildStamp():

    if _buildinfo is not None:

        return getattr( _buildinfo, 'BUILD_STAMP', None )

    return None


# convenience import for the patched upstream code (`import hx` then
# `hx.HXHooks.foo(...)`); HXHooks is deliberately stdlib-only at module scope
from hx import HXHooks
