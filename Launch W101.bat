@echo off
cd /d "%~dp0"
for %%D in (venv .venv) do (
    if exist "%%D\Scripts\pythonw.exe" (
        "%%D\Scripts\python.exe" -c "import PySide6.QtWidgets" >nul 2>&1
        if errorlevel 1 (
            echo Install the launcher dependency with:
            echo %%D\Scripts\python.exe -m pip install -r requirements-launcher.txt
            pause
            exit /b 1
        )
        start "" "%%D\Scripts\pythonw.exe" "launcher.py"
        exit /b
    )
)
echo Could not find a Python environment. See README.md for setup.
pause
exit /b 1
