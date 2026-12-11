@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 goto python
py -3 echo.py
goto done
:python
python echo.py
:done
pause
