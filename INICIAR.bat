@echo off
setlocal
cd /d "%~dp0"
py -3.12 -c "import sys; assert sys.maxsize > 2**32" >nul 2>&1
if errorlevel 1 (
 echo Instale Python 3.12 de 64 bits com o launcher py: https://www.python.org/downloads/windows/
 echo Depois execute este arquivo novamente.
 pause
 exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
 py -3.12 -m venv .venv
 if errorlevel 1 goto erro
)
".venv\Scripts\python.exe" -c "import moderngl, glcontext, psutil, importlib.metadata as m; assert m.version('moderngl')=='5.12.0' and m.version('glcontext')=='3.0.0'" >nul 2>&1
if errorlevel 1 (
 ".venv\Scripts\python.exe" -m pip install -r requirements.txt
 if errorlevel 1 goto erro
)
if not exist tools\PresentMon.exe (
 powershell -NoProfile -ExecutionPolicy Bypass -File PREPARAR_CAPTURA.ps1
 if errorlevel 1 goto erro
)
".venv\Scripts\python.exe" arena.py
if errorlevel 1 goto erro
exit /b 0
:erro
echo Falha ao iniciar. Confira as mensagens acima.
pause
exit /b 1
