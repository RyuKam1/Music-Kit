@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || goto failed

set "runtime=python"
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto run
set "runtime=py -3"
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto run

echo Music Kit requires Python 3.10 or newer. Install Python and try again.
popd
goto failed

:run
%runtime% -X utf8 "python\main.py"
set "result=%errorlevel%"
popd
if "%result%"=="0" exit /b 0
echo.
echo Music Kit stopped with error code %result%.
pause
exit /b %result%

:failed
pause
exit /b 1
