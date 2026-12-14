"""Windows tutor preferences. The viewer never needs to decrypt a saved key."""

from __future__ import annotations

import ctypes
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import NamedTuple


ROOT = Path.home() / ".codex" / "naberius"
DEFAULT_MODEL = "gpt-6-luna"
MODES = {"auto": "Automatic", "saved": "Saved key", "cli": "CLI only"}
MODEL_ID = re.compile(r"(?!sk-)[a-z0-9][a-z0-9_.:-]{0,127}", re.ASCII | re.I)


class Preferences(NamedTuple):
    mode: str
    api_model: str
    diagnostics: bool = False


def preferences() -> Preferences:
    try:
        data = json.loads((ROOT / "settings.json").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return Preferences("auto", DEFAULT_MODEL)
    if not isinstance(data, dict):
        raise ValueError("Invalid preferences.")
    mode, model = data.get("mode"), data.get("api_model")
    if not isinstance(mode, str) or mode not in MODES or not isinstance(model, str) or not MODEL_ID.fullmatch(model):
        raise ValueError("Invalid preferences.")
    return Preferences(mode, model, data.get("diagnostics") is True)


def has_key() -> bool:
    return (ROOT / "api_key.dpapi").is_file()


def environment_source() -> str | None:
    """Match the hook's precedence. Return only a variable name for display."""
    import winreg

    for name in ("OPENAI_API_KEY", "CODEX_API_KEY"):
        if os.environ.get(name):
            return name
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as env:
                if winreg.QueryValueEx(env, name)[0]:
                    return name
        except OSError:
            continue
    return None


def _write(name: str, data: bytes) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(dir=ROOT, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        temp.replace(ROOT / name)
    finally:
        temp.unlink(missing_ok=True)


def save_preferences(mode: str, model: str, diagnostics: bool = False) -> None:
    if mode not in MODES or not MODEL_ID.fullmatch(model):
        raise ValueError("Invalid preferences.")
    data = {"mode": mode, "api_model": model}
    if diagnostics:
        data["diagnostics"] = True
    _write("settings.json", json.dumps(data, indent=2).encode("utf-8"))
    if not diagnostics:
        (ROOT / "diagnostics.json").unlink(missing_ok=True)


def expire_report() -> None:
    path = ROOT / "diagnostics.json"
    if path.is_file() and path.stat().st_mtime < time.time() - 86400:
        path.unlink(missing_ok=True)


def read_report() -> str:
    """Expire the one local report on the next launch or read."""
    expire_report()
    if not preferences().diagnostics:
        return ""
    try:
        return (ROOT / "diagnostics.json").read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def _report_attempt(mode: str, response: str, decision: str) -> dict:
    # Parse before filtering so a JSON escape cannot conceal a key. Never log
    # malformed text, transport errors, the request, credentials or session IDs.
    try:
        reply = json.loads(response)
    except (TypeError, ValueError, RecursionError):
        reply = None
    if re.search(r"sk-[a-z0-9_-]+|bearer\s+\S+", json.dumps(reply), re.I):
        reply = "[reply omitted because it may contain a key]"
    return {"route": mode, "decision": decision, "reply": reply}


def save_report(record: dict, result: dict) -> None:
    """Keep both attempts together even when several prompts finish out of order."""
    if not preferences().diagnostics:
        return
    attempts = []
    previous = record.get("previous_attempt")
    if previous:
        attempts.append(_report_attempt(previous["mode"], previous["response"], previous["reason"]))
    attempts.append(_report_attempt(record["mode"], record["response"], result.get("reason", "Accepted")))
    report = {
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "review_id": result.get("id"),
        "attempts": attempts,
    }
    _write("diagnostics.json", json.dumps(report, indent=2, ensure_ascii=False).encode("utf-8"))


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _protect(key: str) -> bytes:
    # Windows PowerShell ConvertFrom-SecureString uses hex-encoded DPAPI
    # ciphertext over UTF-16LE bytes, with no terminator or extra entropy.
    protect = ctypes.WinDLL("crypt32", use_last_error=True).CryptProtectData
    protect.argtypes = [ctypes.POINTER(_Blob), ctypes.c_wchar_p, ctypes.POINTER(_Blob),
                        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_Blob)]
    protect.restype = ctypes.c_int
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    clear = ctypes.create_string_buffer(key.encode("utf-16-le"))
    source = _Blob(ctypes.sizeof(clear) - 1, ctypes.addressof(clear))
    result = _Blob()
    try:
        # CRYPTPROTECT_UI_FORBIDDEN, scoped to the current Windows user.
        if not protect(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.string_at(result.data, result.size).hex().encode("ascii")
    finally:
        ctypes.memset(clear, 0, ctypes.sizeof(clear))
        if result.data:
            free(result.data)


def save_key(key: str) -> None:
    key = key.strip()
    if not re.fullmatch(r"sk-[a-zA-Z0-9_-]+", key):
        raise ValueError("Enter one OpenAI key beginning with sk- and no spaces.")
    _write("api_key.dpapi", _protect(key))


def remove_key() -> None:
    (ROOT / "api_key.dpapi").unlink(missing_ok=True)
