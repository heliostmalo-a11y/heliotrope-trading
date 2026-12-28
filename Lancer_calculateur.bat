@echo off
cd /d "%~dp0"
where pythonw >nul 2>&1 && (start "" pythonw calculateur_turbos.pyw) || (start "" pyw -3 calculateur_turbos.pyw)
