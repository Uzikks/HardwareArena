$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force tools | Out-Null
$release=Invoke-RestMethod 'https://api.github.com/repos/GameTechDev/PresentMon/releases/tags/v2.3.1'
$asset=@($release.assets | Where-Object {$_.name -eq 'PresentMon-2.3.1-x64.exe'})
if ($asset.Count -ne 1) {throw 'Asset oficial não encontrado. Consulte a release v2.3.1.'}
Invoke-WebRequest -Uri $asset[0].browser_download_url -OutFile 'tools/PresentMon.exe' -UseBasicParsing
if ($asset[0].digest -like 'sha256:*') {if ((Get-FileHash tools/PresentMon.exe).Hash -ne $asset[0].digest.Substring(7)) {Remove-Item tools/PresentMon.exe; throw 'Hash inválido'}}

try { Invoke-WebRequest 'https://raw.githubusercontent.com/GameTechDev/PresentMon/v2.3.1/LICENSE.txt' -OutFile 'tools/PresentMon-LICENSE.txt' -UseBasicParsing } catch { Invoke-WebRequest 'https://raw.githubusercontent.com/GameTechDev/PresentMon/v2.3.1/LICENSE' -OutFile 'tools/PresentMon-LICENSE.txt' -UseBasicParsing }
