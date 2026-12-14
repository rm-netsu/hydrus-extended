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
Ext-services installed: kvmeta 0.1.0 (key-value metadata), tagwiki 0.3.0 (per-tag wiki pages)

Also included: the tag parents tree editor, kvmeta icon rules on
thumbnails (extended -> kvmeta icon rules).

Service databases live next to client.db:
    hx.ext-service.db      framework registry and flags
    kvmeta.ext-service.db  key-value metadata storage
    tagwiki.ext-service.db per-tag wiki pages (markdown)

This is an unofficial internal tool. It is not affiliated with the
original hydrus author. No warranty is given for any data damage --
see "extended -> disclaimer" for the full text.'''


TAGWIKI_MARKDOWN_HELP = '''TagWiki pages are written in markdown, rendered by the client's own Qt engine (GitHub-ish dialect).

The basics:

# big heading
## smaller heading
### even smaller

**bold text**, *italic text*, `inline code`

- a bullet list item
- another item

1. a numbered list
2. another item

[a link](https://example.com)

> a quotation block

---  (a horizontal rule)

```
a fenced code block
```

![an image](file:///C:/some/path/picture.png)

Tags and files:

[[species:dog]]                      a link to that tag's wiki page
[[character:jane harker|Jane]]       ...with your own display text

![[id:123]]                          an inline thumbnail of file id 123
![[sha256:<64 hex chars>]]           ditto, by sha256 hash
![[kvmeta:art.source:deviantart]]    ditto, the newest file whose kvmeta
                                     'art.source' equals 'deviantart'

Clicking a tag link opens that tag's wiki page; clicking an embedded
thumbnail opens the file in a new page. If several files match one
kvmeta lookup the newest import wins. A ref that matches no file shows
a small 'file not found' chip instead.

Notes:
- the '![[...]]' wrapper means file embed; the same inner text in plain
  '[[...]]' stays a tag link
- a kvmeta value is everything up to the closing ']]' (spaces are
  fine); quote it ("double quotes") only if it must contain ']]'
  itself
- tokens inside `inline code` or fenced code blocks stay literal
- the preview tab shows file embeds as `[file: ...]` chips (they load
  on the view tab); tag links are live in both
- leading spaces matter for lists and code blocks
- links open in your web browser; local file:// image links render inline
- the view tab automatically appends what the main tag system knows about
  the tag (sibling aliases, parent implications) and the newest files with
  it -- you do not need to write those yourself'''
