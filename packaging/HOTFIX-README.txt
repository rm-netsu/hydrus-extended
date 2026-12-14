Hydrus Extended {version} — update notes
=======================================================================

What is new in {version} — three changes:

1. TagWiki file embeds use wiki-style brackets now:

       ![[id:123]]                    thumbnail of file id 123
       ![[sha256:<64 hex chars>]]     ditto, by sha256 hash
       ![[kvmeta:art.source:xyz]]     ditto, newest file whose kvmeta
                                      'art.source' equals 'xyz'

   The value runs to the closing ']]' (spaces are fine); quote it
   ("double quotes") only if it must contain ']]' itself. The '!'
   distinguishes file embeds from tag links: [[tag]] is still a link,
   and an ![[...]] that is not an embed spec stays fully literal.

   MIGRATION: pages written against 0.3.0-0.5.1 used bare tokens
   (id:123 / sha256:... / kvmeta:k:v). Those now render as PLAIN TEXT.
   Re-wrap them: id:123 becomes ![[id:123]], and so on.

2. The 'hx.kvmeta:' search predicates are FIXED. They parsed fine and
   the database side always worked, but two gui funnels silently
   dropped every label predicate — so clicking a suggested
   'hx.kvmeta:key' row in the autocomplete dropdown, or opening one
   in a new page, did NOTHING. Now they enter the search like any
   other predicate.

3. The tag parents dialog (tags -> parents) gained a view switch: a
   radio box flips between the TREE view (the 0.4.0 editor) and the
   new TWO-PANE view — the old two-column layout with every
   (child -> parent) pair in a list and a children/parents workspace
   underneath that narrows the list to the entered tags' whole
   chains. The choice is remembered between sessions.

Installing (over an existing app folder)
----------------------------------------
IMPORTANT: change 2 lives in PATCHED UPSTREAM FILES
(ClientGUISearch.py, ClientGUIListBoxesData.py), so the hx-only
hotfix zip alone is NOT enough this time. Either

  a) extract the full source zip (HydrusExtended-{version}-src.zip)
     over your install folder WITH REPLACEMENT (replaces hydrus/ and
     hx/; keeps db/ untouched), or
  b) start from a fresh portable zip and move your db folder into it.

The venv, the dependencies and the main database are not touched.
Your *.ext-service.db files are untouched (no schema change; the
KVMeta service stays 0.1.0, TagWiki stays 0.3.0).

If you extract the hotfix zip alone you still get changes 1 and 3
(they are hx-only) but NOT the search fix.

You can check that the update applied by the window title:
"Hydrus Extended {version}".
