#!/bin/bash

# Hydrus Extended portable launcher
# (Linux / macOS, and on Windows from Git Bash / MSYS2 / Cygwin terminals)
#
# Creates a local venv on first run (needs internet once), then starts the
# client with its database inside this folder.
#
# On Windows this needs a NATIVE Windows Python 3.10 - 3.13 (python.org).
# MSYS2 / MinGW / Cygwin Pythons are detected and skipped: they create venvs
# with a different folder layout (bin/ instead of Scripts/) and their binary
# wheels are incompatible, so hydrus cannot run on them. If you only have the
# MSYS2 python, install a python.org Python and run this again.

# internal testing hook: HX_SIMULATE_UNAME=... fakes `uname -s`
UNAME_S="${HX_SIMULATE_UNAME:-$(uname -s)}"

pushd "$(dirname "$0")" >/dev/null || exit 1

# --- python probes (single-quoted: python gets them verbatim) ---

# 3.10 <= version < 3.14 -- the range upstream setup_venv.py supports for a simple install
PY_VERSION_OK='import sys; ok = (sys.version_info >= (3, 10)) and (sys.version_info < (3, 14)); sys.exit(0 if ok else 1)'

# rejects MSYS2 / MinGW / Cygwin builds (GCC in sys.version, msys/cygwin in the exe path or platform)
PY_NATIVE_WIN_OK='import sys; v = sys.version.lower(); e = sys.executable.lower(); bad = ("gcc" in v) or ("msys" in e) or ("cygwin" in e) or (sys.platform in ("msys", "cygwin")); sys.exit(1 if bad else 0)'

case "$UNAME_S" in

    MINGW*|MSYS*|CYGWIN*) ON_WINDOWS=1 ;;
    *)                    ON_WINDOWS=0 ;;

esac

if [ "$ON_WINDOWS" = "1" ]; then

    # --- Windows: find a native Windows Python ---

    PY_EXE=""
    MSYS_PYTHON_SEEN=""

    exe_ok() {
        # $1 = python exe -> return 0 ok, 1 not a native windows build, 2 bad version
        "$1" -c "$PY_NATIVE_WIN_OK" >/dev/null 2>&1 || return 1
        "$1" -c "$PY_VERSION_OK" >/dev/null 2>&1 || return 2
        return 0
    }

    probe_exe() {
        # sets PY_EXE if $1 is usable; remembers msys builds for the error message
        local status
        exe_ok "$1"
        status=$?
        if [ "$status" = "0" ]; then
            PY_EXE="$1"
        elif [ "$status" = "1" ] && [ -z "$MSYS_PYTHON_SEEN" ]; then
            MSYS_PYTHON_SEEN="$1"
        fi
    }

    to_msys_path() {
        # normalise a python-reported exe path for bash (C:\... or C:/... -> /c/...)
        cygpath -u "$1" 2>/dev/null || echo "$1"
    }

    # 1) the official 'py' launcher, newest supported version first
    if command -v py >/dev/null 2>&1; then
        for v in 3.13 3.12 3.11 3.10; do
            raw="$(py "-$v" -c 'import sys; print(sys.executable)' 2>/dev/null)" || continue
            [ -n "$raw" ] || continue
            exe="$(to_msys_path "$raw")"
            [ -f "$exe" ] && probe_exe "$exe"
            [ -n "$PY_EXE" ] && break
        done
    fi

    # 2) whatever 'python' / 'python3' currently resolves to
    if [ -z "$PY_EXE" ]; then
        for name in python python3; do
            command -v "$name" >/dev/null 2>&1 || continue
            raw="$("$name" -c 'import sys; print(sys.executable)' 2>/dev/null)" || continue
            [ -n "$raw" ] || continue
            exe="$(to_msys_path "$raw")"
            [ -f "$exe" ] && probe_exe "$exe"
            [ -n "$PY_EXE" ] && break
        done
    fi

    # 3) common python.org install locations
    if [ -z "$PY_EXE" ]; then
        globs=( "/c/Program Files/Python"*/python.exe "/c/Program Files (x86)/Python"*/python.exe )
        if [ -n "${LOCALAPPDATA:-}" ] && command -v cygpath >/dev/null 2>&1; then
            lad="$(cygpath -u "$LOCALAPPDATA")"
            globs+=( "$lad/Programs/Python/Python"*/python.exe )
        fi
        for g in "${globs[@]}"; do
            [ -f "$g" ] || continue
            probe_exe "$g"
            [ -n "$PY_EXE" ] && break
        done
    fi

    if [ -z "$PY_EXE" ]; then
        echo
        echo "ERROR: no usable native Windows Python 3.10 - 3.13 was found."
        if [ -n "$MSYS_PYTHON_SEEN" ]; then
            echo "( $MSYS_PYTHON_SEEN is an MSYS2/MinGW/Cygwin Python --"
            echo "  those builds cannot run hydrus: their venv layout and their"
            echo "  binary wheels are incompatible. )"
        fi
        echo
        echo "Fix: install Python 3.10 - 3.13 from https://www.python.org/downloads/"
        echo "(the 'py' launcher is included automatically), then run this launcher again."
        popd >/dev/null
        exit 1
    fi

    # --- first run: create the venv ---

    if [ ! -f "venv/Scripts/python.exe" ]; then

        echo "Setting up the Hydrus Extended portable environment."
        echo "This downloads Python dependencies and needs internet. It only happens once."
        echo "Using Python: $PY_EXE"
        echo

        if ! "$PY_EXE" setup_venv.py -i s -v venv; then
            echo
            echo "Setup failed. See the messages above."
            popd >/dev/null
            exit 1
        fi

        if [ ! -f "venv/Scripts/python.exe" ]; then
            echo
            echo "ERROR: setup finished, but venv/Scripts/python.exe is still missing."
            echo "This happens when the venv was created by an MSYS2/MinGW python (it uses"
            echo "a bin/ layout). Delete the 'venv' folder and run this again with a"
            echo "python.org Python."
            popd >/dev/null
            exit 1
        fi

    fi

    mkdir -p db

    # a native python.exe needs a Windows path, not the /c/... msys form
    DB_ARG="$(cygpath -m "$(pwd)/db" 2>/dev/null || echo "$(pwd)/db")"

    exec "venv/Scripts/python.exe" "hydrus_client.pyw" -d="$DB_ARG" "$@"

else

    # --- Linux / macOS ---

    if [ ! -f "venv/bin/python" ]; then

        echo "Setting up the Hydrus Extended portable environment."
        echo "This downloads Python dependencies and needs internet. It only happens once."

        PY_EXE=""

        for name in python3 python; do
            command -v "$name" >/dev/null 2>&1 || continue
            if "$name" -c "$PY_VERSION_OK" >/dev/null 2>&1; then
                PY_EXE="$name"
                break
            fi
        done

        if [ -z "$PY_EXE" ]; then
            echo "ERROR: no usable Python 3.10 - 3.13 was found. Install python3 (and python3-venv) first."
            popd >/dev/null
            exit 1
        fi

        echo "Using Python: $PY_EXE"
        echo

        if ! "$PY_EXE" setup_venv.py -i s -v venv; then
            echo
            echo "Setup failed. See the messages above."
            popd >/dev/null
            exit 1
        fi

        if [ ! -f "venv/bin/python" ]; then
            echo
            echo "ERROR: setup finished, but venv/bin/python is still missing."
            popd >/dev/null
            exit 1
        fi

    fi

    mkdir -p db

    if [ "$UNAME_S" = "Linux" ]; then

        # Qt on some Wayland sessions is unhappy; xcb is the safe default for a portable bundle

        export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-xcb}"

    fi

    exec venv/bin/python hydrus_client.py -d="$(pwd)/db" "$@"

fi
