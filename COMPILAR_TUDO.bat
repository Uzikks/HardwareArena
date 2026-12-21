@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0BUILD_WINDOWS.ps1" %*
if errorlevel 1 (
 echo Falha na compilacao. Confira a mensagem acima.
 echo Se houver bloqueio de politica corporativa, execute Get-ExecutionPolicy -List no PowerShell.
 pause
 exit /b 1
)
echo Arquivos em releases.
pause
