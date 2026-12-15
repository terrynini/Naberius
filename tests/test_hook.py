"""Exercise both hook routes against local responses and a private temporary database."""

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / "src"

# Dot-sourcing loads the functions without reading a prompt, opening the viewer or fetching a key.
CHECK_HOOK = r"""
. .\naberius.ps1
$folder = (Get-Location).Path
$schemaFile = Join-Path $folder 'feedback.schema.json'
$script:apiCalls = 0
$script:cliCalls = 0
$script:valid = '{"category":"grammar","tip":"Use goes with he, Master.","edits":[{"original":"go","replacement":"goes"}]}'
$script:invalid = '{"tip":"","category":null,"edits":[]}'

function Invoke-WebRequest([byte[]] $Body) {
    $script:apiCalls++
    $request = [Text.Encoding]::UTF8.GetString($Body) | ConvertFrom-Json
    if ($request.instructions -cnotmatch '"Master"' -or $request.instructions -match 'Summoner') {
        throw 'Wrong form of address in API instructions'
    }
    $script:writing = ($request.input | ConvertFrom-Json).writing
    $format = $request.text.format
    $edits = $format.schema.properties.edits
    if ($format.type -ne 'json_schema' -or -not $format.strict -or
        $format.schema.additionalProperties -or $format.schema.required.Count -ne 3 -or
        $format.schema.properties.category.enum.Count -ne 5 -or
        $format.schema.properties.category.enum -cnotcontains 'punctuation' -or
        $format.schema.properties.tip.type -ne 'string' -or $request.store -or
        $edits.type -ne 'array' -or $edits.items.additionalProperties -or
        $edits.items.required.Count -ne 2 -or $edits.items.properties.original.type -ne 'string' -or
        $edits.items.properties.replacement.type -ne 'string') {
        throw 'Invalid request schema'
    }
    $script:budget = $request.max_output_tokens
    $message = @{type='message'; content=@(@{type='output_text'; text=$script:reply})}
    $response = @{status=$script:status; output=@($message)} | ConvertTo-Json -Depth 8
    return [pscustomobject]@{RawContentStream=[IO.MemoryStream]::new([Text.Encoding]::UTF8.GetBytes($response))}
}

function Invoke-NaberiusCli([string] $message, [int] $timeoutMs, [bool] $retry) {
    $script:cliCalls++
    if ($timeoutMs -gt 90000 -or $timeoutMs -le 0) { throw 'Invalid timeout' }
    if (-not $retry -or $script:alwaysBad) { return $script:invalid }
    return $script:valid
}

$record = @{original_text='He go.'; result_file='sample.md'}
$script:status = 'completed'
$script:reply = $script:valid
$null = Invoke-NaberiusApi ('Long line. ' * 250) 'sample'
if ($script:budget -lt 2500) { throw 'Insufficient reply budget' }
if ($script:writing -cne ('Long line. ' * 250)) { throw 'Input framing changed the writing' }
$null = Save-NaberiusReview $record 'sample'
if ($script:cliCalls -ne 0) { throw 'Redundant CLI request' }

# Even valid-looking JSON must be rejected if the response was cut short.
$script:status = 'incomplete'
$null = Save-NaberiusReview $record 'sample'
$script:status = 'completed'
$script:reply = $script:invalid
$null = Save-NaberiusReview $record 'sample'
$null = Save-NaberiusReview $record ''
$script:alwaysBad = $true
try {
    $null = Save-NaberiusReview $record ''
    throw 'Accepted an invalid review'
} catch {
    if ($_.Exception.Message -notlike '*No partial review*') { throw }
}
if ($script:apiCalls -ne 4 -or $script:cliCalls -ne 6) { throw 'Unexpected retry count' }
if ($record.review_failure -notmatch 'CLI - Missing, invalid or contradictory spoken tip') {
    throw 'Validation failure not recorded'
}
Write-NaberiusFailure 'Review or storage' $record.review_failure

$script:alwaysBad = $false
$script:reply = '{"category":"grammar","edits":[{"original":"check \"The light are on\" again because it sounds odd.","replacement":"The light is on."}],"tip":"Use is, Master."}'
$script:valid = '{"category":"punctuation","edits":[{"original":"check","replacement":"Check"}],"tip":"A capital letter starts the request, Master."}'
$quoted = @{original_text='check "The light are on" again because it sounds odd.'; result_file='example.md'}
if (Test-Path -LiteralPath 'diagnostics.json') { throw 'Unexpected diagnostic report' }
$quoted.diagnostics = (Get-NaberiusPreferences).diagnostics
$null = Save-NaberiusReview $quoted 'sample'
if ($script:writing -cne $quoted.original_text) { throw 'The request or quote was lost' }
if ($script:apiCalls -ne 5 -or $script:cliCalls -ne 7) { throw 'Quote-only review was not retried once' }

$script:reply = $script:valid
function Save-NaberiusRecord { throw 'Storage failed' }
try {
    $null = Save-NaberiusReview $record 'sample'
    throw 'Ignored storage error'
} catch {
    if ($_.Exception.Message -ne 'Storage failed') { throw }
}
if ($script:apiCalls -ne 6 -or $script:cliCalls -ne 7) { throw 'Retried a storage failure' }
function Invoke-NaberiusApi { throw 'private response details' }
function Invoke-NaberiusCli { throw 'private command details' }
try { $null = Save-NaberiusReview $record 'sample' } catch {
    if ($record.review_failure -ne 'API - Request failed. CLI - Request failed.') { throw 'Unsafe log' }
}
exit 0
"""


@unittest.skipUnless(shutil.which("powershell.exe"), "Windows hook requires PowerShell")
class HookTests(unittest.TestCase):
    def test_same_turn_distinct_messages_are_reviewed_and_exact_retries_are_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / ".codex" / "naberius"
            app.mkdir(parents=True)
            shutil.copyfile(SOURCE / "naberius_store.py", app / "naberius_store.py")
            script = (SOURCE / "naberius.ps1").read_text(encoding="utf-8-sig")
            marker = "if ($MyInvocation.InvocationName -eq '.')"
            self.assertIn(marker, script)
            fakes = r"""
function Get-NaberiusKey { return '' }
function Invoke-NaberiusCli {
    [IO.File]::AppendAllText((Join-Path $folder 'calls.txt'), 'C')
    return '{"edits":[{"original":"fly","replacement":"flies"}],"category":"grammar","tip":"One crane flies, Master."}'
}
function Start-Process {
    [IO.File]::AppendAllText((Join-Path $folder 'calls.txt'), 'V')
}
"""
            (app / "test.ps1").write_text(script.replace(marker, fakes + marker), encoding="utf-8-sig")
            event = dict(session_id="not-live", turn_id="test", prompt="It fly. <tag>\nCaf\u00e9")
            followup = {**event, "prompt": "It fly. Then it rests. <tag>"}
            for submission in (event, followup, event):
                result = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                     "-File", str(app / "test.ps1")],
                    input=json.dumps(submission, ensure_ascii=False).encode("utf-8"),
                    env={**os.environ, "USERPROFILE": directory}, capture_output=True, timeout=25, cwd=app,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(result.stdout)
            self.assertFalse((app / "error.txt").exists())
            self.assertEqual((app / "calls.txt").read_text(), "CVCV")
            self.assertEqual(len(list((app / "results").glob("*.md"))), 2)
            self.assertIn("&lt;tag&gt;", (app / "latest.md").read_text(encoding="utf-8"))
            self.assertIn("Then it rests.", (app / "latest.md").read_text(encoding="utf-8"))
            with closing(sqlite3.connect(app / "history.sqlite3")) as db:
                self.assertEqual(db.execute("SELECT original_text FROM feedback ORDER BY id").fetchall(),
                                 [(event["prompt"],), (followup["prompt"],)])
                self.assertEqual(db.execute("SELECT state FROM review_jobs").fetchall(), [("pending",)] * 2)

    def test_cli_receives_the_original_on_both_attempts_and_one_schema(self):
        # Running "python exec ..." exercises the actual child process and UTF-8 pipes.
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory)
            for name in ("naberius.ps1", "naberius_store.py", "feedback.schema.json"):
                shutil.copyfile(SOURCE / name, app / name)
            source = '  The crane fly. The crane rests.\r\n“Read "this" again.”\n{"writing":"Café"}\n'
            (app / "sample.txt").write_bytes(source.encode("utf-8"))
            (app / "exec").write_text(r'''
import json, sys
from pathlib import Path
schema = json.loads(Path(sys.argv[sys.argv.index("--output-schema") + 1]).read_text())
assert schema["required"] == ["edits", "category", "tip"]
assert schema["properties"]["category"]["enum"] == ["grammar","spelling","punctuation","word_choice",None]
assert sys.argv[sys.argv.index("--disable") + 1] == "hooks"
prompt = sys.stdin.buffer.read().decode("utf-8")
instructions, writing = prompt.rsplit("\n\n", 1)
assert '"Master"' in instructions and "Summoner" not in instructions
log = Path("requests.jsonl")
retry = log.exists()
assert ("Ambiguous match." in instructions) == retry
with log.open("a", encoding="utf-8") as out:
    print(json.dumps([json.loads(writing), "Try again from the original" in instructions]), file=out)
edit = {"original":"crane fly" if retry else "crane","replacement":"crane flies"}
print(json.dumps({"edits":[edit],"category":"grammar","tip":"One crane flies, Master. Two cranes fly."}))
''', encoding="utf-8")
            script = r"""
. .\naberius.ps1
$codex = (Get-Command python).Source
$folder = (Get-Location).Path
$schemaFile = Join-Path $folder 'feedback.schema.json'
$original = [IO.File]::ReadAllText((Join-Path $folder 'sample.txt'))
$record = @{original_text=$original; result_file='sample.md'}
$null = Save-NaberiusReview $record ''
"""
            process = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                cwd=app, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            requests = (app / "requests.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual([json.loads(item) for item in requests],
                             [[{"writing": source}, False], [{"writing": source}, True]])
            with closing(sqlite3.connect(app / "history.sqlite3")) as db:
                rows = db.execute("SELECT original_text, suggestion, tip, category FROM feedback").fetchall()
            self.assertEqual(rows, [(source, source.replace("fly.", "flies."),
                                     "Careful. One crane flies, Master. Two cranes fly.", "grammar")])

    def test_only_complete_reviews_reach_sqlite_once(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / ".codex" / "naberius"
            app.mkdir(parents=True)
            for filename in ("naberius.ps1", "naberius_store.py", "naberius_settings.py", "feedback.schema.json"):
                shutil.copyfile(SOURCE / filename, app / filename)
            (app / "settings.json").write_text('{"mode":"auto","api_model":"sample","diagnostics":true}')
            process = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", CHECK_HOOK],
                cwd=app, env={**os.environ, "USERPROFILE": directory}, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            error = (app / "error.txt").read_text(encoding="utf-8")
            self.assertIn("UTC - Review or storage failed.", error)
            self.assertNotIn("He go.", error)
            self.assertNotIn("private", error)
            report = json.loads((app / "diagnostics.json").read_text(encoding="utf-8"))
            self.assertEqual(report["review_id"], 5)
            self.assertEqual([event["decision"] for event in report["attempts"]],
                             ["Missing text around a quotation.", "Accepted"])
            with closing(sqlite3.connect(app / "history.sqlite3")) as db:
                rows = db.execute("SELECT mode, suggestion, tip FROM feedback ORDER BY id").fetchall()
                self.assertEqual([r[0] for r in db.execute("SELECT category FROM feedback ORDER BY id")],
                                 ["grammar"] * 4 + ["punctuation"])
            self.assertEqual([row[0].split()[0] for row in rows], ["API", "CLI", "CLI", "CLI", "CLI"])
            self.assertEqual(rows[-1][1], 'Check "The light are on" again because it sounds odd.')
            self.assertEqual(rows[-1][2], "Careful. A capital letter starts the request, Master.")
            for _, suggestion, tip in rows[:-1]:
                self.assertEqual(suggestion, "He goes.")
                self.assertEqual(tip, "Careful. Use goes with he, Master.")
