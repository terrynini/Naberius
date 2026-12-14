param(
    [switch]$NoDesktopShortcut
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $MyInvocation.MyCommand.Path
$source = Join-Path $repo 'src'
$codexHome = Join-Path $env:USERPROFILE '.codex'
$hookDir = Join-Path $codexHome 'hooks'
$appDir = Join-Path $codexHome 'naberius'
$hooksFile = Join-Path $codexHome 'hooks.json'
$utf8 = [Text.UTF8Encoding]::new($false)

foreach ($name in @('naberius.ps1', 'set_naberius_key.ps1', 'naberius_store.py', 'feedback.schema.json',
                    'naberius_alert.py', 'naberius_settings.py', 'naberius.ico', 'naberius.png', 'viewer.pyw', 'speak.ps1', 'voice.py')) {
    if (-not (Test-Path -LiteralPath (Join-Path $source $name))) {
        throw "The source file is missing: $name"
    }
}

$python = Get-Command python -ErrorAction Stop
$pythonw = Get-Command pythonw -ErrorAction Stop
& $python.Source -c 'import sys, sqlite3, tkinter; assert sys.version_info >= (3, 10)'
if ($LASTEXITCODE -ne 0) { throw 'Naberius needs Python 3.10 or later with SQLite and Tkinter.' }

if (Test-Path -LiteralPath $hooksFile) {
    $config = [IO.File]::ReadAllText($hooksFile, [Text.Encoding]::UTF8) | ConvertFrom-Json
    $backup = $hooksFile + '.bak-' + [datetime]::UtcNow.ToString('yyyyMMdd-HHmmss-fffffff')
    Copy-Item -LiteralPath $hooksFile -Destination $backup
} else {
    $config = [pscustomobject]@{}
}

New-Item -ItemType Directory -Path $hookDir -Force | Out-Null
New-Item -ItemType Directory -Path $appDir -Force | Out-Null

$hookScript = Join-Path $hookDir 'naberius.ps1'
Copy-Item -LiteralPath (Join-Path $source 'feedback.schema.json') -Destination (Join-Path $appDir 'feedback.schema.json') -Force
Copy-Item -LiteralPath (Join-Path $source 'naberius_store.py') -Destination (Join-Path $appDir 'naberius_store.py') -Force
Copy-Item -LiteralPath (Join-Path $source 'naberius.ps1') -Destination $hookScript -Force
Copy-Item -LiteralPath (Join-Path $source 'set_naberius_key.ps1') -Destination (Join-Path $hookDir 'set_naberius_key.ps1') -Force
Copy-Item -LiteralPath (Join-Path $source 'naberius_alert.py') -Destination (Join-Path $appDir 'naberius_alert.py') -Force
Copy-Item -LiteralPath (Join-Path $source 'naberius_settings.py') -Destination (Join-Path $appDir 'naberius_settings.py') -Force
Copy-Item -LiteralPath (Join-Path $source 'naberius.ico') -Destination (Join-Path $appDir 'naberius.ico') -Force
Copy-Item -LiteralPath (Join-Path $source 'naberius.png') -Destination (Join-Path $appDir 'naberius.png') -Force
Copy-Item -LiteralPath (Join-Path $source 'viewer.pyw') -Destination (Join-Path $appDir 'viewer.pyw') -Force
Copy-Item -LiteralPath (Join-Path $source 'speak.ps1') -Destination (Join-Path $appDir 'speak.ps1') -Force
Copy-Item -LiteralPath (Join-Path $source 'voice.py') -Destination (Join-Path $appDir 'voice.py') -Force
$cueFile = Join-Path $appDir 'cue.wav'
if (-not (Test-Path -LiteralPath $cueFile)) {
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $appDir 'speak.ps1') -OutputFile $cueFile
    if ($LASTEXITCODE -ne 0) {
        Remove-Item -LiteralPath $cueFile -ErrorAction SilentlyContinue
        Write-Warning 'Could not create the portable voice cue. Naberius will use the local Windows voice.'
    }
}

if (-not $config.PSObject.Properties['hooks']) {
    $config | Add-Member -NotePropertyName hooks -NotePropertyValue ([pscustomobject]@{})
}

$groups = @()
if ($config.hooks.PSObject.Properties['UserPromptSubmit']) {
    $groups = @($config.hooks.UserPromptSubmit)
}

$kept = @()
foreach ($group in $groups) {
    $handlers = @($group.hooks | Where-Object {
        -not ($_.type -eq 'command' -and $_.command -match '(?i)(naberius|writing_tutor)\.ps1')
    })
    if ($handlers.Count -gt 0) {
        $group.hooks = $handlers
        $kept += $group
    }
}

$command = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "' + $hookScript + '"'
$kept += [pscustomobject]@{
    hooks = @([pscustomobject]@{
        type = 'command'
        command = $command
        async = $true
        timeout = 120
    })
}

if ($config.hooks.PSObject.Properties['UserPromptSubmit']) {
    $config.hooks.UserPromptSubmit = $kept
} else {
    $config.hooks | Add-Member -NotePropertyName UserPromptSubmit -NotePropertyValue $kept
}

$json = $config | ConvertTo-Json -Depth 50
[IO.File]::WriteAllText($hooksFile, $json + "`n", $utf8)

if (-not $NoDesktopShortcut) {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desktop 'Naberius.lnk'))
    $shortcut.TargetPath = $pythonw.Source
    $shortcut.Arguments = '"' + (Join-Path $appDir 'viewer.pyw') + '"'
    $shortcut.WorkingDirectory = $appDir
    $shortcut.IconLocation = (Join-Path $appDir 'naberius.ico') + ',0'
    $shortcut.Description = 'Open Naberius writing feedback history'
    $shortcut.Save()
}

Write-Host 'Naberius is installed.'
Write-Host 'Open Codex Settings > Hooks and trust the Naberius hook.'
Write-Host 'Open Naberius > Settings to add an API key or choose Codex CLI.'
