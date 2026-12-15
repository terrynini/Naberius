param(
    [switch]$NoDesktopShortcut,
    [switch]$RemoveHook
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $MyInvocation.MyCommand.Path
$source = Join-Path $repo 'src'
$codexHome = Join-Path $env:USERPROFILE '.codex'
$hookDir = Join-Path $codexHome 'hooks'
$appDir = Join-Path $codexHome 'naberius'
$hooksFile = Join-Path $codexHome 'hooks.json'
$hookScript = Join-Path $hookDir 'naberius.ps1'
$command = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "' + $hookScript + '"'

function Test-NaberiusHandler($Handler) {
    # Match the installed script, never a filename embedded in another command.
    if ($Handler.type -ne 'command' -or $Handler.command -isnot [string]) { return $false }
    if ($Handler.command -notmatch '^\s*(?:powershell|pwsh)(?:\.exe)?(?:\s+-(?:NoProfile|NonInteractive|ExecutionPolicy\s+Bypass|WindowStyle\s+Hidden))*\s+-File\s+(?:"([^"]+)"|''([^'']+)''|(\S+))\s*$') {
        return $false
    }
    $target = ($Matches[1] + $Matches[2] + $Matches[3]).Replace('/', '\')
    return $target -in @($hookScript, (Join-Path $hookDir 'writing_tutor.ps1'))
}

function Update-NaberiusHooks([switch]$ValidateOnly) {
    $utf8 = [Text.UTF8Encoding]::new($false)
    $previous = $null
    if (Test-Path -LiteralPath $hooksFile) {
        $previous = [IO.File]::ReadAllText($hooksFile, $utf8)
        $config = $previous | ConvertFrom-Json
        if ($null -eq $config -or $previous -notmatch '^\s*\{') {
            throw 'Expected a JSON object in hooks.json. No changes made.'
        }
    } elseif ($RemoveHook) {
        return
    } else {
        $config = [pscustomobject]@{}
    }
    if (-not $config.PSObject.Properties['hooks']) {
        $config | Add-Member -NotePropertyName hooks -NotePropertyValue ([pscustomobject]@{})
    } elseif ($config.hooks -isnot [System.Management.Automation.PSCustomObject]) {
        throw 'Expected a hooks object in hooks.json. No changes made.'
    }
    $groups = @()
    if ($config.hooks.PSObject.Properties['UserPromptSubmit']) {
        if ($config.hooks.UserPromptSubmit -isnot [array]) {
            throw 'Expected UserPromptSubmit to be an array. No changes made.'
        }
        $groups = @($config.hooks.UserPromptSubmit)
    }

    $kept = @()
    $removed = 0
    foreach ($group in $groups) {
        if ($group.hooks -isnot [array]) {
            throw 'Expected a hooks array in each UserPromptSubmit group. No changes made.'
        }
        $handlers = @($group.hooks | Where-Object { -not (Test-NaberiusHandler $_) })
        if ($handlers.Count -eq @($group.hooks).Count) {
            $kept += $group
        } else {
            $removed += @($group.hooks).Count - $handlers.Count
            if ($handlers.Count -gt 0) {
                $group.hooks = $handlers
                $kept += $group
            }
        }
    }
    if ($RemoveHook) {
        if ($removed -eq 0) { return }
    } else {
        $kept += [pscustomobject]@{
            hooks = @([pscustomobject]@{
                type = 'command'
                command = $command
                async = $true
                timeout = 120
            })
        }
    }
    if ($config.hooks.PSObject.Properties['UserPromptSubmit']) {
        $config.hooks.UserPromptSubmit = $kept
    } else {
        $config.hooks | Add-Member -NotePropertyName UserPromptSubmit -NotePropertyValue $kept
    }
    $json = ($config | ConvertTo-Json -Depth 100) + [Environment]::NewLine
    if ($ValidateOnly -or $previous -ceq $json) { return }
    $temp = Join-Path $codexHome ([IO.Path]::GetRandomFileName())
    try {
        [IO.File]::WriteAllText($temp, $json, $utf8)
        if ($null -ne $previous) {
            if ([IO.File]::ReadAllText($hooksFile, $utf8) -cne $previous) {
                throw 'Hook configuration changed during installation. Run the installer again.'
            }
            $backup = $hooksFile + '.bak-' + [datetime]::UtcNow.ToString('yyyyMMdd-HHmmss-fffffff')
            [IO.File]::Replace($temp, $hooksFile, $backup)
        } else {
            [IO.File]::Move($temp, $hooksFile)
        }
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force }
    }
}

if ($RemoveHook) {
    Update-NaberiusHooks
    Write-Host 'Naberius hook removed. The viewer, saved key and history are unchanged.'
    return
}

$hookFiles = @('naberius.ps1', 'set_naberius_key.ps1')
$appFiles = @('feedback.schema.json', 'naberius_store.py', 'naberius_history.py', 'naberius_alert.py',
              'naberius_settings.py', 'naberius_panels.py', 'naberius.ico', 'naberius.png',
              'speak.ps1', 'voice.py', 'viewer.pyw')
foreach ($name in ($hookFiles + $appFiles)) {
    if (-not (Test-Path -LiteralPath (Join-Path $source $name) -PathType Leaf)) {
        throw "The source file is missing: $name"
    }
}

$python = Get-Command python -ErrorAction Stop
$pythonw = Get-Command pythonw -ErrorAction Stop
& $python.Source -c 'import sys, sqlite3, tkinter; assert sys.version_info >= (3, 10)'
if ($LASTEXITCODE -ne 0) { throw 'Naberius needs Python 3.10 or later with SQLite and Tkinter.' }

Update-NaberiusHooks -ValidateOnly
New-Item -ItemType Directory -Path $hookDir -Force | Out-Null
New-Item -ItemType Directory -Path $appDir -Force | Out-Null
foreach ($name in $appFiles) {
    Copy-Item -LiteralPath (Join-Path $source $name) -Destination (Join-Path $appDir $name) -Force
}
foreach ($name in $hookFiles) {
    Copy-Item -LiteralPath (Join-Path $source $name) -Destination (Join-Path $hookDir $name) -Force
}
$cueFile = Join-Path $appDir 'cue.wav'
if (-not (Test-Path -LiteralPath $cueFile)) {
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $appDir 'speak.ps1') -OutputFile $cueFile
    if ($LASTEXITCODE -ne 0) {
        Remove-Item -LiteralPath $cueFile -ErrorAction SilentlyContinue
        Write-Warning 'Could not create the portable voice cue. Naberius will use the local Windows voice.'
    }
}

Update-NaberiusHooks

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
