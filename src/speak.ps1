param(
    [string]$OutputFile,
    [switch]$ReadStdin,
    [switch]$WaveStdout,
    [switch]$Worker
)

$ErrorActionPreference = 'Stop'
$errorFile = Join-Path $PSScriptRoot 'sound_error.txt'

function Invoke-NaberiusSpeech([string]$Text) {
    $voice.Rate = 1
    if ($Text -cmatch '^(Bravo!|Careful\.)\s+([\s\S]+)$') {
        $voice.Rate = if ($Matches[1] -eq 'Bravo!') { 3 } else { -2 }
        $voice.Speak($Matches[1])
        $voice.Rate = 1
        $Text = $Matches[2]
    }
    $voice.Speak($Text)
}

function Write-NaberiusWave([string]$Text) {
    $audio = [IO.MemoryStream]::new()
    try {
        $voice.SetOutputToWaveStream($audio)
        Invoke-NaberiusSpeech $Text
        # Detach the stream to finalize its WAV header without disposing the voice.
        $voice.SetOutputToNull()
        if ($Worker) {
            $size = [BitConverter]::GetBytes([int]$audio.Length)
            $output.Write($size, 0, $size.Length)
        }
        $audio.WriteTo($output)
        $output.Flush()
    }
    finally {
        $audio.Dispose()
    }
}

try {
    $spokenText = 'Master. I am Naberius. Your computer lists me as an audio device.'
    if ($ReadStdin) {
        [Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
        $spokenText = [Console]::In.ReadToEnd()
        if ([string]::IsNullOrWhiteSpace($spokenText)) {
            throw 'No writing tip was provided to the voice player.'
        }
    }
    Add-Type -AssemblyName System.Speech
    $voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
    try {
        $voice.Volume = 100
        if ($Worker) {
            # One base64-encoded UTF-8 string per line, including multiline tips.
            # Closing the viewer's stdin pipe ends the loop.
            $output = [Console]::OpenStandardOutput()
            while ($null -ne ($line = [Console]::ReadLine())) {
                Write-NaberiusWave ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($line)))
            }
        }
        elseif ($WaveStdout) {
            $output = [Console]::OpenStandardOutput()
            Write-NaberiusWave $spokenText
        }
        else {
            if ($OutputFile) {
                $voice.SetOutputToWaveFile($OutputFile)
            }
            Invoke-NaberiusSpeech $spokenText
        }
    }
    finally {
        $voice.Dispose()
    }
    if (-not $Worker) { Remove-Item -LiteralPath $errorFile -ErrorAction SilentlyContinue }
}
catch {
    if (-not $Worker) { [IO.File]::WriteAllText($errorFile, $_.Exception.Message) }
    exit 1
}
