@ECHO off

REM Hydrus Extended portable launcher (Windows)
REM
REM Creates a local venv on first run (needs internet once), then starts
REM the client with its database inside this folder.
REM
REM Needs a native Windows Python 3.10 - 3.13 from python.org. MSYS2 / MinGW
REM / Cygwin Pythons are detected and skipped: they cannot run hydrus.

pushd "%~dp0"

IF EXIST "venv\Scripts\python.exe" GOTO run

echo Setting up the Hydrus Extended portable environment.
echo This downloads Python dependencies and needs internet. It only happens once.
echo.

set "PYEXE="

call :try_py 3.13
IF NOT DEFINED PYEXE call :try_py 3.12
IF NOT DEFINED PYEXE call :try_py 3.11
IF NOT DEFINED PYEXE call :try_py 3.10
IF NOT DEFINED PYEXE call :try_path_python
IF NOT DEFINED PYEXE call :try_dir "%LOCALAPPDATA%\Programs\Python"
IF NOT DEFINED PYEXE call :try_dir "C:\Program Files"
IF NOT DEFINED PYEXE call :try_dir "C:\Program Files (x86)"

IF NOT DEFINED PYEXE GOTO nopython

echo Using Python: %PYEXE%
echo.

"%PYEXE%" setup_venv.py -i s -v venv

IF ERRORLEVEL 1 GOTO setupfailed

IF NOT EXIST "venv\Scripts\python.exe" GOTO brokenvenv

GOTO run

:nopython
echo ERROR: no usable native Windows Python 3.10 - 3.13 was found.
echo.
echo If your 'python' is the one that ships with MSYS2 / Git Bash, note that it
echo cannot run hydrus: MSYS2 Pythons create venvs with a different layout and
echo use incompatible binary wheels.
echo.
echo Fix: install Python 3.10 - 3.13 from https://www.python.org/downloads/
echo and run this file again. The 'py' launcher it installs is found automatically.
set /P gumpf="Press Enter to close... "
popd
exit /b 1

:setupfailed
set /P gumpf="Setup failed. See the messages above. Press Enter to close... "
popd
exit /b 1

:brokenvenv
echo ERROR: setup finished, but venv\Scripts\python.exe is still missing.
echo This happens when the venv was created by an MSYS2/MinGW python, which uses
echo a bin/ layout. Delete the 'venv' folder and run this again with a python.org
echo Python.
set /P gumpf="Press Enter to close... "
popd
exit /b 1

:run
IF NOT EXIST "db\" MKDIR db

IF NOT EXIST "venv\Scripts\pythonw.exe" GOTO run_console

start "" "venv\Scripts\pythonw.exe" "hydrus_client.pyw" -d="%~dp0db"

GOTO done

:run_console
"venv\Scripts\python.exe" "hydrus_client.pyw" -d="%~dp0db"

GOTO done

:done
popd
exit /b 0

REM --- subroutines ---------------------------------------------------------

:try_py
REM %1 = python version for the py launcher, e.g. 3.13
set "PROBED="
for /f "delims=" %%P in ('py -%1 -c "import sys; print(sys.executable)" 2^>nul') do set "PROBED=%%P"
IF DEFINED PROBED call :check_probed
goto :eof

:try_path_python
for /f "delims=" %%P in ('where python 2^>nul') do (
    set "PROBED=%%P"
    call :check_probed
)
goto :eof

:try_dir
REM %1 = folder that contains Python3xx subfolders
for /d %%D in ("%~1\Python3*") do (
    if exist "%%D\python.exe" (
        set "PROBED=%%D\python.exe"
        call :check_probed
    )
)
goto :eof

:check_probed
REM checks PROBED: a native Windows Python, not MSYS2/MinGW/Cygwin, 3.10 - 3.13
"%PROBED%" -c "import sys; v=sys.version.lower(); e=sys.executable.lower(); bad=('gcc' in v) or ('msys' in e) or ('cygwin' in e) or (sys.platform in ('msys','cygwin')); ok=(not bad) and (sys.version_info >= (3,10)) and (sys.version_info < (3,14)); sys.exit(0 if ok else 1)" >nul 2>&1
IF NOT ERRORLEVEL 1 set "PYEXE=%PROBED%"
goto :eof
