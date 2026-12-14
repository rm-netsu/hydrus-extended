# Hydrus Extended

**Hydrus Extended** is a "thin fork" of the [hydrus network](https://github.com/hydrusnetwork/hydrus)
client: a portable layer of patches on top of the official upstream
release (v698) that adds an extensible **ext-services** system. The first
services are **KVMeta**: arbitrary "key → typed value" metadata for files,
and **TagWiki**: e621-style wiki pages for tags.

> ⚠️ **Disclaimer.** This is an unofficial, third-party tool for internal
> use, provided "as is", without warranty. The repository author is
> **not responsible** for any loss or corruption of your data and is
> **not affiliated** with the original hydrus author. Full text:
> [DISCLAIMER.md](DISCLAIMER.md). Always back up the whole `db` folder,
> including `*.ext-service.db`.

---

## Thin-fork principles

1. **Upstream is not vendored in the repository.** `build.py` downloads
   the v698 tarball from GitHub and verifies a pinned SHA-256
   (`hxmanifest.json`). Updating the fork = bump the tag + regenerate
   the patches.
2. **Everything new lives in the `hx/` package** — no new "smeared"
   changes inside upstream code.
3. **Upstream changes are only small hook patches** in `patches/`
   (15 hook points across 13 files; each calls into `hx.HXHooks.*` and is
   wrapped so a failure inside the extension can never crash the
   vanilla client).
4. **Separate database files.** Every ext-service keeps its data in its
   own `<name>.ext-service.db` next to `client.db`. The original client
   ignores these files → the database stays fully compatible in both
   directions.

## Patched upstream files

| Patch | File | Purpose |
|---|---|---|
| `0001` | `hydrus/client/ClientController.py` | start the ext-service manager after db init; stop it first on shutdown |
| `0002` | `hydrus/client/gui/ClientGUI.py` | `extended` menubar entry (between `pending` and `help`), window title, first-run disclaimer |
| `0003` | `hydrus/client/gui/pages/ClientGUIMediaResultsPanelThumbnails.py` | "manage → key-value metadata (KVMeta)" in the selection context menu |
| `0004` | `hydrus/client/gui/canvas/ClientGUICanvas.py` | the same entry in the two viewer menus |
| `0005` | `hydrus/client/search/ClientSearchParseSystemPredicates.py` | try `hx.kvmeta:` predicates in the system-predicate parse funnel |
| `0006` | `hydrus/client/search/ClientSearchAutocomplete.py` | treat `hx.kvmeta:` text like a possible system predicate |
| `0007` | `hydrus/client/db/ClientDBFilesQuery.py` | apply `hx.kvmeta:` predicates at the end of `GetHashIdsFromQuery` |
| `0008` | `hydrus/client/db/ClientDB.py` | suggest existing KVMeta keys in the empty-input autocomplete list |
| `0009` | `hydrus/client/search/ClientSearchPredicate.py` | let `hx.kvmeta:` predicates test a media result |
| `0010` | `hydrus/client/networking/api/ClientLocalServerCore.py` | route `hx.kvmeta:` API search strings through the system-predicate parser |
| `0011` | `hydrus/client/gui/lists/ClientGUIListBoxes.py` | "tag wiki…" item for the selected tag in every tag listbox context menu |
| `0012` | `hydrus/client/gui/ClientGUI.py` | `tags > parents` opens the hx **tag parents tree editor** (falls back to the built-in dialog on any error) |
| `0013` | `hydrus/client/gui/lists/ClientGUIListBoxes.py` | the right-click "manage parent relations" command on a tag opens the same tree editor |

## The KVMeta service

Stores "hierarchical key → typed value" pairs for files (identified by
their 32-byte sha256 hash). Database: `db/kvmeta.ext-service.db`.

**Value types:**

| Type | Storage | Text parsing (UI / CLI) |
|---|---|---|
| `integer` | int64 | `42`, `-7` |
| `string` | utf-8, ≤ 256 KiB | as-is |
| `float` | double (IEEE 754) | `1.5`, `1e10`; `nan` is rejected |
| `timestamp` | unix seconds, int64 | `1765440000` or ISO 8601 (`2026-12-11 00:00:00`, no zone = UTC) |
| `uuid` | 16 canonical bytes | `550e8400-e29b-41d4-a716-446655440000` |
| `boolean` | 0/1 | `true/false/yes/no/on/off/1/0` |

**Keys** are conventionally hierarchical, dot-separated:
`domain.sub-domain.property.specific`. Rules: segments of `a-z0-9` plus
`_-`, 1–128 characters each, up to 16 segments, up to 512 characters
total; case is normalised to lowercase. The `hx.` prefix is reserved
for the framework.

## Search predicates: `hx.kvmeta:`

Works everywhere a normal search runs — the page search box, favourite
searches, OR predicates, duplicate searches, and the client API (as a
"system predicate" string in the `tags` list). They also combine freely
with `system:` predicates and tags:

```
hx.kvmeta:<key>               files that have any value for <key>
hx.kvmeta:<key>=<value>       value equals <value>
hx.kvmeta:<key>!=<value>      key exists and value is not <value>
hx.kvmeta:<key><<value>       ordering over integer/float/timestamp
hx.kvmeta:<key><=<value>      (also > and >=)
-hx.kvmeta:<key>...           negation of any of the above
```

Examples:

```
hx.kvmeta:rating.score                  has a rating.score
hx.kvmeta:rating.score=10               rating.score is 10
hx.kvmeta:rating.score>=8               rating.score is 8 or more
hx.kvmeta:meta.title="hello world"      quoted strings keep spaces
hx.kvmeta:shot.date>=2026-12-11         ISO 8601 dates parse as UTC
-hx.kvmeta:meta.title                   files without a meta.title
```

Value parsing is type-tolerant: for `=` / `!=` every reading that parses
counts, so `=10` matches an integer `10` as well as a string `"10"`;
ordering operators accept integers, floats and timestamps (an ISO date
means midnight UTC of that day — use `>=` / `<` for whole-day ranges).
With an empty search box the autocomplete lists your existing keys as
ready-to-click `hx.kvmeta:<key>` predicates.

## The TagWiki service

e621-style wiki pages for tags. Every page is a small markdown document
(title, other names / aliases, body) **bound to one local tag domain** —
in v698 the local tag domains are the local tag services ("my tags",
"downloader tags", ...), so the same tag can carry different wiki
content per domain (e.g. a curated page in "my tags" and a raw,
auto-collected one in "downloader tags").

Database: `db/tagwiki.ext-service.db`, schema v1:

- one row per `( tag, tag_service_key )` — the *binding* is the pair;
- `tag`: cleaned lowercase `namespace:subtag` (validated, ≤ 1024 chars);
- `title`: optional display title (≤ 512 chars);
- `other_names`: up to 64 aliases (comma-separated in the ui, stored as
  a JSON array, case-insensitively deduplicated);
- `body`: markdown, ≤ 1 MiB utf-8;
- `created` / `modified` unix timestamps (created survives updates).

Search matches a substring over tag, title, other names **and** body,
with SQL `LIKE` wildcards escaped (`%` / `_` in the query are literal).
JSON export/import follows the same `*.ext-service.db is not in hydrus'
backups` rules as KVMeta; "purge orphaned pages" removes pages whose
tag domain was deleted (checked against the live services manager).

### Blocks derived from the main tag system (0.2.0)

The page dialog's **view** tab appends what the client itself knows
about the tag — even when the tag has no wiki page yet (opening such a
tag now stays on the view tab so this is immediately visible):

- **The following tags are aliased to this tag:** the tag's sibling
  chain (tags > siblings) minus the tag itself — every tag that
  collapses onto the same ideal tag;
- **This tag implicates:** the tag's parents (tags > parents);
- **The following tags implicate this tag:** the tag's children;
- **recent files with this tag (N, newest first):** up to 12 thumbnails
  of the newest files that carry the tag (all local file domains,
  newest first, `12+` when the search hit the cap).

The relations are read per tag domain — the same tag can have different
siblings/parents per service — and refresh on every domain switch.
Everything is one rich-text document, so it all scrolls *inside* the
view pane. Links: a tag link opens that tag's wiki page, a thumbnail
opens the file in a new page, "show them all in a new page" opens a
search page for the tag (same tag domain), and normal http(s) links in
the body still open in your browser.

The markdown itself is rendered by Qt's built-in engine
(`QTextBrowser.setMarkdown`, GitHub-ish dialect — headings, bold/
italic, lists, links, quotes, code blocks, rules, inline `file://`
images); links open in your browser. No new dependencies.

### Body markup: tag links and embedded thumbnails

The page body itself can reference other tags and files (0.6.0 syntax):

| you write | you get |
|---|---|
| `[[species:dog]]` | a link to that tag's wiki page |
| `[[character:jane harker\|Jane]]` | …with your own display text |
| `![[id:123]]` | an inline thumbnail of that file (by hash id) |
| `![[sha256:<64 hex chars>]]` | ditto, by sha256 hash |
| `![[kvmeta:art.source:deviantart]]` | ditto, the newest file whose kvmeta `art.source` equals `deviantart` |

Details:

- the `![[...]]` wrapper means *file embed*; the same inner text in
  plain `[[...]]` stays a tag link, and an `![[...]]` that is not an
  embed spec stays fully literal (no half-rendered `!`+link);
- clicking a tag link opens that tag's wiki page (same tag domain);
  clicking an embedded thumbnail opens the file in a new page;
- several files matching one `kvmeta:` lookup → the newest import wins
  (ties: lowest hash, deterministic); a ref matching no file renders a
  small `[file not found: …]` chip instead;
- a kvmeta value is everything up to the closing `]]` (spaces are
  fine); quote it (`![[kvmeta:k:"two words"]]`) only when it must
  contain `]]` itself; *(0.5.x pages written with the old bare
  `id:123`-style tokens must be rewrapped into `![[...]]` — the old
  forms now render as plain text)*;
- tokens inside `` `inline code` `` or fenced code blocks stay literal;
- the same token twice embeds once (one lookup); at most 64 distinct
  embeds per page (the rest stay literal);
- the embed boxes are pre-sized 96×96 and the thumbnails load async —
  the layout never reflows when they arrive (the same reserved-box
  trick as the recent-files row);
- the **preview** tab shows live tag links but only `[file: …]` chips
  for embeds (resolving thumbnails there would race the per-keystroke
  re-render).

## UI (English, client style)

- **tags > parents** — the **tag parents editor** replaces the
  built-in dialog (right-click *manage parent relations* on any tag
  opens it too; any error inside `hx` falls back to the vanilla
  dialog). One page per tag service, with a **switchable presentation**
  (radio box, remembered between sessions):

  - **tree view** (0.4.0): the whole parent graph as one tree where
    every tag appears exactly once — a single-parent tag hangs under
    its parent; a multi-parent tag hangs under a **branch node**
    labelled with its exact parent combination (`parent1 + parent2` —
    every unique combination is its own branch); a branch sits at the
    **nearest common ancestor** of its parents (directly under it, or
    under one anonymous `~` node that groups everything converging
    there). Editing: context menus (add child/parent tags, detach from
    any parent, strip a parent out of a combination, detach a whole
    branch), drag a tag onto another to connect or re-parent it, a
    quick-add row (`child -> parent`, paste-friendly, cartesian over
    multiple staged tags);
  - **two-pane view** (0.6.0): the old two-column layout — every
    `(child, parent)` pair in a status/child/parent/note list; entering
    tags into the children/parents workspace underneath narrows the
    list to those tags' whole up/down chains; 'add' cross-products the
    workspace, 'delete'/double-click detaches or loads a pair,
    import/export buttons included;

  both views share the filter box, the sync-status reporting, the
  pending/petitioned marks, the OK/content-update pipeline (identical
  semantics to the old dialog, tag repositories included) and the
  cycle handling (broken repository cycles are shown as marked extra
  roots instead of exploding);

- `manage → key-value metadata (KVMeta)` (file / selection context
  menu): key tree **with a current-value column** and a filter; the
  value editor is **specialised per type** — int64 spinner, float
  spinner (exponential notation included), text with a utf-8 byte
  counter, UTC date-time picker (+ "now" button + raw mode for
  seconds/ISO 8601), uuid with a generator, true/false choice; live
  parse preview; selecting a key **pre-fills the editor with the
  current value**. For a single file: "set value" / "remove value" for
  that file only; for a selection: "set/remove for all N files" (remove
  asks for confirmation), per-key value summaries and pre-fill with the
  common value. Removed and newly added keys stay in the list as
  "(not set)" rows;
- `extended → kvmeta browser`: global key table (type, file count,
  distinct value count), key deletion, distinct value view (double
  click works too), hash copying, JSON export/import, orphaned entry
  cleanup;
- **TagWiki** — right-click any tag (autocomplete dropdown, manage-tags
  dialog, media hover frames, ...) → `tag wiki…`: the page dialog with
  three tabs — **view** (rendered markdown + the tag-system blocks
  described above + recent files with their thumbnails), **edit**
  (title, comma-separated other names, markdown source,
  `markdown help`) and **preview** (the unsaved edits rendered live). A
  `tag domain` combo at the top binds the page to any of your local
  tag domains (`*` marks domains that already have a page; switching
  loads that binding; saving writes only the selected domain, other
  bindings are untouched). A tag without a page opens on view (the
  blocks show, "edit page" starts the page); a brand-new page dialog
  (no tag yet) opens straight on the edit tab;
- `extended → tagwiki browser`: all pages for one tag domain (or all
  domains at once), filterable, with a rendered preview pane, page
  creation / opening / multi-delete, JSON export/import and orphaned
  page cleanup;
- `extended → kvmeta icon rules`: edit the rules that draw icons on
  thumbnails for matching kvmeta values. A rule is a match (the same
  grammar as an inclusive `hx.kvmeta:` search predicate, minus the
  prefix — `meta.flag`, `source.quality>=8`, `-meta.flag`) plus an svg
  icon (a set of stock shapes or your own svg). All matching rules are
  drawn as one row in each thumbnail's top-right overlay, under the
  rating rows; the dialog has live match validation, a 16/24/32 px live
  icon preview and up/down ordering. Rules live in the framework db,
  so they follow the portable install;
- `extended → extended services`: overview of installed services and
  their versions;
- `extended → about / disclaimer`.

**Events.** A change event is published after every write — open
dialogs refresh themselves automatically (marshalled to the gui thread
via `CallAfterQtSafe`).

## The ext-service framework

To add a new service: create `hx/services/<name>/` with a class derived
from `HXService` (see `hx/services/kvmeta/`) and register it in
`hx/services/__init__.py`. The service automatically gets:

- its own `<name>.ext-service.db` file (WAL, single writer thread);
- schema versioning (`SCHEMA_VERSION` + a migration chain; a database
  newer than the code makes the service refuse to start — data is left
  untouched);
- a human-readable service version (`SERVICE_VERSION`, e.g. `0.1.0`);
- an entry in `extended → extended services`.

The framework registry lives in `db/hx.ext-service.db` (tables
`hx_service_info`, `hx_globals` — flags like the accepted disclaimer).

## Build and development

Requirements: Python 3.10+ (build and tests are stdlib-only).

```sh
python build.py fetch      # download v698 and verify the SHA-256
python build.py assemble   # build/hydrus-extended = upstream + patches + hx/
python build.py verify     # assemble to a temp dir + compileall + unit tests
                           # + every hydrus import of hx/ checked against the
                           #   assembled tree + patcher cross-check with GNU patch
python build.py portable   # dist/HydrusExtended-0.1.0-portable.zip
python build.py hotfix     # dist/HydrusExtended-0.1.0-hotfix.zip
                           # (hx/ only: extract over an older portable install)
python build.py src-dist   # dist/HydrusExtended-0.1.0-src.zip
python build.py fork-dist  # dist/hydrus-extended-0.1.0-fork.zip (this repo)
```

Tests only: `python -m unittest discover hx/tests -v` (no gui, no
hydrus install needed).

**Changing the patches.** Edit files directly under
`build/hydrus-extended/` after `assemble`, then:

```sh
python build.py patch build/hydrus-extended/hydrus/client/ClientController.py
python build.py verify
```

**Rebasing onto a new upstream:** update `tag` / `sha256` /
`tarball_url` / `extract_dir` in `hxmanifest.json`, run
`python build.py fetch`, then `python build.py assemble` — hooks that
no longer match immediately fail patch application (then fix the patch
files by hand).

## Portable build

Unzip `HydrusExtended-0.1.0-portable.zip` into any folder:

- **Windows:** a native Python 3.10–3.13 from python.org is required
  (the launcher finds it via `py`, the PATH, or the standard install
  folders — "Add to PATH" is not needed). Run `run_portable.bat`
  (double click) or `./run_portable.sh` from Git Bash / MSYS2 — on
  first run a `venv` is created and the dependencies are downloaded
  (internet needed once); the database lives in `<folder>/db`. Python
  builds from MSYS2/MinGW/Cygwin are incompatible with hydrus
  (different venv layout and binary wheels) — the launcher detects and
  skips them; a broken venv is recreated automatically.
- **Linux:** `python3` + `python3-venv`, run `./run_portable.sh`.

Moving the folder moves the whole application together with its data.
Going back to the original client: just run vanilla hydrus on the same
`db` folder — the `*.ext-service.db` files are ignored.

## CLI (tools/kvmeta_cli.py)

Works without the gui (and without a running client):

```sh
python tools/kvmeta_cli.py --db-dir db info
python tools/kvmeta_cli.py --db-dir db keys [--prefix rating]
python tools/kvmeta_cli.py --db-dir db dump --hash <sha256-hex>
python tools/kvmeta_cli.py --db-dir db set --hash <sha256-hex> --key rating.score --type integer --value 10
python tools/kvmeta_cli.py --db-dir db remove --hash <sha256-hex> --key rating.score
python tools/kvmeta_cli.py --db-dir db find --key rating.score --op '>=10'
python tools/kvmeta_cli.py --db-dir db values --key rating.score
python tools/kvmeta_cli.py --db-dir db export --path kvmeta.json
python tools/kvmeta_cli.py --db-dir db import --path kvmeta.json
python tools/kvmeta_cli.py --db-dir db purge-orphans   # cleans entries for hashes
                                                       # that no longer exist in client.master.db
```

## Compatibility and limits

- hydrus' own backup routine does **not** copy `*.ext-service.db` —
  copy them yourself or use the JSON export.
- Files deleted to the trash keep their metadata; files fully deleted
  from the db are cleaned by the "purge orphaned entries" button / CLI
  (a file known by hash but removed from all domains still counts as
  "known" — the cleanup is conservative).
- `hx.kvmeta:` predicates are stored as label predicates, so they
  survive in sessions and favourite searches. Inside the client API
  they ride along with system predicates (`search everything`
  permission rules apply).
- The gui code follows the upstream dialog idioms and is covered by
  byte-compilation, API review and unit tests, but was first exercised
  for real in one setup only — report anything odd.

## Version history

- **0.6.0** — three user-facing changes. **(1) TagWiki embeds use
  wiki-style brackets now**: `![[id:123]]`, `![[sha256:<hex>]]` and
  `![[kvmeta:key:value]]` (the value runs to the closing `]]` — spaces
  fine, quote only to include `]]`); the old bare `id:123`-style
  tokens render as plain text — rewrap existing pages. **(2) Fixed the
  `hx.kvmeta:` search predicates**: they parsed and the db-side filter
  worked, but the gui funnels dropped every label predicate, so
  clicking/entering one in the autocomplete did nothing. Two new
  upstream patches keep valid kvmeta labels in
  `ClientGUISearch.FilterAndConvertLabelPredicates` and
  `ClientGUIListBoxesData.ListBoxItemPredicate.GetSearchPredicates`
  (needs the src/portable build — the hx-only hotfix is not enough).
  **(3) The tag parents editor gained a switchable presentation**: a
  radio box flips between the 0.4.0 tree view and a new two-pane view
  (the old two-column layout: a status/child/parent/note pair list
  over a children/parents workspace whose tags narrow the list to
  their whole up/down chains); the choice is remembered.

- **0.5.1** — **hotfix**: every nullipotent dialog died on open with
  `NameError: name '_EnsureFrameLocationRegistered' is not defined` —
  `extended services`, the kvmeta browser, the tagwiki browser, a wiki
  page, `manage key-value metadata`, about and the disclaimer were all
  affected (the frame-location seeding call from 0.5.0 had lost its
  `HXUISettings.` module prefix). Fixed; a new static ui-source test now
  parses every `hx/ui` module and fails the build on any call to an
  undefined name, so a dropped prefix can never ship again.
- **0.5.0** — **kvmeta icon rules on thumbnails**: a new `extended →
  kvmeta icon rules` dialog manages ordered rules of *kvmeta match +
  svg icon* (stock shapes or custom svg, live match validation and a
  live icon preview); every thumbnail whose stored value matches a
  rule draws that icon in a new top-right overlay row under the rating
  rows. New UI persistence module (`HXUISettings`): dialog frame
  locations and splitter sizes are remembered between sessions.
- **0.4.0** — the built-in two-column "manage tag parents" dialog is
  replaced by a **tree editor** for parent-child tag relations: the DAG
  is laid out as a tree (one node per tag, a branch node per unique
  parent combination, an anonymous `~` node at the nearest common
  ancestor), editable through context menus, drag & drop and a quick-add
  row; filter, expand/collapse, pair import/export, pending/petitioned
  marks, per-service sync status, and the unchanged OK/commit pipeline.
  Reached from `tags > parents` and the tag right-click menu; falls
  back to the vanilla dialog if `hx` fails.
- **0.3.0** — TagWiki: the page body gains wiki markup — `[[tag]]` /
  `[[tag\|display]]` links between tags (routed to the target tag's wiki
  page, live in view *and* preview) and embedded inline thumbnails by
  `id:<hash id>`, `sha256:<hex>` or `kvmeta:<key>:<value>` (resolved
  against the main db and the kvmeta service, newest match wins, async
  thumbnails in pre-sized boxes, `[file not found]` chips for dead
  refs, tokens in code spans stay literal).
- **0.2.0** — TagWiki: the view tab gains e621-style blocks derived
  from the main tag system — sibling aliases ("The following tags are
  aliased to this tag:"), parent implications ("This tag implicates" /
  "The following tags implicate this tag:") — plus a recent-files row
  (up to 12 thumbnails, newest first, click-through to search pages);
  all shown even for page-less tags; in-document links (tag → wiki
  page, thumbnail → file page, http → browser). Fixed the view tab
  slightly overflowing the dialog (no more spurious outer scrollbars;
  the whole view, including the new blocks, scrolls inside the pane).
- **0.1.0** — first release: the ext-service framework, the KVMeta
  service (typed values, manage dialog with per-type editors and a
  per-file view, browser, JSON export/import), `hx.kvmeta:` search
  predicates, the CLI, the portable build, and the TagWiki service
  (per-tag markdown wiki pages bound to local tag domains, tag context
  menu entry, page dialog with view/edit/preview, browser, JSON
  export/import).

## Roadmap (ideas)

- a KVMeta value column in the file browser list (the thumbnail icon
  overlay of 0.5.0 covers the at-a-glance case);
- automatic orphan cleanup on the `notify_new_physical_file_deletes`
  event;
- TagWiki: auto-link `[[tag]]` mentions to other wiki pages, a wiki
  page in the media viewer, bulk import from e621 wiki dumps, tag
  counts next to the relation links;
- more ext-services on top of the framework.

## License

WTFPL — DO WHAT THE FUCK YOU WANT TO
(https://github.com/sirkris/WTFPL/blob/master/WTFPL.md), same as
upstream hydrus.
