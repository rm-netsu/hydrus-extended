# Hydrus Extended — WTFPL

"""The ext-service settings-section registry (0.7.0).

Every ext-service registers one section here, and the extended options
dialog (``HXDialogOptions.ManageExtendedOptionsPanel``, opened through
``extended > options``) turns each registration into its own page.

A registration is ``( service_name, page_title, factory_name )`` where
``factory_name`` is either

* an attribute of ``hx.ui.HXOptionsPages`` (e.g. ``'KVMetaOptionsPanel'``),
  or
* a ``'module:AttributeName'`` dotted path for services that grow their
  own options module later (resolved lazily, so nothing but the dialog
  build ever imports it).

This module is intentionally free of Qt and hydrus imports: the
registry is plain data, and hx/tests exercise it directly.
"""

# ( service_name, page_title, factory_name )

_service_settings_sections: list = []
_defaults_registered = False


def RegisterServiceSettingsPage( service_name: str, page_title: str, factory_name: str ) -> None:
    """Register one ext-service section; first registration of a
    service wins, so nobody can silently shadow anybody."""

    if not isinstance( service_name, str ) or not service_name:

        raise ValueError( 'service_name must be a non-empty string' )

    if not isinstance( page_title, str ) or not page_title:

        raise ValueError( 'page_title must be a non-empty string' )

    if not isinstance( factory_name, str ) or not factory_name:

        raise ValueError( 'factory_name must be a non-empty string' )

    for ( existing_name, _title, _factory ) in _service_settings_sections:

        if existing_name == service_name:

            return

    _service_settings_sections.append( ( service_name, page_title, factory_name ) )


def GetServiceSettingsPageRegistrations() -> list:
    """Every registered section, in registration order."""

    _EnsureDefaultSectionsRegistered()

    return list( _service_settings_sections )


def ResolveSettingsPageFactory( factory_name: str ):
    """The panel factory callable behind a factory_name.

    Only ever called while the options dialog is being built, so the
    (Qt-importing) module it points at is imported lazily here.
    """

    if ':' in factory_name:

        ( module_name, attribute_name ) = factory_name.split( ':', 1 )

        import importlib

        module = importlib.import_module( module_name )

        return getattr( module, attribute_name )

    from hx.ui import HXOptionsPages

    return getattr( HXOptionsPages, factory_name )


def ClearServiceSettingsPages() -> None:
    """Reset the registry (tests use this)."""

    global _defaults_registered

    _service_settings_sections.clear()

    _defaults_registered = False


def _EnsureDefaultSectionsRegistered() -> None:

    global _defaults_registered

    if _defaults_registered:

        return

    _defaults_registered = True

    # the two 0.7.0 ext-services; their panels live in HXOptionsPages

    RegisterServiceSettingsPage( 'kvmeta', 'kvmeta', 'KVMetaOptionsPanel' )
    RegisterServiceSettingsPage( 'tagwiki', 'tagwiki', 'TagWikiOptionsPanel' )
