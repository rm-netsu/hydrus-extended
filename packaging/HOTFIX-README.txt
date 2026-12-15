Hydrus Extended {version} — update notes
=======================================================================

What is new in {version} — six changes:

1. The tag lists' namespaces are properly collapsible. A click on a
   grouping row still toggles its branch, and now:

       - the expand / collapse state is REMEMBERED per namespace and
         per place -- close 'character' in the manage tags dialog and
         every later tree (this session and the next) opens it closed;
       - the right-click menu of a tree list offers 'expand all
         namespaces' / 'collapse all namespaces';
       - a new option 'new namespace branches start collapsed' opens a
         busy tree as a compact overview;
       - the tree indent width is a setting (0-16 characters of the
         list font, 4 by default).

   All of it lives in extended > options > 'tag presentation' -- the
   per-place flat / tree choices moved from the 'extended' page onto
   this new page (named after the native options dialog's own tag
   presentation page).

2. The manage tags dialog's tab counter counts tags again. In tree
   mode the namespace grouping rows were counted as tags (and the
   number wobbled when a branch folded); the counter now answers the
   real tag count, folding or not.

3. Timestamps learn time zones and fractions (KVMeta 0.2.0).

       - extended > options > kvmeta > 'timestamps': pick the DISPLAY
         time zone -- UTC (default), your system's local time, a fixed
         GMT+n or a named zone (EST, MSK, JST, ...). Every timestamp
         without its own zone renders in it, and the manage dialog's
         date picker runs in it.
       - a timestamp value can carry an EXPLICITLY STORED zone --
         parsed from '2026-12-11T10:00:00Z', '...+03:00' or '... EST',
         or picked in the editor's zone choice. It displays with the
         value and survives storage, JSON export, the clipboard and
         the CLI.
       - an optional microsecond FRACTION -- a small '.ffffff' field
         in the editor, or parsed from '1765440000.5' /
         '2026-12-11 10:00:00.123'.
       - searches follow: hx.kvmeta:shot.date>="2026-12-11 10:00:00.5
         EST" (quote values with spaces). Two timestamps are equal
         when their instants are ('10:00 UTC' equals '13:00 GMT+3'),
         and the fraction takes part in ordering.

4. KVMeta storage and indexing are rebuilt (schema v2, migrated on
   first start). The entries table is WITHOUT ROWID (the rows live in
   the primary-key btree itself -- one btree less, 11% smaller files)
   and the key index became a covering (key_id, hash) -- key lookups
   answer straight out of the index, 30% faster on the benchmark.
   Key cleanup after removes probes only the keys the remove touched
   instead of re-scanning every key id. One documented trade-off: a
   range scan over one whole key is ~0.4 ms slower per 2500 rows.

5. UI state is stored better. Every ui setting (view modes, splitter
   sizes, last pages, tree states, ...) moved from one JSON blob into
   one ROW PER SETTING (new hx_ui_settings table, migrated from the
   blob on boot): reads hit an in-memory cache, writes are small
   background upserts -- no more rewriting the whole blob per change.
   The kvmeta and tagwiki browsers also remember their column widths
   now.

6. The options dialog's search box moved to the top, above the pages.

Also: a stale leftover patch (a pre-0.7.0 design remnant calling a
hook that does not exist, which would have crashed the native
'file > options' dialog on a build from the repository HEAD) is
deleted, and a new test guards that every patch only calls HXHooks
functions that actually exist. The released 0.7.0 zips never
contained it.

Installing (over an existing app folder)
----------------------------------------
{version} patches new upstream files (the tag-tree menu hook), so the
hotfix zip is NOT enough this time -- extract the full src zip over
your install folder WITH REPLACEMENT:

  1. extract HydrusExtended-{version}-src.zip
  2. copy the contained hx/ AND hydrus/ folders over
     <your install>/ WITH REPLACEMENT

     Windows (the install from the original README):

         cp -r hx hydrus /c/unirepo/portable/hydrusextended-0.1.0/

The venv, the dependencies and the main database are not touched.
Your kvmeta.ext-service.db IS migrated on first start (schema v1 ->
v2: the entries table is rebuilt WITHOUT ROWID and its key index
rebuilt as covering -- automatic, one transaction, your data is
copied row for row; a backup of the whole db folder including the
*.ext-service.db files is always a good idea before updating). The
KVMeta service becomes 0.2.0, TagWiki stays 0.3.0.

You can check that the update applied by the window title:
"Hydrus Extended {version}".
