$ErrorActionPreference = 'Stop'
$folder = Join-Path $env:USERPROFILE '.codex\naberius'
$file = Join-Path $folder 'api_key.dpapi'

New-Item -ItemType Directory -Path $folder -Force | Out-Null
$key = Read-Host 'Paste a new OpenAI API key' -AsSecureString
if ($key.Length -eq 0) { throw 'No key was entered.' }

$encrypted = ConvertFrom-SecureString $key
[IO.File]::WriteAllText($file, $encrypted, [Text.UTF8Encoding]::new($false))
Write-Host 'Naberius API key saved for this Windows user.'
