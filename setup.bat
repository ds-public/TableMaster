@echo off
setlocal
rem Use the first Python on PATH. Do not write its location here.
set "TM_FOUND="
for /f "delims=" %%P in ('%SystemRoot%\System32\where.exe $PATH:python 2^>nul') do if not defined TM_FOUND set "TM_FOUND=%%P"
if not defined TM_FOUND goto not_found
echo Python on PATH: "%TM_FOUND%"

call "%TM_FOUND%" -I -c "import sys" >nul 2>&1
if not "%ERRORLEVEL%"=="0" goto not_found
call "%TM_FOUND%" -I -c "import sys; print('Python in use:', sys.version.split()[0], sys.executable)"
call "%TM_FOUND%" -I -c "import sys; sys.exit(sys.version_info < (3, 15))"
if not "%ERRORLEVEL%"=="0" goto too_old

call "%TM_FOUND%" "%~dp0tools\setup_env.py" %*
set "TM_CODE=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %TM_CODE%

:not_found
echo WARNING: Python could not be started from PATH.
goto guide

:too_old
echo WARNING: Python on PATH is too old.

:guide
echo Python 3.15 or later is required. Install it from https://www.python.org/, add it to PATH, and run setup.bat again.
if "%~1"=="" pause
exit /b 1
