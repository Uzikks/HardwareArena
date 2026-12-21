param([switch]$SkipInstaller)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
function Run-Native($program, [string[]]$arguments) {
    & $program @arguments
    if ($LASTEXITCODE -ne 0) { throw "Falha $program (exit $LASTEXITCODE)" }
}
Run-Native 'py' @('-3.12',(Join-Path $PSScriptRoot 'CHECK_BUILD_PYTHON.py'))
# Build separately from the environment used by the running app.
if (!(Test-Path '.venv-build/Scripts/python.exe')) { Run-Native 'py' @('-3.12','-m','venv','.venv-build') }
$python=(Resolve-Path '.venv-build/Scripts/python.exe').Path
for ($attempt=1; $attempt -le 3; $attempt++) {
  & $python -m pip install -r requirements.txt 'pyinstaller==6.12.0'
  if ($LASTEXITCODE -eq 0) { break }
  if ($attempt -eq 3) { throw 'Falha na instalacao das dependencias. Feche outros builds e confira o arquivo bloqueado.' }
  Start-Sleep -Seconds 3
}
Run-Native 'powershell.exe' @('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',(Join-Path $PSScriptRoot 'PREPARAR_CAPTURA.ps1'))
Run-Native $python @('-m','unittest','discover','-s','tests','-v')
$base=@('-m','PyInstaller','--noconfirm','--clean','--console','--collect-all','moderngl','--collect-all','glcontext','--add-data','tools;tools')
Run-Native $python ($base+@('--onedir','--name','HardwareArena','arena.py'))
Run-Native $python ($base+@('--onefile','--name','HardwareArena_Portable','arena.py'))
Run-Native (Resolve-Path 'dist/HardwareArena/HardwareArena.exe').Path @('--self-test')
Run-Native (Resolve-Path 'dist/HardwareArena_Portable.exe').Path @('--self-test')
New-Item -ItemType Directory -Force releases | Out-Null
Copy-Item 'dist/HardwareArena_Portable.exe' 'releases/HardwareArena_Portable.exe' -Force
if (!$SkipInstaller) {
  $candidates=@("${env:ProgramFiles(x86)}/Inno Setup 6/ISCC.exe","$env:ProgramFiles/Inno Setup 6/ISCC.exe","$env:LOCALAPPDATA/Programs/Inno Setup 6/ISCC.exe")
  $onPath=Get-Command ISCC.exe -ErrorAction SilentlyContinue
  if ($onPath) { $candidates+= $onPath.Source }
  $iscc=$candidates | Where-Object {Test-Path $_} | Select-Object -First 1
  if (!$iscc) {throw 'Inno Setup 6 não encontrado. O portátil foi gerado; instale Inno Setup e repita.'}
  Run-Native $iscc @('installer/HardwareArena.iss')
  if (!(Test-Path 'releases/HardwareArena_Setup.exe')) { throw 'Instalador nao encontrado apos compilacao.' }
}
Get-ChildItem releases/*.exe | Get-FileHash -Algorithm SHA256 | ForEach-Object { $_.Hash + '  ' + [IO.Path]::GetFileName($_.Path) } | Set-Content releases/SHA256SUMS.txt -Encoding ascii
Write-Host 'Build concluído. Teste captura ETW e instalação em Windows limpo antes de distribuir.'
