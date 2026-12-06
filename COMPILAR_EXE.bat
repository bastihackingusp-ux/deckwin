@echo off
setlocal
cd /d "%~dp0"
echo ============================================
echo   DELOBO Decky Installer - Compilador
echo ============================================
echo.
where py >nul 2>nul
if errorlevel 1 (
  echo No se encontro Python. Instala Python 3.10 o superior desde python.org y vuelve a ejecutar este archivo.
  pause
  exit /b 1
)
py -m pip install --upgrade pyinstaller
if errorlevel 1 goto error
py -m PyInstaller --noconfirm --clean --onefile --windowed --name "DELOBO-Decky-Installer" DELOBO_Decky_Installer.py
if errorlevel 1 goto error
echo.
echo EXE creado en: dist\DELOBO-Decky-Installer.exe
pause
exit /b 0
:error
echo.
echo No se pudo compilar. Revisa el error anterior.
pause
exit /b 1
