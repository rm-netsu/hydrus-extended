# Hydrus Extended

**Hydrus Extended** is a "thin fork" of the [hydrus network](https://github.com/hydrusnetwork/hydrus)
client: a portable layer of patches on top of the official upstream
release (v698) that adds an extensible **ext-services** system. The first
service is **KVMeta**: arbitrary "key → typed value" metadata for files.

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
   (10 hook points across 10 files; each calls into `hx.HXHooks.*` and is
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

## UI (English, client style)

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
- `extended → extended services`: overview of installed services and
  their versions;
- `extended → about / disclaimer`.

**Events.** A KVMeta change event is published after every write — open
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

- **0.1.0** — first release: the ext-service framework, the KVMeta
  service (typed values, manage dialog with per-type editors and a
  per-file view, browser, JSON export/import), `hx.kvmeta:` search
  predicates, the CLI, the portable build.

## Roadmap (ideas)

- a KVMeta value column / overlay in the file browser;
- automatic orphan cleanup on the `notify_new_physical_file_deletes`
  event;
- more ext-services on top of the framework.

## License

WTFPL — DO WHAT THE FUCK YOU WANT TO
(https://github.com/sirkris/WTFPL/blob/master/WTFPL.md), same as
upstream hydrus.
