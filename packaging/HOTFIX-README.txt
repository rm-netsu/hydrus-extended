Hydrus Extended {version} — hx/ package update
=======================================================================

What is new in {version} — the KVMeta side of the fork was reworked:

1. `hx.kvmeta:` search predicates. Filtering by KVMeta keys and values
   now works in every page search box, in favourite searches, inside
   OR predicates, in duplicate searches and through the client API —
   just like `system:` predicates:

        hx.kvmeta:rating.score            has a rating.score
        hx.kvmeta:rating.score=10         value equals 10
        hx.kvmeta:rating.score>=8         ordering (<, <=, >, >=)
        hx.kvmeta:shot.date>=2026-12-11   ISO 8601 dates (UTC)
        -hx.kvmeta:meta.title             files WITHOUT the key

   With an empty search box the autocomplete suggests your existing
   keys as ready-to-click predicates. Values are type-tolerant (=10
   matches an integer 10 as well as a string "10"); quoted values
   ("two words") keep their spaces.

2. The "manage -> key-value metadata (KVMeta)" dialog was reworked:
   - the value editor is specialised per data type:
     integer — a full int64-range spinner;
     float — a spinner with exponential notation (1e-9, 2.5e8) and inf;
     string — a multiline field with a utf-8 byte counter (256 KiB cap);
     timestamp — a UTC date/time picker with a calendar, a "now" button
       and a "raw" mode (unix seconds or ISO 8601) for values outside
       years 1-9999;
     uuid — a field with validation and a "generate" button (uuid4);
     boolean — a true/false choice.
     The live parse preview ("parsed ok: ..." / "cannot parse: ...")
     is kept for every type;
   - all current values are visible: the key tree gained a second
     "value" column. For a single file the tree reads as that file's
     "key -> value" table;
   - selecting a key pre-fills the editor with the current value (for
     a selection — with the common value, if all files share one);
   - a single file is edited "by itself": the buttons read "set value" /
     "remove value" and write only that file. For a selection of N
     files: "set for all N files" / "remove from all N files" (removal
     asks for confirmation), with coverage counters and value summaries
     ("N distinct values") in the tree;
   - removed and just-added keys stay in the list as "(not set)" rows —
     the selection no longer "jumps away" from under the cursor;
   - fixed a long-standing selection bug: after a programmatic key
     selection (filter, post-write refresh) the selection could stick
     to the previous key;
   - in the key browser (extended -> kvmeta browser) a double click on
     a key now opens its distinct value list.

3. Documentation (README, portable readme, this file) is English now,
   and the distribution version numbering was reset: nothing was ever
   published, so {version} is the first release number. If your current
   install shows a different version in the window title, that numbering
   is obsolete — the KVMeta service version (0.1.0) and the database
   schema are unchanged either way.

Installing (over an existing app folder)
----------------------------------------
1. Close the hydrus client if it is running.
2. Copy the `hx` folder from this archive over the app folder WITH
   REPLACEMENT (for example, in Git Bash:

     cp -r hx /c/Users/<you>/Downloads/HydrusExtended-portable/HydrusExtended/

   or drag the `hx` folder from the archive window into the app folder
   and confirm the replacement). Note: upstream hydrus files are not
   part of this hotfix, so the search predicates of point 1 need the
   matching full portable/src build — in an older install only the
   reworked manage dialog (point 2) becomes active.
3. Start the client as usual (run_portable.bat / run_portable.sh).

Nothing needs reinstalling: the venv, the dependencies and the database
(the db folder) are not touched. The KVMeta service version did not
change (0.1.0), the db schema is compatible, all your values stay in
place.

You can check that the update applied by the window title:
"Hydrus Extended {version}".
