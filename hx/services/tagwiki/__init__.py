# Hydrus Extended — WTFPL

"""The TagWiki ext-service: e621-style wiki pages for tags.

Every page is bound to exactly one local tag domain (a local tag service
key), so the same tag can carry different wiki content per domain.
Pages are markdown and rendered by the ui layer with Qt's own markdown
support. Data lives in `<db dir>/tagwiki.ext-service.db`.
"""
