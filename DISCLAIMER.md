# Disclaimer

**Hydrus Extended** (this repository and its builds) is an unofficial,
third-party extension layer ("thin fork") built on top of the
[hydrus network](https://github.com/hydrusnetwork/hydrus) client.

- The software is provided **"as is"**, without warranty of any kind,
  express or implied. The entire risk as to the quality and performance
  of the program is with you.
- The author of this repository is **not responsible for any loss,
  corruption or damage** to your data, databases, files or hardware that
  may result from using, updating or misusing this software.
  **Always keep backups** of your whole hydrus database directory —
  including the `*.ext-service.db` files this fork adds — before
  updating, running maintenance or importing data.
- This project is **not affiliated with, endorsed by, or supported by**
  the author of the original hydrus software (hydrus network / "hydev").
  All credit for the original client belongs to them. Any bugs
  introduced by the extension layer are not their problem.
- The vanilla hydrus client ignores `*.ext-service.db` files, so you can
  return to the original client at any time; data added by Hydrus
  Extended will simply not be visible there.
- Note that hydrus' own database backup routine does **not** include
  `*.ext-service.db` files. Back them up (or use
  `extended -> kvmeta browser -> export json`) yourself.

---

Hydrus Extended is released under the **WTFPL** — you just DO WHAT THE
FUCK YOU WANT TO: https://github.com/sirkris/WTFPL/blob/master/WTFPL.md
(The upstream hydrus project is WTFPL as well.)
