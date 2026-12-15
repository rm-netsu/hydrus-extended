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
   (22 hook patches across 17 files; each calls into `hx.HXHooks.*` and is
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
| `0014` | `hydrus/client/gui/search/ClientGUISearch.py` | keep valid `hx.kvmeta:` label predicates through the autocomplete funnel (0.6.0 fix) |
| `0015` | `hydrus/client/gui/lists/ClientGUIListBoxesData.py` | let a label predicate hand out its own search predicates (the other half of the 0.6.0 fix) |
| `0016` | `hydrus/client/gui/lists/ClientGUIListBoxes.py` | six hooks that let hx lay a tag list out as a **namespace tree** (click-to-toggle, layout after sort/data-change, per-row indent, leaf rows drop the redundant `ns:` prefix, `GetNumTerms` counts real tags so the manage-tags tab counter stays right) |
| `0017` | `hydrus/client/gui/metadata/ClientGUIManageTags.py` | the manage-tags dialog's tag list is tree-capable (`manage tags dialog tag list` option) |
| `0018` | `hydrus/client/gui/canvas/ClientGUICanvasHoverFrames.py` | the media viewer tags hover window is tree-capable (`media viewer tag list` option) |
| `0019` | `hydrus/client/gui/pages/ClientGUISidebarQuery.py` | the search page's selection-tags sidebar is tree-capable (`search page tag list` option) |
| `0020` | `hydrus/client/gui/pages/ClientGUISidebarCore.py` | the other pages sidebar's selection-tags list, same option |
| `0021` | `hydrus/client/gui/canvas/ClientGUICanvas.py` | the tags the media viewer draws in its background before the hover window pops in follow the same tree setting |
| `0022` | `hydrus/client/gui/lists/ClientGUIListBoxes.py` | *expand all / collapse all namespaces* in every tag listbox context menu (tree mode only) |

(there is no patch for the options dialog — it is an hx dialog opened
from the `extended` menu, not a page injected into the native one.)

## The KVMeta service (0.2.0)

Stores "hierarchical key → typed value" pairs for files (identified by
their 32-byte sha256 hash). Database: `db/kvmeta.ext-service.db`,
schema v2.

### Storage and indexing (0.8.0)

Schema v2 rebuilds the entries table **WITHOUT ROWID** (the rows live in
the `(hash, key_id)` primary-key btree itself — one btree less, no rowid
indirection) and replaces the plain `(key_id)` index with the covering
`(key_id, hash)` — key-first lookups answer straight out of the index,
ordered by hash, no sort step. Key cleanup after removes probes only the
keys the remove actually touched (the affected keys come out of the
`DELETE ... RETURNING` for free on sqlite 3.35+, with a pre-pass
fallback below that) instead of re-scanning every key id in the table;
`ANALYZE` runs once after the migration. Timestamps pack their optional
extras into spare columns (`value_int` keeps whole seconds, so 0.1.0
rows and every ordering scan keep working; `value_real` holds the
microsecond fraction, `value_text` the stored zone).

Measured on 500k entries (200 keys × 2500 files), sqlite WAL:

| operation | 0.7.0 (v1) | 0.8.0 (v2) |
|---|---|---|
| bulk write, 500k entries | 1.03 s | 0.99 s |
| db file size | 52.5 MB | 46.6 MB |
| read 1000 files' values | 2.7 ms | 2.7 ms |
| key lookup "exists" (2500 rows) | 1.20 ms | 0.84 ms |
| key scan ">= value" (2500 rows) | 1.25 ms | 1.64 ms |
| remove 500 entries + key purge | 0.7 ms | 0.9 ms |

The one deliberate trade-off: a range scan over a whole key walks the
wider covering index (and the PK btree without the rowid hop), about
0.4 ms slower per 2500 rows — sub-millisecond in absolute terms and
user-paced, while the hot paths (per-file reads, key-exists lookups,
bulk writes, file size) all improve.

**Value types:**

| Type | Storage | Text parsing (UI / CLI) |
|---|---|---|
| `integer` | int64 | `42`, `-7` |
| `string` | utf-8, ≤ 256 KiB | as-is |
| `float` | double (IEEE 754) | `1.5`, `1e10`; `nan` is rejected |
| `timestamp` | unix seconds, int64 + optional microsecond fraction + optional stored zone | `1765440000`, `1765440000.5`, or ISO 8601 (`2026-12-11 00:00:00`, no zone = UTC; `2026-12-11T10:00:00Z`, `...+03:00`, `... EST` keep their zone with the value) |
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
Timestamp thresholds can carry a fraction and an explicit zone
(quote the value when it has a space):
`hx.kvmeta:shot.date>="2026-12-11 10:00:00.5 EST"`. Two timestamps are
equal when their **instants** are — `10:00 UTC` equals `13:00 GMT+3` —
and a stored fraction takes part in ordering (`> 10:00:00.5` really is
after the half second). With an empty search box the autocomplete lists
your existing keys as ready-to-click `hx.kvmeta:<key>` predicates.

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
view pane. Links: a tag link opens that tag's wiki page **in the same
window** (a history entry — see the navigation history bullet below;
the right-click menu on a link offers a new window, and the default is
configurable), a thumbnail opens the file in a new page, "show them all
in a new page" opens a search page for the tag (same tag domain), and
normal http(s) links in the body still open in your browser.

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
- the **preview** tab renders the same embeds as real thumbnails too
  (0.7.0): the boxes are reserved first, the lookups and thumbnails
  load async, and a ref that matches no file collapses into the
  `[file not found: …]` chip — same pipeline as the view tab, and the
  browser's preview panel (below) does it too.

## UI (English, client style)

- **File tag lists as namespace trees** (0.7.0) — the three places
  hydrus shows the tags of files can each switch between the flat list
  and a tree grouped by namespace:

  - the **search page** sidebar ("selection tags"),
  - the **manage tags dialog** (the "tags" box),
  - the **media viewer** tags hover window.

  The tree follows the TagWiki-browser layout: every namespace is a
  grouping node (`+` collapsed / `-` expanded, click to toggle), dotted
  sub-namespaces nest (`ns.subns:bbb` hangs under `ns` → `subns` →
  `bbb`), unnamespaced tags sit at the root next to the namespace
  nodes, and a branch shows the sum of its tag counts (where the flat
  list shows counts at all). **Leaf rows show the bare subtag** — the
  namespace is the grouping row above them, so `character:jane`
  renders as `jane` under `character` (the client's own
  show-namespaces setting keeps working: a hidden prefix was never
  there to drop). In the media viewer, the tags drawn in the canvas
  background before the hover window pops in follow the tree setting
  too, mirroring the hover window exactly. Collapsed branches keep
  working for everything downstream: a collapsed node answers
  tag-context queries (autocomplete context tags, copy commands,
  "select files with tags") with its whole branch, and expanding
  regenerates the rows from the live counts. **Each place has its own
  switch** — `extended > options` → `tag presentation` page → *file tag
lists*, flat list by default, applied to open lists immediately and
remembered between sessions. The native listbox machinery is
untouched in flat mode (zero layout changes); the tree is pure
presentation — searches, tag editing and the context menus work
exactly as in the flat list.

  **Collapsible namespaces, properly (0.8.0)** — a click on a grouping
row toggles its branch open/closed (as in 0.7.0), and now the state
**is remembered per namespace path and per place**, between dialogs
and sessions: close the `character` branch in the manage-tags dialog
and every later tree opens it closed. The right-click menu gained
**expand all / collapse all namespaces** (tree mode only), a
**new namespace branches start collapsed** option turns the first
view of a busy tree into a compact overview, and the **indent width**
is a setting (0–16 characters of the list font, 4 by default, 0 =
flat-left). The manage-tags dialog's per-service tab counter counts
**real tags** again — grouping rows are not tags, and folding a
branch no longer changes the number.

- **The extended options dialog** (0.7.0) — `extended > options` opens
a standalone clone of the native options dialog holding every
service and framework setting in one place: the same listbook of
pages, the same remember-the-last-page behaviour, the same options
search box (sitting **on top** of the pages since 0.8.0), the same
OK-commits-everything flow:

  - **`extended`** — the framework page: the version blurb (the file
    tag list choices moved to their own page in 0.8.0);
  - **`tag presentation`** (0.8.0, named after the native one) — how
    the file tag lists draw: the per-place flat / namespace-tree
    choices, the tree **indent width**, and **new namespace branches
    start collapsed**;
  - **`kvmeta`** / **`tagwiki`** — one section per ext-service
    (version + running state + its dialogs + its settings — the
    kvmeta section holds the **timestamp display timezone** (0.8.0:
    UTC / system local / `GMT+n` / named zones — how timestamps render
    and what zone the manage-dialog date picker runs in; a value can
    still carry its own stored zone, which wins), the tagwiki section
    holds the link-navigation default and the browser's page-list
    presentation). This is the ground work for
    per-service settings: a service registers a section in
    `hx/ui/HXSettingsSections.py` (title + panel factory,
    `module:Class` paths supported) and future settings grow there
    without touching the options dialog again. No upstream patch is
    involved — the dialog is pure hx and opens from the `extended`
    menu.

- **KVMeta copy / paste** (0.7.0) — keys and values travel over the
  clipboard, selected or in bulk:

  - the manage dialog's **`copy`** takes the selected key + value,
    **`copy all`** every key the selection agrees on one value for
    (keys with mixed values across the files are skipped and listed
    in the confirmation — a copy never silently picks one file's
    value), and **`paste`** writes the clipboard back onto every
    selected file (after a confirm that names the counts);
  - the copy format is small JSON with the exact types
    (`{ "art.rating": { "type": "integer", "value": 4 } }`) — a
    lossless round trip for every type including uuid / timestamp /
    float; paste also accepts hand-written `key: value` lines
    (`art.source: https://...`, `=` and tab work too) with type
    inference (integer → float → boolean → timestamp → uuid →
    string), and reports every line it could not read instead of
    failing;
  - the kvmeta browser gained **`copy keys`**: the selected key
    names, or every key visible under the filter when nothing is
    selected (bulk).

- **TagWiki embeds in the previews** (0.7.0) — the page dialog's
  preview tab and the browser's preview panel render `![[...]]` file
  embeds as real thumbnails now (reserved boxes, async lookups,
  `[file not found]` chips for dead refs — the same pipeline as the
  view tab; new shared module `hx/ui/HXTagWikiEmbeds.py`). In the
  browser preview, tag links open the page dialog and clicking an
  embed opens the file.

- **TagWiki navigation history** (0.7.0) — the page viewer keeps a
  browser-style history: **`← back` / `forward →`** walk the pages
  you opened in this window (each entry remembers the tag *and* the
  tag domain). A click on a `[[tag]]` link navigates **in the same
  window** by default (view and preview alike); the right-click menu
  on a link always offers *open here* / *open in a new window*, and
  the default itself is a setting (options → `tagwiki` → *tag links
  in the page viewer*).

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
  counter, date-time picker in the effective zone (+ "now" button, an
  optional microsecond-fraction field and an explicit-zone choice,
  raw mode for unix seconds with fractions / ISO 8601 with zones), uuid
  with a generator, true/false choice; live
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
  page cleanup; the page list shows flat or as a **namespace tree**
  (radio box, choice remembered — dotted sub-namespaces nest);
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
`hx_service_info`, `hx_globals` — flags like the accepted disclaimer —
and `hx_ui_settings`, the per-key ui state store: 0.8.0 moved every ui
setting out of one JSON blob into **one row per setting**, read through
an in-process cache and written as small asynchronous upserts that the
db worker thread serialises, flushed synchronously at shutdown).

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
- Namespace-tree tag lists (0.7.0) are pure presentation, with two
  soft edges: keyboard navigation can land on (and select) a grouping
  row — it simply owns no tags, so tag actions ignore it — and the
  manage-tags autocomplete context narrows to the *visible* tags
  (a collapsed branch answers copy / context queries as a whole, but
  the "already on the file" filter of the add-tag box only sees
  expanded rows). An unnamespaced tag that is itself a namespace
  (`ns` and `ns:x` both existing) keeps its children always visible —
  its own row is a real, selectable tag row.
- The gui code follows the upstream dialog idioms and is covered by
  byte-compilation, API review and unit tests, but was first exercised
  for real in one setup only — report anything odd.

## Version history

- **0.8.0** — the trees grow memory, the options dialog gets its own
  tag page, timestamps learn time zones and fractions, and KVMeta
  storage is rebuilt leaner. **(1) Tab-title counters count tags** —
  the manage-tags dialog's per-service tab counter included the
  namespace grouping rows of the tree view in its number (and wobbled
  when branches folded); `GetNumTerms` now asks the tree controller
  for the real tag count (patch 0016, sixth hook). **(2) Namespaces are
  properly collapsible** — click-to-toggle as before, plus the
  expand/collapse state is **remembered per namespace path and per
  place** (between dialogs and sessions), *expand all / collapse all
  namespaces* in the tag-list context menu (patch 0022), a *new
  namespace branches start collapsed* option, and a configurable tree
  **indent width** (0–16 characters). **(3) A `tag presentation`
  options page** — the per-place file tag list choices moved off the
  `extended` page onto their own page, named after the native options
  dialog's own tag presentation page, together with the two new tree
  settings; the options dialog's **search box moved to the top**.
  **(4) UI state persistence rebuilt** — one JSON blob under a global
  flag became **one row per setting** in a new `hx_ui_settings` table
  (framework schema v2, migrated on boot): reads hit an in-process
  cache, writes are small asynchronous upserts serialised on the db
  worker (no more read-modify-write of the whole blob per change),
  flushed at shutdown; the kvmeta and tagwiki browsers now remember
  their **column widths** too. **(5) Timestamps learn zones and
  fractions** — a kvmeta option picks the **display timezone** (UTC /
  system local / `GMT+n` / named); a timestamp value can carry an
  **explicitly stored zone** (`UTC`, `GMT+3`, `EST`, ... — parsed from
  ISO 8601 offsets or typed into the editor's zone choice) and a
  **microsecond fraction** (entered in the fraction field or parsed
  from `.5`-style input); both display, round-trip through storage,
  JSON / clipboard and the CLI, and take part in search predicates
  (`>="2026-12-11 10:00:00.5 EST"`); equality compares **instants**
  (the stored zone never blocks a match). **(6) KVMeta storage and
  indexing optimised** (service 0.2.0, schema v2) — `kvmeta_entries`
  rebuilt WITHOUT ROWID, the `(key_id)` index became the covering
  `(key_id, hash)`, `ANALYZE` after migration, and key cleanup after
  removes probes only the touched keys (`DELETE ... RETURNING` with a
  fallback): -11% file size, -30% key-exists lookups, slightly faster
  writes; one documented trade-off — whole-key range scans are
  ~0.4 ms slower per 2500 rows (see the benchmark table above).
  **(7) A leftover broken patch is gone** — a stale `0021-options-hx-
  pages.patch` (a pre-0.7.0 design remnant calling a hook that does
  not exist) had crept back into the repository and would have crashed
  the native `file > options` dialog on a build from HEAD; the released
  0.7.0 zips never contained it, and a new test now guards that every
  patch only calls `HXHooks` functions that actually exist.

- **0.7.0** — the tree features, the extended options dialog, and the
  wiki viewer grown up. **(1) The TagWiki browser's page list can be a
  tree grouped by namespace** now: a radio box above the list flips
  between the flat list (unchanged) and a tree where every namespace is
  a grouping node, dotted sub-namespaces nest (`ns.subns:bbb` hangs
  under `ns` → `subns` → `bbb`), and unnamespaced tags sit at the root.
  Siblings sort case-insensitively with grouping nodes and leaves
  interleaved; the top level starts expanded, deeper levels collapsed;
  the filter prunes whole branches; a leaf still shows title /
  last-modified and opens its page (a tag with pages on several tag
  domains carries all of them on one leaf — select it to preview/open
  the first, delete to remove them all). Leaves show the bare subtag —
  the namespace is the node above. The choice is remembered
  between sessions (`tagwiki_list_mode_v1` ui setting; new pure module
  `hx/ui/HXTagTree.py` builds the layout). **(2) The file tag lists can
  be trees too** — the search page sidebar, the manage tags dialog and
  the media viewer tags hover each switch between the flat list and the
  same namespace tree (grouping nodes `+`/`-` click to expand/collapse,
  dotted sub-namespaces nest, branches sum their counts, **leaf rows
  drop the redundant `ns:` prefix** — the namespace is the grouping row
  above — and the media viewer's background copy of the list, drawn in
  the canvas before the hover window pops in, follows the tree too, a
  collapsed branch still answers copy / autocomplete-context queries with its
  whole tag set). The switches live in the **extended options dialog**
  (one choice per place, flat by default, applied to open lists
  immediately); new module `hx/ui/HXTagListTrees.py`, five thin hooks
  in `ClientGUIListBoxes.py` + one attach hook per construction site
  + one background-drawing hook in `ClientGUICanvas.py`
  (patches 0016–0021). **(3) `extended > options`** opens a standalone
  clone of the native options dialog with every service and framework
  setting in one place: the `extended` framework page (the tag list
  choices) plus one section per registered ext-service (`kvmeta`,
  `tagwiki`) — the service-section registry
  (`hx/ui/HXSettingsSections.py`, pure + lazily resolved factories) is
  the ground work for future per-service settings; no upstream patch is
  involved, the dialog is pure hx. **(4) KVMeta keys and values copy
  and paste** — `copy` / `copy all` / `paste` in the manage dialog
  (selected or bulk; mixed-value keys are skipped and reported, never
  silently picked) and `copy keys` in the browser (selected, or all
  visible under the filter); the copy format is typed JSON, paste also
  reads hand-written `key: value` lines with type inference (new
  `hx/services/kvmeta/KVClipboard.py`). **(5) TagWiki previews render
  file embeds** — the page dialog's preview tab and the browser's
  preview panel resolve `![[...]]` tokens and load their thumbnails
  exactly like the view tab (reserved boxes, async lookups,
  `[file not found]` chips; shared `hx/ui/HXTagWikiEmbeds.py`; the
  browser preview's tag links open the page dialog, embeds open the
  file; the browser dialog's pane minimums shrank so the preview can
  never push the window past the screen — the dialog itself no longer
  grows scrollbars on small displays). **(6) The TagWiki viewer
  navigates in place** — a `[[tag]]` link click opens the page in
  the same window and records a history
  entry (`← back` / `forward →`, entries remember tag + tag domain),
  the right-click menu on a link offers *open here* / *open in a new
  window*, and the click default itself is a setting (options →
  `tagwiki` → *tag links in the page viewer*; `hx/ui/HXTagWikiLinkNav.py`).
  **(7) `hxmanifest.json` is trimmed** to the fields the build really
  reads: version, upstream, services (name / technical_name /
  description / license are gone — the name lives in `hx.HX_NAME`, the
  license in the per-file headers and the README).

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
- value-ordered indexes (`key_id, value_int` / `value_real`) for
  KVMeta keys that grow huge, if range searches over big keys ever
  become a bottleneck;
- automatic orphan cleanup on the `notify_new_physical_file_deletes`
  event;
- TagWiki: a wiki page in the media viewer, bulk import from e621 wiki
  dumps, tag counts next to the relation links;
- more ext-services on top of the framework.

## License

WTFPL — DO WHAT THE FUCK YOU WANT TO
(https://github.com/sirkris/WTFPL/blob/master/WTFPL.md), same as
upstream hydrus.
