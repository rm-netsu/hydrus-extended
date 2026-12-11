# Hydrus Extended — WTFPL

"""Framework for Hydrus Extended ext-services.

An ext-service is a self-contained bundle of functionality that:
  * has a stable name and its own service version ('0.1.0' style),
  * stores all of its data in its own sqlite database file
    `<name>.ext-service.db` inside the hydrus db directory,
  * versions its schema and migrates forward on upgrade,
  * refuses to open (instead of mangling) a database that was written
    by a *newer* code version,
  * integrates into the GUI through `hx.ui` without extra upstream patches.
"""
