$ErrorActionPreference = 'Stop'
$workspace = Split-Path -Parent $MyInvocation.MyCommand.Path
$temp = Join-Path $env:TEMP 'StintAPPv3-build'
$runtimeZip = Join-Path $temp 'python-3.12.10-embed-amd64.zip'
$dist = Join-Path $workspace 'dist'
New-Item -ItemType Directory -Path $dist -Force | Out-Null
$installer = Join-Path $dist 'StintAPPv3-Setup.exe'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$runtimeUrl = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip'
$runtimeSha256 = '4ACBED6DD1C744B0376E3B1CF57CE906F9DC9E95E68824584C8099A63025A3C3'

if (-not (Test-Path -LiteralPath $compiler)) {
    throw "Windows C# compiler not found: $compiler"
}
New-Item -ItemType Directory -Path $temp -Force | Out-Null
if (-not (Test-Path -LiteralPath $runtimeZip)) {
    curl.exe -fL --retry 2 --max-time 180 $runtimeUrl -o $runtimeZip
    if ($LASTEXITCODE -ne 0) {
        throw "Could not download the official Python runtime from $runtimeUrl"
    }
}
$actualHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $runtimeZip).Hash
if ($actualHash -ne $runtimeSha256) {
    throw "Python runtime SHA-256 mismatch. Expected $runtimeSha256, got $actualHash"
}

$resources = [ordered]@{
    'ac_bridge.py' = 'ac_bridge.py'
    'ac_shared_memory.py' = 'ac_shared_memory.py'
    'pitwall.html' = 'pitwallv3.html'
    'run_stintapp.bat' = 'run_stintapp.bat'
    'configure_local_server.ps1' = 'configure_local_server.ps1'
    'README.md' = 'README.md'
    'StartBridge.py' = 'start_bridge.py'
    'StintHUD.manifest.ini' = 'StintHUD\manifest.ini'
    'StintHUD.StintHUD.lua' = 'StintHUD\StintHUD.lua'
    'StintAppAutoStart.py' = 'StintAppAutoStart\StintAppAutoStart.py'
    'PythonRuntime.zip' = $runtimeZip
}

$arguments = @(
    '/nologo',
    '/target:winexe',
    '/platform:x64',
    '/optimize+',
    '/reference:System.dll',
    '/reference:System.Core.dll',
    '/reference:System.Drawing.dll',
    '/reference:System.Windows.Forms.dll',
    '/reference:System.IO.Compression.dll',
    "/out:$installer"
)
foreach ($resource in $resources.GetEnumerator()) {
    $file = if ([System.IO.Path]::IsPathRooted($resource.Value)) {
        $resource.Value
    } else {
        Join-Path $workspace $resource.Value
    }
    if (-not (Test-Path -LiteralPath $file)) {
        throw "Installer payload file missing: $file"
    }
    $arguments += "/resource:`"$file`",StintAPP.Payload.$($resource.Key)"
}
$arguments += (Join-Path $workspace 'StintAPPInstaller.cs')
& $compiler @arguments
if ($LASTEXITCODE -ne 0) {
    throw "C# installer compilation failed with exit code $LASTEXITCODE"
}

Write-Output "Installer built: $installer"
Write-Output ("Size: {0:N1} MB" -f ((Get-Item -LiteralPath $installer).Length / 1MB))
