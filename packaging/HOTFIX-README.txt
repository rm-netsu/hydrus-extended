Hydrus Extended {version} — hx/ package update
=======================================================================

What is new in {version} — one bug fix:

Every hx dialog that opens "by itself" (no OK/Cancel) died on open with

    NameError: name '_EnsureFrameLocationRegistered' is not defined

This hit 0.5.0 only, and it hit everything that goes through that
launcher: `extended -> extended services`, `extended -> kvmeta browser`,
`extended -> tagwiki browser`, the tag right-click `tag wiki` entry,
`manage -> key-value metadata (KVMeta)`, `extended -> about hydrus
extended` and `extended -> disclaimer`. (The `kvmeta icon rules` dialog
and the tag parents tree editor open through a different path and were
not affected.)

Cause: while moving the dialog-geometry persistence into the new
HXUISettings module in 0.5.0, the frame-location seeding call inside the
shared dialog launcher lost its `HXUISettings.` module prefix, so the
name could not resolve at runtime. In {version} the call is fixed, and a
new static build test parses every hx/ui module and fails the build on
any call to an undefined name, so a dropped prefix like this cannot ship
again.

No data, schema or search behavior changes; the KVMeta service version
(0.1.0) and the TagWiki service version (0.3.0) are unchanged.

Installing (over an existing app folder)
----------------------------------------
1. Close the hydrus client if it is running.
2. Copy the `hx` folder from this archive over the app folder WITH
   REPLACEMENT (for example, in Git Bash:

     cp -r hx /c/unirepo/portable/hydrusextended-0.1.0/

   or drag the `hx` folder from the archive window into the app folder
   and confirm the replacement).
3. Start the client as usual (run_portable.bat / run_portable.sh).

Nothing needs reinstalling: the venv, the dependencies and the database
(the db folder) are not touched. Upstream hydrus files are not part of
this hotfix, so it applies cleanly over any 0.5.0 portable/src install
(and over 0.1.0-0.4.0 too, bringing every hx-side fix along).

You can check that the update applied by the window title:
"Hydrus Extended {version}".
