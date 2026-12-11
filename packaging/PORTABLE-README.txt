Hydrus Extended — portable build (Windows / Linux)
====================================================

This is a self-contained folder of "Hydrus Extended {version}" — a thin
fork of hydrus (upstream v698) with the KVMeta service (arbitrary
key-value metadata for files).

ATTENTION / DISCLAIMER
----------------------
Hydrus Extended is an unofficial, third-party tool for internal use,
provided "as is", without warranty of any kind. The repository author
is NOT responsible for any loss or corruption of your data or files.
The project is not affiliated with, or endorsed by, the author of the
original hydrus (hydrus network / hydev).

Before updating or running maintenance, back up the whole db folder,
including the *.ext-service.db files.

Launching (Windows)
-------------------
1. Install Python 3.10 - 3.13 from https://www.python.org
   (the "Add to PATH" checkbox is not required: the launcher finds
   Python via 'py' and the standard install folders).
2. Run run_portable.bat (double click) or, from Git Bash / MSYS2,
   ./run_portable.sh — both are equivalent.
   On first run a venv is created and the dependencies are downloaded
   (internet is needed once).
3. The client starts with its database in the db subfolder of this
   folder.

IMPORTANT: you need a "native" Python from python.org. A Python that
came with MSYS2 / MinGW / Cygwin (for example
C:\msys64\ucrt64\bin\python3.12.exe) will NOT work: its venv uses a
different folder layout (bin/ instead of Scripts\) and hydrus' binary
wheel packages are incompatible with it. The launcher detects and skips
such builds automatically.

Launching (Linux)
-----------------
1. Install python3 and python3-venv (for example:
   sudo apt install python3 python3-venv).
2. Run ./run_portable.sh
   On first run a venv is created and the dependencies are downloaded
   (internet is needed once). You may additionally need system
   libraries for Qt/video — see the hydrus "running from source"
   documentation.

Troubleshooting
---------------
"FileNotFoundError: [WinError 2] The system cannot find the file
specified" on first run means the venv tried to use an MSYS2 Python:
delete the venv folder, install Python 3.10 - 3.13 from python.org and
run the launcher again (the launcher also recreates a broken venv by
itself).

"no usable native Windows Python 3.10 - 3.13 was found" — there is no
native Python of a suitable version on this machine: install it from
python.org (see above). If Python was just installed, open a NEW
terminal window.

Portability
-----------
The whole database (the db folder, including kvmeta.ext-service.db and
hx.ext-service.db) lives inside this folder — you can move it to
another drive or computer as a whole.

Going back to the original client
---------------------------------
The original hydrus ignores the *.ext-service.db files, so you can open
this same db folder with the vanilla client — the KVMeta metadata will
simply not be visible there (and will not be deleted).

What is where
-------------
hydrus_client.pyw/.py ....... client entry point
hx/ ........................ Hydrus Extended code (KVMeta service + ui)
db/hx.ext-service.db ........ ext-service registry and flags
db/kvmeta.ext-service.db .... KVMeta data
tools/kvmeta_cli.py ......... console tool (export/import/cleanup)

Client menus: "extended" — the kvmeta browser, the services overview,
about, disclaimer. File context menu: "manage -> key-value metadata
(KVMeta)".

Searching by KVMeta
-------------------
Type an hx.kvmeta: predicate into any page search box, just like a
system: predicate:

    hx.kvmeta:rating.score            files that have a rating.score
    hx.kvmeta:rating.score=10         value equals 10
    hx.kvmeta:rating.score>=8         numeric/timestamp ordering
    hx.kvmeta:shot.date>=2026-12-11   ISO 8601 dates (UTC)
    -hx.kvmeta:meta.title             files WITHOUT a meta.title

With an empty search box the autocomplete lists your existing keys as
ready-to-click hx.kvmeta:<key> predicates. Values are type-tolerant:
=10 matches an integer 10 as well as a string "10". Quoted values
("two words") keep their spaces.
