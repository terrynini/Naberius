"""Settings checks with temporary profiles, a synthetic key and no network."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
import naberius_settings as settings


class SettingsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        directory = patch.object(settings, "ROOT", self.root)
        directory.start()
        self.addCleanup(directory.stop)

    def test_preferences_are_separate_and_allow_only_model_ids(self):
        self.assertEqual(settings.preferences(), ("auto", settings.DEFAULT_MODEL, False))
        settings.save_preferences("saved", "example-model.1")
        path = self.root / "settings.json"
        self.assertEqual(json.loads(path.read_text()), {"mode": "saved", "api_model": "example-model.1"})
        for bad in ("", "model with spaces", "sk-sample-only", "SK-other", "hello\nworld", "a/b"):
            with self.assertRaises(ValueError):
                settings.save_preferences("saved", bad)
        self.assertEqual(settings.preferences(), ("saved", "example-model.1", False))
        self.assertFalse(settings.has_key())

    def test_failed_or_invalid_replacement_preserves_the_previous_file(self):
        file = self.root / "api_key.dpapi"
        file.write_bytes(b"previous")
        for invalid in ("", " ", "missing-prefix", "sk-first\nsk-second"):
            with self.assertRaises(ValueError):
                settings.save_key(invalid)
        with patch.object(settings, "_protect", return_value=b"new"), patch.object(
            Path, "replace", side_effect=PermissionError
        ):
            with self.assertRaises(PermissionError):
                settings.save_key("sk-sample-only")
        self.assertEqual(file.read_bytes(), b"previous")
        self.assertEqual(list(self.root.iterdir()), [file])
        settings.remove_key()
        self.assertFalse(settings.has_key())

    def test_report_is_opt_in_filtered_bounded_and_removed_when_disabled(self):
        path = self.root / "diagnostics.json"
        record = dict(mode="API", original_text="Private input", session_id="Test session",
                      response=json.dumps({"edits": [], "tip": "Nice timing, Summoner."}))
        settings.save_report(record, {"id": 3})
        self.assertFalse(path.exists())
        settings.save_preferences("cli", "example-model", True)
        self.assertTrue(settings.preferences()[2])
        settings.save_report(record, {"id": 3})
        report = settings.read_report()
        self.assertNotIn("Private input", report)
        self.assertNotIn("Test session", report)
        self.assertIn("Nice timing", report)
        secret = r'{"edits":[],"tip":"\u0073k-synthetic-only"}'
        settings.save_report(dict(record, response=secret), {"id": 4})
        self.assertNotIn("synthetic", settings.read_report())
        self.assertNotIn("Nice timing", settings.read_report())
        settings.save_report(dict(record, response="broken private JSON"), {"retry": True, "reason": "Invalid JSON"})
        self.assertNotIn("broken private", settings.read_report())
        self.assertIn("Invalid JSON", settings.read_report())
        os.utime(path, (1, 1))
        self.assertEqual(settings.read_report(), "")
        self.assertFalse(path.exists())
        settings.save_report(record, {"id": 5})
        settings.save_preferences("auto", "example-model")
        self.assertFalse(path.exists())
        self.assertFalse(settings.preferences()[2])

    @unittest.skipUnless(sys.platform == "win32" and shutil.which("powershell.exe"), "Windows DPAPI")
    def test_hook_uses_gui_key_and_model_and_respects_mode(self):
        shutil.copyfile(SRC / "naberius.ps1", self.root / "naberius.ps1")
        shutil.copyfile(SRC / "feedback.schema.json", self.root / "feedback.schema.json")
        settings.save_key("sk-fake-first")
        settings.save_key(" sk-fake-second ")
        key_file = self.root / "api_key.dpapi"
        self.assertNotIn("sk-fake", key_file.read_text())
        settings.save_preferences("saved", "example-model.1")
        script = r"""
. .\naberius.ps1
$folder = (Get-Location).Path
$secretFile = Join-Path $folder 'api_key.dpapi'
$schemaFile = Join-Path $folder 'feedback.schema.json'
$env:OPENAI_API_KEY = 'dummy-environment-value'
$prefs = Get-NaberiusPreferences
if ($prefs.mode -ne 'saved' -or (Get-NaberiusKey $prefs.mode) -cne 'sk-fake-second') {
    throw 'Saved key format is incompatible'
}
if ((Get-NaberiusKey 'auto') -ne 'dummy-environment-value') { throw 'Wrong priority' }
if (Get-NaberiusKey 'cli') { throw 'Direct API enabled in CLI mode' }
function Invoke-WebRequest([byte[]] $Body) {
    $script:sent = [Text.Encoding]::UTF8.GetString($Body) | ConvertFrom-Json
    $json = '{"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":"demo"}]}]}'
    return [pscustomobject]@{RawContentStream=[IO.MemoryStream]::new([Text.Encoding]::UTF8.GetBytes($json))}
}
function Invoke-NaberiusCli { throw 'Unexpected CLI call' }
function Save-NaberiusRecord { return 'ok' }
$record = @{original_text='Test only.'}
$null = Save-NaberiusReview $record (Get-NaberiusKey $prefs.mode) $prefs.api_model
if ($script:sent.model -cne 'example-model.1') { throw 'Selected model was ignored' }
[IO.File]::WriteAllText((Join-Path $folder 'settings.json'), '{')
if ((Get-NaberiusPreferences).mode -ne 'cli') { throw 'Damaged preferences triggered direct API' }
$secretFile = Join-Path $folder 'missing.dpapi'
if (Get-NaberiusKey 'saved') { throw 'Saved mode used environment key' }
"""
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                                cwd=self.root, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
