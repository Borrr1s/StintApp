$ErrorActionPreference = 'Stop'
$workspace = Split-Path -Parent $MyInvocation.MyCommand.Path
$temp = Join-Path $env:TEMP 'StintAPPv3-build'
$runtimeZip = Join-Path $temp 'python-3.12.10-embed-amd64.zip'
$stage = Join-Path $temp 'portable'
$dist = Join-Path $workspace 'dist'
New-Item -ItemType Directory -Path $dist -Force | Out-Null
$out = Join-Path $dist 'StintAPPv3-Portable.zip'

if (-not (Test-Path -LiteralPath $runtimeZip)) {
    New-Item -ItemType Directory -Path $temp -Force | Out-Null
    curl.exe -fL --retry 2 --max-time 180 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip' -o $runtimeZip
    if ($LASTEXITCODE -ne 0) { throw 'Could not download Python runtime' }
}
if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force }
$root = Join-Path $stage 'StintAPP'
New-Item -ItemType Directory -Path $root -Force | Out-Null
Expand-Archive -LiteralPath $runtimeZip -DestinationPath (Join-Path $root 'python')
$pth = Get-ChildItem (Join-Path $root 'python') -Filter 'python*._pth' | Select-Object -First 1
Add-Content -LiteralPath $pth.FullName -Value '..' -Encoding ASCII
Copy-Item (Join-Path $workspace 'ac_bridge.py'), (Join-Path $workspace 'ac_shared_memory.py'), (Join-Path $workspace 'START.bat') $root
Copy-Item (Join-Path $workspace 'StintHUD') (Join-Path $root 'StintHUD') -Recurse
Copy-Item (Join-Path $workspace 'pitwallv3.html') (Join-Path $root 'pitwall.html')
if (Test-Path -LiteralPath $out) { Remove-Item -LiteralPath $out -Force }
Compress-Archive -Path $root -DestinationPath $out
"Built: $out ({0:N1} MB)" -f ((Get-Item -LiteralPath $out).Length / 1MB)
