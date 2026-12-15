"""Speak saved writing tips or play Naberius's local voice cue."""

from __future__ import annotations

import argparse
import base64
import ctypes
import io
import shutil
import sqlite3
import struct
import subprocess
import sys
import time
import wave
from array import array
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from threading import Event, Thread, Timer


ROOT = Path(__file__).resolve().parent
CUE = ROOT / "cue.wav"
ERROR = ROOT / "sound_error.txt"
PHRASE = "Master. I am Naberius. Your computer lists me as an audio device."
FRAME_SECONDS = 0.020
TEXT_SECONDS = 0.050
RENDER_TIMEOUT = 10  # Seconds for speech synthesis only, never for playback.


class SpeechMotion:
    """One track shared by the playback worker and the popup, without queuing poses."""

    def __init__(self, frames: bytes, interval: float = FRAME_SECONDS, *, tracked: bool = False) -> None:
        self.frames = frames
        self.interval = interval
        self.started = time.monotonic()
        # The worker publishes the latest position. Only the worker owns the audio handle.
        self.position: float | None = 0.0 if tracked else None

    def level_at(self, now: float) -> int:
        elapsed = self.position
        if elapsed is None:
            elapsed = now - self.started
        elif elapsed == 0:
            return 0  # The device is still buffering.
        index = int(elapsed / self.interval)
        return self.frames[index] if elapsed >= 0 and index < len(self.frames) else 0


Motion = Callable[[SpeechMotion], None]


def run(command: list[str], input_text: str | None = None, *, capture: bool = False) -> bytes | None:
    result = subprocess.run(
        command,
        input=input_text.encode("utf-8") if input_text is not None else None,
        check=True,
        stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=RENDER_TIMEOUT if capture else None,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return result.stdout


def _run_player(command: list[str], cancel: Event | None, text: str | None = None) -> None:
    """Interrupt only this popup's native player on macOS and Linux."""
    if cancel is None:
        if text is None:
            run(command)
        else:
            run(command, input_text=text)
        return
    if cancel.is_set():
        return
    data = text.encode("utf-8") if text is not None else None
    with subprocess.Popen(command, stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
        while not cancel.is_set():
            try:
                child.communicate(input=data, timeout=0.05)
            except subprocess.TimeoutExpired:
                data = None  # communicate resumes the original input on the next call.
                continue
            if child.returncode:
                raise subprocess.CalledProcessError(child.returncode, command)
            return
        child.terminate()
        try:
            child.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            child.kill()


def wave_motion(audio: bytes) -> bytes:
    """Measure 20 ms of PCM per pose. Round absolute boundaries to avoid drift."""
    levels = []
    try:
        with wave.open(io.BytesIO(audio), "rb") as source:
            if source.getsampwidth() != 2:
                return b""
            step = source.getframerate() * FRAME_SECONDS
            while source.tell() < source.getnframes():
                end = round((len(levels) + 1) * step)
                block = source.readframes(max(1, end - source.tell()))
                if not block:
                    break
                samples = array("h", block)
                if sys.byteorder == "big":
                    samples.byteswap()
                levels.append(sum(map(abs, samples)) / len(samples))
    except (wave.Error, EOFError, ValueError):
        return b""
    if not levels:
        return b""
    peak = max(100, sorted(levels)[int(len(levels) * 0.95)])
    thresholds = (max(20, peak * 0.045), peak * 0.28, peak * 0.65)
    return bytes(sum(level > limit for limit in thresholds) for level in levels)


def text_motion(text: str, words_per_minute: int = 175) -> bytes:
    """Estimate cadence for native players that speak directly to the speakers."""
    frames = bytearray()
    syllable = (1, 2, 3, 2, 1, 2, 1, 2, 3, 2)
    for word in text.split():
        count = round(60 / words_per_minute / TEXT_SECONDS) + min(4, len(word) // 4)
        frames.extend(syllable[i % len(syllable)] for i in range(count - 1))
        pause = 5 if word.endswith((".", "!", "?")) else 3 if word.endswith(",") else 1
        frames.extend(bytes(pause))
    return bytes(frames)


class _WaveHeader(ctypes.Structure):
    """WinMM WAVEHDR. The pointer-sized fields differ on 32-bit and 64-bit Windows."""

    _fields_ = [("data", ctypes.c_void_p), ("length", ctypes.c_uint32),
                ("recorded", ctypes.c_uint32), ("user", ctypes.c_size_t),
                ("flags", ctypes.c_uint32), ("loops", ctypes.c_uint32),
                ("next", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]


class _WaveOutput:
    """One WinMM output handle, used serially by the viewer's voice worker."""

    def __init__(self) -> None:
        self.device = ctypes.c_void_p()
        self.format: tuple[int, int] | None = None
        self.stopping = Event()

    def open(self, rate: int, channels: int) -> bool:
        if self.stopping.is_set() or channels not in (1, 2) or not 0 < rate * channels * 2 <= 0xFFFFFFFF:
            return False
        if self.format == (rate, channels):
            # WinMM's clock counts from device open/reset, not from waveOutWrite.
            # Reset the idle handle so the next alert's first frame starts at zero.
            if not self.winmm.waveOutReset(self.device):
                return True
        self.close()
        try:
            self.winmm = ctypes.WinDLL("winmm")
        except OSError:
            return False
        align = channels * 2
        fmt = struct.pack("<HHIIHHH", 1, channels, rate, rate * align, align, 16, 0)
        if self.winmm.waveOutOpen(ctypes.byref(self.device), -1, fmt, 0, 0, 0):
            return False
        self.format = (rate, channels)
        return True

    def close(self) -> None:
        if self.format is not None:
            self.winmm.waveOutClose(self.device)
            self.format = None


def _play_tracked(audio: bytes, frames: bytes, motion: Motion, output: _WaveOutput | None = None,
                  cancel: Event | None = None) -> bool:
    """Play in-memory PCM. Return False only if playback never started."""
    with wave.open(io.BytesIO(audio), "rb") as source:
        rate, channels = source.getframerate(), source.getnchannels()
        if channels not in (1, 2) or source.getsampwidth() != 2 or not rate:
            return False
        pcm = source.readframes(source.getnframes())
    if not pcm:
        return False
    player = output or _WaveOutput()
    if not player.open(rate, channels):
        return False
    winmm, device = player.winmm, player.device
    align = channels * 2
    # Keep the sample buffer and header alive until waveOutUnprepareHeader.
    samples = ctypes.create_string_buffer(pcm, len(pcm))
    header = _WaveHeader(ctypes.addressof(samples), len(pcm))
    args = (device, ctypes.byref(header), ctypes.sizeof(header))
    reusable = False
    done = 0x0001  # WHDR_DONE
    try:
        if winmm.waveOutPrepareHeader(*args):
            return False
        try:
            if cancel is not None and cancel.is_set():
                return True
            if winmm.waveOutWrite(*args):
                return False
            track = SpeechMotion(frames, tracked=True)
            motion(track)
            duration = len(pcm) / (rate * align)
            # MMTIME contains a DWORD format tag and an eight-byte union. Drivers
            # may return TIME_MS (1) or TIME_BYTES (4) instead of TIME_SAMPLES (2).
            stamp = (ctypes.c_uint32 * 3)()
            units = {1: 1000, 2: rate, 4: rate * align}
            while not header.flags & done:
                if player.stopping.is_set():
                    return True  # The viewer is closing. Never replay this buffer.
                if cancel is not None and cancel.is_set():
                    # Reset from the audio thread, retaining the warm device.
                    track.position = 0.0
                    reusable = True
                    return True
                now = time.monotonic()
                if now - track.started > duration + 5:
                    raise RuntimeError("The audio device stopped responding.")
                stamp[0] = 2
                error = winmm.waveOutGetPosition(device, ctypes.byref(stamp), ctypes.sizeof(stamp))
                if error or stamp[0] not in units:
                    # Keep playing the same buffer if timing is unavailable.
                    track.position = None
                else:
                    track.position = min(duration, stamp[1] / units[stamp[0]])
                time.sleep(0.008)
            track.position = 0.0
            reusable = True
            return True
        finally:
            if not header.flags & done:
                if winmm.waveOutReset(device):
                    reusable = False
            if winmm.waveOutUnprepareHeader(*args):
                reusable = False
    finally:
        if output is None or not reusable:
            player.close()


def _play_windows_wave(audio: bytes, text: str, motion: Motion, output: _WaveOutput | None = None,
                       cancel: Event | None = None) -> None:
    frames = wave_motion(audio)
    if frames and _play_tracked(audio, frames, motion, output, cancel=cancel):
        return
    if (output is not None and output.stopping.is_set()) or (cancel is not None and cancel.is_set()):
        return
    import winsound

    motion(SpeechMotion(frames) if frames else SpeechMotion(text_motion(text), TEXT_SECONDS))
    flags = winsound.SND_MEMORY | winsound.SND_NODEFAULT
    if cancel is None:
        winsound.PlaySound(audio, flags)
        return
    # SND_MEMORY is synchronous. Stop this fallback before starting the next
    # popup, so that a late cancellation can never cut off its successor.
    finished = Event()

    def stop_on_cancel() -> None:
        while not finished.wait(0.02):
            if cancel.is_set():
                winsound.PlaySound(None, 0)
                return

    watcher = Thread(target=stop_on_cancel, daemon=True)
    watcher.start()
    try:
        if not cancel.is_set():
            winsound.PlaySound(audio, flags)
    finally:
        finished.set()
        watcher.join()


def play_file(path: Path, *, cancel: Event | None = None) -> None:
    if sys.platform == "win32":
        import winsound

        winsound.PlaySound(str(path), winsound.SND_FILENAME)
        return
    if sys.platform == "darwin":
        players = (("afplay", []),)
    else:
        players = (
            ("paplay", []),
            ("pw-play", []),
            ("aplay", []),
            ("ffplay", ["-nodisp", "-autoexit", "-loglevel", "quiet"]),
        )
    for name, args in players:
        executable = shutil.which(name)
        if executable:
            try:
                _run_player([executable, *args, str(path)], cancel)
                return
            except (OSError, subprocess.CalledProcessError):
                continue
    raise RuntimeError("No working WAV player found.")


def _speech_command() -> list[str]:
    script = ROOT / "speak.ps1"
    if not script.is_file():
        raise RuntimeError("The Windows voice script is missing.")
    return [
        "powershell.exe", "-NoProfile", "-WindowStyle", "Hidden",
        "-ExecutionPolicy", "Bypass", "-File", str(script),
    ]


class WindowsVoice:
    """Viewer-scoped synthesizer and shared audio device. Requests are serialized."""

    def __init__(self) -> None:
        self.process: subprocess.Popen | None = None
        self.output = _WaveOutput()

    def _start(self) -> None:
        self.process = subprocess.Popen(
            [*_speech_command(), "-Worker"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def warm_up(self) -> None:
        """Open the device while PowerShell loads. Never submit the warm-up WAV."""
        try:
            self._start()
            # The installed greeting normally has the local synthesizer's format.
            try:
                with wave.open(str(CUE), "rb") as cue:
                    if cue.getsampwidth() == 2 and cue.getnchannels() in (1, 2):
                        self.output.open(cue.getframerate(), cue.getnchannels())
            except (OSError, EOFError, wave.Error):
                pass
            audio = self.render("Ready.")
            if audio:
                with wave.open(io.BytesIO(audio), "rb") as source:
                    fmt = source.getframerate(), source.getnchannels()
                    if self.output.format != fmt and source.getsampwidth() == 2:
                        self.output.open(*fmt)
        except (OSError, RuntimeError, EOFError, wave.Error):
            # A missing device or speech engine at startup needn't disable later tips.
            self.close()

    def render(self, text: str) -> bytes | None:
        """Exchange one UTF-8 line for a length-prefixed WAV. Fall back on pipe failure."""
        if self.output.stopping.is_set():
            return None
        try:
            if self.process is None or self.process.poll() is not None:
                self._close_process()
                self._start()
            child = self.process
            assert child and child.stdin and child.stdout
            # Killing a stalled worker also releases a blocked pipe read or write.
            timeout = Timer(RENDER_TIMEOUT, child.kill)
            timeout.start()
            try:
                child.stdin.write(base64.b64encode(text.encode("utf-8")) + b"\n")
                child.stdin.flush()
                header = child.stdout.read(4)
                size = int.from_bytes(header, "little")
                if len(header) != 4 or not 44 <= size <= 16 * 1024 * 1024:
                    raise RuntimeError("Invalid speech response size.")
                audio = child.stdout.read(size)
                if len(audio) != size or not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
                    raise RuntimeError("Incomplete speech response.")
                return audio
            finally:
                timeout.cancel()
        except (OSError, RuntimeError):
            self._close_process()
            return None

    def _close_process(self) -> None:
        child, self.process = self.process, None
        if child is not None:
            assert child.stdin and child.stdout
            try:
                child.stdin.close()  # EOF lets PowerShell dispose the synthesizer.
            except OSError:
                pass
            try:
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            child.stdout.close()

    def close(self) -> None:
        self.output.close()
        self._close_process()


def speak_native(text: str = PHRASE, motion: Motion | None = None, *, session: WindowsVoice | None = None,
                 cancel: Event | None = None) -> None:
    if cancel is not None and cancel.is_set():
        return
    if sys.platform == "win32":
        if motion is None:
            run([*_speech_command(), "-ReadStdin"], input_text=text)
            return
        audio = session.render(text) if session else None
        if (session and session.output.stopping.is_set()) or (cancel is not None and cancel.is_set()):
            return
        if not audio:
            audio = run([*_speech_command(), "-ReadStdin", "-WaveStdout"], input_text=text, capture=True)
        if not audio:
            raise RuntimeError("The Windows voice returned no audio.")
        _play_windows_wave(audio, text, motion, session.output if session else None, cancel)
        return

    def speak(command: list[str], phrase: str, speed: int = 175) -> None:
        if cancel is not None and cancel.is_set():
            return
        if motion is not None:
            motion(SpeechMotion(text_motion(phrase, speed), TEXT_SECONDS))
        _run_player(command, cancel, phrase)

    opener, _, rest = text.partition(" ")
    rate = {"Bravo!": "220", "Careful.": "120"}.get(opener)
    if sys.platform == "darwin":
        executable = shutil.which("say")
        if executable:
            if rate and rest:
                speak([executable, "-r", rate], opener, int(rate))
                text = rest
            speak([executable], text)
            return
    else:
        for name in ("espeak-ng", "espeak"):
            executable = shutil.which(name)
            if executable:
                try:
                    if rate and rest:
                        speak([executable, "-s", rate, "--stdin"], opener, int(rate))
                        text, rate = rest, None
                    speak([executable, "--stdin"], text)
                    return
                except (OSError, subprocess.CalledProcessError):
                    continue
    raise RuntimeError("No system speech engine found.")


def load_tip(result_id: int) -> str:
    from naberius_store import connect, feedback_message

    with closing(connect()) as connection:
        row = connection.execute(
            "SELECT original_text, suggestion, tip FROM feedback WHERE id = ?", (result_id,)
        ).fetchone()
    if not row:
        return ""
    _, spoken = feedback_message(row)
    return spoken


def play_feedback(tip_id: int | None, motion: Motion | None = None, *, session: WindowsVoice | None = None,
                  cancel: Event | None = None) -> int:
    try:
        if cancel is not None and cancel.is_set():
            return 0
        ERROR.unlink(missing_ok=True)
        if tip_id is not None:
            tip = load_tip(tip_id)
            if not tip:
                # This result was deleted after the viewer queued it.
                return 0
        else:
            tip = PHRASE
        if tip_id is None and CUE.is_file():
            try:
                if motion is not None and sys.platform == "win32":
                    _play_windows_wave(CUE.read_bytes(), PHRASE, motion, session.output if session else None, cancel)
                    return 0
                if motion is not None:
                    frames = wave_motion(CUE.read_bytes())
                    motion(SpeechMotion(frames) if frames else SpeechMotion(text_motion(PHRASE), TEXT_SECONDS))
                if cancel is None:
                    play_file(CUE)
                else:
                    play_file(CUE, cancel=cancel)
                return 0
            except (OSError, RuntimeError, wave.Error, EOFError, subprocess.CalledProcessError):
                pass
        if session is not None or cancel is not None:
            speak_native(tip, motion, session=session, cancel=cancel)
        elif motion is not None:
            speak_native(tip, motion)
        else:
            speak_native(tip)
        return 0
    except (OSError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as error:
        if not ERROR.exists():
            ERROR.write_text(str(error), encoding="utf-8")
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Play the Naberius voice cue or speak a saved tip.")
    parser.add_argument("--tip-id", type=int, metavar="ID")
    return play_feedback(parser.parse_args().tip_id)


if __name__ == "__main__":
    raise SystemExit(main())
