# Hydrus Extended — WTFPL

"""Static texts shown by the Hydrus Extended gui (English, to match the client)."""

from hx import HX_VERSION


def GetUpstreamVersionString() -> str:

    try:

        from hydrus.core import HydrusConstants as HC

        return f'upstream hydrus v{HC.SOFTWARE_VERSION}'

    except Exception:

        return 'upstream hydrus'


DISCLAIMER_TEXT = f'''Hydrus Extended {HX_VERSION} is an unofficial, third-party extension layer built on top of the hydrus network client.

It is an internal tool provided "as is", without warranty of any kind.

By using it you acknowledge that:

1. The author of this repository is NOT responsible for any loss, corruption or damage to your data, databases or files. Always keep backups of your whole hydrus db directory, including the *.ext-service.db files, before updating or running any maintenance or import operations.

2. This project is not affiliated with, endorsed by, or supported by the author of the original hydrus software (hydrus network / hydev). All credit for the original client belongs to them. Bugs introduced by the extension layer are not their problem.

3. The vanilla hydrus client ignores *.ext-service.db files, so you can go back to the original client at any time -- but changes made through Hydrus Extended will not be visible there.

4. Use of this software is entirely at your own risk.'''


ABOUT_TEXT_TEMPLATE = f'''Hydrus Extended {HX_VERSION}

A thin fork layer (portable patch set) adding ext-services to hydrus.

{GetUpstreamVersionString()}
Ext-services installed: kvmeta 0.1.0 (key-value metadata)

Service databases live next to client.db:
    hx.ext-service.db      framework registry and flags
    kvmeta.ext-service.db  key-value metadata storage

This is an unofficial internal tool. It is not affiliated with the
original hydrus author. No warranty is given for any data damage --
see "extended -> disclaimer" for the full text.'''
