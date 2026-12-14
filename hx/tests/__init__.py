# Hydrus Extended — WTFPL

"""Unit tests for the Hydrus Extended layer.

Run from the assembled tree (or the fork repo) with:

    python -m unittest discover hx/tests -v

Most tests are pure stdlib; test_kveditors runs the Qt value editors
headless and skips itself when Qt is not installed.
"""

import unittest


def GetSuite():

    loader = unittest.TestLoader()

    from hx.tests import test_kvtypes
    from hx.tests import test_kvstorage
    from hx.tests import test_kvsearch
    from hx.tests import test_kvclipboard
    from hx.tests import test_framework
    from hx.tests import test_kvservice
    from hx.tests import test_tagwiki_types
    from hx.tests import test_tagwiki_storage
    from hx.tests import test_tagwiki_service
    from hx.tests import test_tagwiki_viewblocks
    from hx.tests import test_tagtree
    from hx.tests import test_taglisttrees
    from hx.tests import test_settingssections
    from hx.tests import test_tagwiki_linknav
    from hx.tests import test_tagparentstree
    from hx.tests import test_kvmetaicons
    from hx.tests import test_hooks
    from hx.tests import test_uisource
    from hx.tests import test_kveditors

    suite = unittest.TestSuite()

    for module in ( test_kvtypes, test_kvstorage, test_kvsearch, test_kvclipboard, test_framework, test_kvservice, test_tagwiki_types, test_tagwiki_storage, test_tagwiki_service, test_tagwiki_viewblocks, test_tagtree, test_taglisttrees, test_settingssections, test_tagwiki_linknav, test_tagparentstree, test_kvmetaicons, test_hooks, test_uisource, test_kveditors ):

        suite.addTests( loader.loadTestsFromModule( module ) )

    return suite
