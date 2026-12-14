Hydrus Extended {version} — update notes
=======================================================================

What is new in {version} — six changes:

1. All Hydrus Extended settings live in one place now: the menu
   'extended > options' opens a standalone clone of the native options
   dialog (same page list, same search box, same OK-applies-everything
   behaviour).

       extended          the framework settings (file tag lists:
                         flat / namespace tree, per place)
       kvmeta            the kvmeta service section
       tagwiki           the tagwiki service section (link navigation,
                         browser page list)

   Every ext-service gets its own section there; future services
   register theirs without touching the dialog again.

2. KVMeta keys and values copy and paste. In 'manage key-value
   metadata':

       copy          the selected key and its value
       copy all      every key the selection agrees on one value for
                     (keys with mixed values across the files are
                     skipped and reported -- a copy never silently
                     picks one file's value)
       paste         the clipboard back onto every selected file

   The copy format is small typed JSON and round-trips exactly;
   paste also accepts hand-written lines

       art.source: https://example.com/x
       art.rating = 4

   and infers the value types. The kvmeta browser gained 'copy keys'
   (the selected keys, or every key visible under the filter).

3. TagWiki previews render file embeds. The page dialog's preview tab
   and the browser's preview panel resolve ![[id:..]] / ![[sha256:..]]
   / ![[kvmeta:..]] tokens and load their thumbnails exactly like the
   view tab (a ref matching no file shows a small 'file not found'
   chip). In the browser preview, tag links open the page dialog and
   clicking an embed opens the file. The browser window also keeps
   itself inside your screen now: both panes scroll on their own, so
   the dialog no longer grows scrollbars when a preview is showing.

4. The TagWiki page viewer navigates in place. Clicking a [[tag]] link
   opens that page in the SAME window and records a history entry --
   the 'back' / 'forward' buttons above the tag row walk it (every
   entry remembers the tag and the tag domain). The right-click menu
   on a link always offers 'open here' and 'open in a new window', and
   the click default itself is configurable:
   extended > options > tagwiki > 'tag links in the page viewer'.

5. The TagWiki browser's page list can be a TREE (radio box above the
   list, choice remembered):

       + artist
           ar1
       + character
           ch1
           ch2
       + ns
           aaa
           + subns
               bbb
               ccc

   Dotted namespaces nest (ns.subns:bbb hangs under ns -> subns ->
   bbb); a leaf still shows title / last-modified, a double-click opens
   the page, and the filter prunes whole branches. Also switchable in
   extended > options > tagwiki.

6. The file tag lists can be trees too, each place switchable on its
   own (extended > options > extended > 'file tag lists'):

       - the search page sidebar ('selection tags'),
       - the manage tags dialog,
       - the media viewer tags hover window.

   Grouping nodes expand / collapse on click, branches sum their tag
   counts, and a collapsed branch still answers copy /
   autocomplete-context queries with its whole tag set. Leaf rows show
   the bare subtag -- the namespace is the grouping row above them --
   and in the media viewer the tags drawn in the canvas background
   (before the hover window pops in) follow the tree setting too. The
   switches apply to open lists immediately.

Also: hxmanifest.json dropped its name / technical_name /
description / license fields (the build never needed them; the name
and license live in the code headers and README).

Installing (over an existing app folder)
----------------------------------------
0.7.0 patches new upstream files (the tag-tree hooks, the media
viewer background tags), so the hotfix zip is NOT enough this time --
extract the full src zip over your install folder WITH REPLACEMENT:

  1. extract HydrusExtended-{version}-src.zip
  2. copy the contained hx/ AND hydrus/ folders over
     <your install>/ WITH REPLACEMENT

     Windows (the install from the original README):

         cp -r hx hydrus /c/unirepo/portable/hydrusextended-0.1.0/

The venv, the dependencies, the main database and your
*.ext-service.db files are not touched (no schema change; the
KVMeta service stays 0.1.0, TagWiki stays 0.3.0).

You can check that the update applied by the window title:
"Hydrus Extended {version}".
