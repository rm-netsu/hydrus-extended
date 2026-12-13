# Hydrus Extended — WTFPL

"""Registry of ext-services shipped by this build of Hydrus Extended.

To add a service: implement an HXService subclass and list it here.
No upstream patch is needed -- the service automatically gets its own
`<name>.ext-service.db`, migrations and entries in the 'extended' menu.
"""

from hx.framework import HXService
from hx.services.kvmeta import KVService
from hx.services.tagwiki import TagWikiService


def GetServiceClasses() -> list:

    return [
        KVService.ServiceKVMeta,
        TagWikiService.ServiceTagWiki,
    ]
