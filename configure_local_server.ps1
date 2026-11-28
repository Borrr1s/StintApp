param(
    [string]$AssettoCorsaRoot = 'C:\Program Files (x86)\Steam\steamapps\common\assettocorsa'
)

$ErrorActionPreference = 'Stop'
$files = @((Join-Path $AssettoCorsaRoot 'server\cfg\server_cfg.ini'))
$presetRoot = Join-Path $AssettoCorsaRoot 'server\presets'
if (Test-Path -LiteralPath $presetRoot) {
    $files += @(Get-ChildItem -LiteralPath $presetRoot -Recurse -File -Filter 'server_cfg.ini' |
        Select-Object -ExpandProperty FullName)
}
$settings = [ordered]@{
    REGISTER_TO_LOBBY = '0'
    UDP_PLUGIN_LOCAL_PORT = '11000'
    UDP_PLUGIN_ADDRESS = '127.0.0.1:12000'
    WAIT_TIME = '600'
}

foreach ($path in $files) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Required server configuration not found: $path"
    }
    $backup = "$path.stintapp.bak"
    if (-not (Test-Path -LiteralPath $backup)) {
        Copy-Item -LiteralPath $path -Destination $backup
    }

    $encoding = [System.Text.Encoding]::GetEncoding(28591)
    $text = $encoding.GetString([System.IO.File]::ReadAllBytes($path))
    foreach ($key in $settings.Keys) {
        $pattern = '(?m)^\s*' + [regex]::Escape($key) + '\s*=.*$'
        $matches = [regex]::Matches($text, $pattern)
        if ($matches.Count -eq 0) {
            throw "Setting $key not found in $path; left this file unchanged."
        }
        $text = [regex]::Replace($text, $pattern, "$key=$($settings[$key])")
    }
    [System.IO.File]::WriteAllBytes($path, $encoding.GetBytes($text))
    Write-Output "Configured local UDP and disabled public lobby registration: $path"
}

Write-Output 'Restart the dedicated server. Connect the AC client to 127.0.0.1:9600 within the 10-minute wait window.'

