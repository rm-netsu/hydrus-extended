# Hydrus Extended build helpers (wraps build.py)

PY ?= python3

.PHONY: help fetch assemble verify test portable hotfix src-dist fork-dist dists info clean

help:
        @echo "targets: fetch assemble verify test portable hotfix src-dist fork-dist dists info clean"

info:
        $(PY) build.py info

fetch:
        $(PY) build.py fetch

assemble:
        $(PY) build.py assemble

verify:
        $(PY) build.py verify

test: verify

portable:
        $(PY) build.py portable

hotfix:
        $(PY) build.py hotfix

src-dist:
        $(PY) build.py src-dist

fork-dist:
        $(PY) build.py fork-dist

dists: fork-dist src-dist portable

clean:
        rm -rf build dist
