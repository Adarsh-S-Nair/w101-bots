@echo off
setlocal
pushd "%~dp0" || exit /b 1
"venv\Scripts\python.exe" -m tools.garden_backpack
set "result=%errorlevel%"
popd
pause
exit /b %result%
