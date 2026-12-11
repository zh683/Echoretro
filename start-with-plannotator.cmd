@echo off
setlocal
cd /d "%~dp0"
if not defined PLANNOTATOR_DATA_DIR set "PLANNOTATOR_DATA_DIR=%USERPROFILE%\.plannotator"
if not exist "%PLANNOTATOR_DATA_DIR%\." (
  echo Plannotator data directory was not found. See GUIDE-0.4.md.
  echo %PLANNOTATOR_DATA_DIR%
  pause
  exit /b 1
)
where py >nul 2>nul
if errorlevel 1 goto fallback
py -3 echo.py --plannotator-data "%PLANNOTATOR_DATA_DIR%" %*
goto done
:fallback
python echo.py --plannotator-data "%PLANNOTATOR_DATA_DIR%" %*
:done
pause
