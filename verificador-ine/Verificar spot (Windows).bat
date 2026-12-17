@echo off
rem Arrastra uno o varios videos sobre este archivo.
chcp 65001 >nul
cd /d "%~dp0"
if "%~1"=="" (
  echo Arrastra tu video sobre este archivo para revisarlo.
  pause
  exit /b 1
)
where py >nul 2>nul && (py -3 verificador_ine.py --abrir %*) || (python verificador_ine.py --abrir %*)
echo.
pause
