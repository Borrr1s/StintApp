param(
    [string]$Message = 'Update',
    [string]$Tag
)
# Публикация из папки на Google Диске в GitHub.
# Файлы живут на Диске; служебная папка Git лежит локально (не синхронизируется).
$ErrorActionPreference = 'Stop'
$env:PYTHONDONTWRITEBYTECODE = '1'
$root = $PSScriptRoot
$gd = Join-Path $env:LOCALAPPDATA 'StintApp.git'
$remote = 'https://github.com/Borrr1s/StintApp.git'

function G { & git "--git-dir=$gd" "--work-tree=$root" -c "safe.directory=*" @args; if ($LASTEXITCODE) { throw "git $args failed" } }

if (-not (Test-Path -LiteralPath $gd)) {
    & git init -q -b main $gd --bare
    G config core.bare false
    G remote add origin $remote
}
G fetch -q origin
G reset -q --soft origin/main

Push-Location $root
try { cmd /c "python -m unittest 2>&1" | Select-Object -Last 3; if ($LASTEXITCODE) { throw 'Tests failed, publish stopped' } } finally { Pop-Location }

G add -A
$changes = (& git "--git-dir=$gd" "--work-tree=$root" status --porcelain)
if ($changes) {
    G commit -q -m $Message -m 'Co-authored-by: Copilot App <223556219+Copilot@users.noreply.github.com>'
    G push -q origin main
    Write-Output 'Pushed to GitHub.'
} else {
    Write-Output 'No changes to publish.'
}
if ($Tag) {
    G tag $Tag
    G push -q origin $Tag
    Write-Output "Tag $Tag pushed: GitHub builds the release in ~3 minutes."
}


