"""Run the installer only in synthetic profiles, without a shortcut or audio device."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


INSTALLER = Path(__file__).resolve().parents[1] / "install.ps1"


@unittest.skipUnless(shutil.which("powershell.exe"), "Windows installer")
class InstallerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="naberius setup ")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.assertNotEqual(self.home, Path.home())
        self.config = self.home / ".codex" / "hooks.json"
        self.app = self.config.parent / "naberius"
        self.app.mkdir(parents=True)
        (self.app / "cue.wav").write_bytes(b"existing cue")
        (self.app / "history.sqlite3").write_bytes(b"existing data")
        self.target = self.config.parent / "hooks" / "naberius.ps1"

    def install(self, *, remove=False, ok=True):
        action = "-RemoveHook" if remove else "-NoDesktopShortcut"
        script = r"""
if ([IO.Path]::GetFullPath($env:USERPROFILE) -ne (Get-Location).Path) { throw 'Unexpected profile' }
& $env:DEMO_SETUP """ + action
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            cwd=self.home, env={**os.environ, "USERPROFILE": str(self.home), "DEMO_SETUP": str(INSTALLER)},
            capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        self.assertEqual((self.app / "history.sqlite3").read_bytes(), b"existing data")
        self.assertEqual((self.app / "cue.wav").read_bytes(), b"existing cue")

    def test_install_upgrade_and_remove_only_manage_our_exact_script(self):
        foreign = [
            {"type": "command", "command": f'powershell.exe -File "C:\\SeparateApp\\{name}"'}
            for name in ("writing_tutor.ps1", "other-naberius.ps1", "naberius.ps1")
        ]
        foreign += [{"type": "command", "command": f'echo "{self.target}"'},
                    {"type": "command", "command": f'powershell.exe -File "{self.target}" -custom'}]
        legacy = {"type": "command", "command": f'powershell -File "{self.target.with_name("writing_tutor.ps1")}"'}
        data = {"hooks": {"UserPromptSubmit": [{"matcher": "*", "hooks": foreign + [legacy]}],
                          "Stop": [{"hooks": [foreign[0]]}]}, "extra": {"options": [1, 2]}}
        original = json.dumps(data).encode("utf-8")
        self.config.write_bytes(original)
        self.install()
        first = self.config.read_bytes()
        self.install()
        self.assertEqual(self.config.read_bytes(), first)
        decoded = json.loads(first)
        groups = decoded["hooks"]["UserPromptSubmit"]
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0], {"matcher": "*", "hooks": foreign})
        self.assertEqual(len(groups[1]["hooks"]), 1)
        handler = groups[1]["hooks"][0]
        self.assertTrue(handler["async"])
        self.assertIn(f'-File "{self.target}"', handler["command"])
        self.assertTrue(self.target.is_file())
        self.assertTrue((self.app / "viewer.pyw").is_file())
        self.assertTrue((self.app / "naberius_history.py").is_file())
        self.assertTrue((self.app / "naberius_panels.py").is_file())
        # Import only from the installed files, away from the repository.
        subprocess.run([sys.executable, "-B", "-c",
                        "import runpy, voice; assert 'NaberiusViewer' in runpy.run_path('viewer.pyw')"],
                       check=True, cwd=self.app, env={**os.environ, "USERPROFILE": str(self.home)}, timeout=10)
        backups = list(self.config.parent.glob("hooks.json.bak-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), original)
        self.install(remove=True)
        self.install(remove=True)
        data["hooks"]["UserPromptSubmit"][0]["hooks"] = foreign
        self.assertEqual(json.loads(self.config.read_bytes()), data)

    def test_first_install_and_invalid_config(self):
        self.install(remove=True)
        self.assertFalse(self.config.exists())
        self.install()
        self.assertEqual(len(json.loads(self.config.read_bytes())["hooks"]["UserPromptSubmit"]), 1)
        self.target.write_text("existing hook", encoding="utf-8")
        self.config.write_text("{", encoding="utf-8")
        self.install(ok=False)
        self.assertEqual(self.config.read_bytes(), b"{")
        self.assertEqual(self.target.read_text(encoding="utf-8"), "existing hook")
        malformed = b'{"hooks": {"UserPromptSubmit": "invalid"}}'
        self.config.write_bytes(malformed)
        self.install(ok=False)
        self.assertEqual(self.config.read_bytes(), malformed)
        self.assertEqual(self.target.read_text(encoding="utf-8"), "existing hook")
