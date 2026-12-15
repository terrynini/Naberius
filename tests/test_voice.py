"""Check the portable voice player's platform choices without playing audio."""

from __future__ import annotations

import base64
import importlib.util
import io
import sqlite3
import struct
import subprocess
import sys
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch


MODULE_PATH = Path(__file__).resolve().parents[1] / "src" / "voice.py"
sys.path.insert(0, str(MODULE_PATH.parent))
import naberius_store as store
spec = importlib.util.spec_from_file_location("naberius_voice", MODULE_PATH)
voice = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(voice)


class VoiceTest(unittest.TestCase):
    def test_cue_and_fallback_use_master_and_saved_tips_keep_their_original_address(self):
        script = MODULE_PATH.with_name("speak.ps1").read_text(encoding="utf-8")
        self.assertIn(f"$spokenText = '{voice.PHRASE}'", script)
        self.assertEqual(voice.PHRASE.count("Master"), 1)
        self.assertEqual(store.NO_TIP_MESSAGE.count("Master"), 1)
        for title in ("Master", "Summoner"):
            tip = f"Bravo! That pause was perfect, {title}."
            row = dict(original_text="Wait.", suggestion="Wait.", tip=tip)
            self.assertEqual(store.feedback_message(row), ("PRAISE", tip))

    @staticmethod
    def sample_audio() -> bytes:
        audio = io.BytesIO()
        with wave.open(audio, "wb") as output:
            output.setparams((1, 2, 8000, 0, "NONE", ""))
            for level in (0, 100, 400, 1000, 0):
                output.writeframes(struct.pack("<hh", level, -level) * 80)
        return audio.getvalue()

    def test_bill_opens_with_volume_and_closes_for_silence(self) -> None:
        self.assertEqual(voice.wave_motion(self.sample_audio()), bytes([0, 1, 2, 3, 0]))
        self.assertEqual(voice.wave_motion(b"not a wave file"), b"")

    def test_fractional_sample_intervals_do_not_accumulate_drift(self):
        audio = io.BytesIO()
        with wave.open(audio, "wb") as output:
            output.setparams((1, 2, 11025, 0, "NONE", ""))
            output.writeframes(bytes(11025 * 2 * 12))
        self.assertEqual(len(voice.wave_motion(audio.getvalue())), 600)

    def test_windows_driver_position_formats_buffering_and_missing_clock(self):
        driver = Mock()
        driver.waveOutOpen.return_value = driver.waveOutPrepareHeader.return_value = 0
        driver.waveOutWrite.return_value = 0
        # Position in samples, milliseconds and bytes for 8 kHz mono PCM.
        positions = iter([(2, 0), (2, 200), (1, 45), (4, 1040), (8, 0)])
        tracks, observed = [], []

        def get_position(device, stamp, size):
            self.assertEqual(stamp._obj[0], 2)
            self.assertEqual(size, 12)
            stamp._obj[0], stamp._obj[1] = next(positions)
            return 0

        def observe(_):
            track = tracks[0]
            observed.append(track.level_at(track.started + 0.085))
            if len(observed) == 5:
                driver.waveOutWrite.call_args.args[1]._obj.flags = 1

        driver.waveOutGetPosition.side_effect = get_position
        with patch.object(voice.ctypes, "WinDLL", create=True, return_value=driver), \
             patch.object(voice.time, "sleep", side_effect=observe):
            self.assertTrue(voice._play_tracked(self.sample_audio(), bytes([3, 1, 2, 3, 1]), tracks.append))
        self.assertEqual(observed, [0, 1, 2, 3, 1])
        self.assertEqual(tracks[0].level_at(tracks[0].started + 0.085), 0)
        driver.waveOutReset.assert_not_called()
        driver.waveOutUnprepareHeader.assert_called_once()
        driver.waveOutClose.assert_called_once()

    def test_windows_player_releases_buffer_if_playback_is_interrupted(self):
        driver = Mock()
        driver.waveOutOpen.return_value = driver.waveOutPrepareHeader.return_value = 0
        driver.waveOutWrite.return_value = 0
        with patch.object(voice.ctypes, "WinDLL", create=True, return_value=driver), \
             self.assertRaisesRegex(RuntimeError, "Interrupted"):
            voice._play_tracked(self.sample_audio(), bytes([0, 1]), Mock(side_effect=RuntimeError("Interrupted")))
        self.assertEqual([call[0] for call in driver.method_calls[-3:]],
                         ["waveOutReset", "waveOutUnprepareHeader", "waveOutClose"])

    def test_windows_tip_and_test_cue_use_the_same_tracked_player(self) -> None:
        audio = self.sample_audio()
        motion = Mock()
        with patch.object(voice.sys, "platform", "win32"), \
                patch.object(voice, "_play_tracked", return_value=True) as player, \
                patch.object(voice, "run", return_value=audio), \
                patch.object(voice, "ERROR"), patch.object(voice, "CUE") as cue:
            cue.is_file.return_value = True
            cue.read_bytes.return_value = audio
            voice.speak_native("Hello, Master.", motion)
            self.assertEqual(voice.play_feedback(None, motion), 0)
            self.assertEqual(player.call_count, 2)
            for args, _ in player.call_args_list:
                self.assertEqual(args, (audio, bytes([0, 1, 2, 3, 0]), motion, None))

    def test_windows_warmup_and_two_tips_use_one_private_pipe_without_playing_warmup(self):
        session = voice.WindowsVoice()
        audio = self.sample_audio()
        reply = struct.pack("<I", len(audio)) + audio
        child = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(reply * 3))
        child.poll.return_value = None
        tips = ["Bravo! Café.\nA second line.", "Careful. $name 'word' | &"]
        with patch.object(voice.subprocess, "Popen", return_value=child) as start, \
             patch.object(voice, "CUE", Path("missing-cue.wav")), \
             patch.object(session.output, "open") as prepare, patch.object(voice, "_play_tracked") as player, \
             patch.object(voice.sys, "platform", "win32"), patch.object(voice, "run") as cold:
            session.warm_up()
            prepare.assert_called_once_with(8000, 1)
            player.assert_not_called()
            for tip in tips:
                voice.speak_native(tip, Mock(), session=session)
            start.assert_called_once()
            self.assertEqual(start.call_args.args[0][-1], "-Worker")
            self.assertEqual([base64.b64decode(s).decode() for s in child.stdin.getvalue().splitlines()],
                             ["Ready.", *tips])
            cold.assert_not_called()
            self.assertEqual(player.call_count, 2)
            self.assertTrue(all(call.args[3] is session.output for call in player.call_args_list))
            session.close()
        self.assertTrue(child.stdin.closed and child.stdout.closed)
        child.wait.assert_called_once()

    def test_broken_worker_falls_back_once_and_restarts_for_the_next_request(self):
        session = voice.WindowsVoice()
        audio = self.sample_audio()
        broken = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(struct.pack("<I", len(audio)) + b"RIFF"))
        good = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(struct.pack("<I", len(audio)) + audio))
        with patch.object(voice.subprocess, "Popen", side_effect=[broken, good]) as start, \
             patch.object(voice.sys, "platform", "win32"), patch.object(voice, "_play_tracked") as player, \
             patch.object(voice, "run", return_value=audio) as cold:
            voice.speak_native("Careful. One.", Mock(), session=session)
            self.assertTrue(broken.stdin.closed and broken.stdout.closed)
            voice.speak_native("Bravo! Two.", Mock(), session=session)
            cold.assert_called_once()
            self.assertEqual(cold.call_args.kwargs["input_text"], "Careful. One.")
            self.assertEqual(start.call_count, 2)
            self.assertEqual(player.call_count, 2)
            session.close()

    def test_shared_output_reuses_handle_resets_clock_and_reopens_for_format_or_device_change(self):
        driver = Mock()
        driver.waveOutOpen.return_value = driver.waveOutPrepareHeader.return_value = 0
        driver.waveOutUnprepareHeader.return_value = driver.waveOutReset.return_value = 0

        def write(device, header, size):
            header._obj.flags = 1
            return 0

        driver.waveOutWrite.side_effect = write
        output, tracks = voice._WaveOutput(), []
        with patch.object(voice.ctypes, "WinDLL", create=True, return_value=driver):
            for _ in range(2):
                self.assertTrue(voice._play_tracked(self.sample_audio(), bytes([1]), tracks.append, output))
            self.assertEqual(len(tracks), 2)
            driver.waveOutOpen.assert_called_once()
            driver.waveOutReset.assert_called_once()
            driver.waveOutClose.assert_not_called()
            self.assertEqual(driver.waveOutUnprepareHeader.call_count, 2)
            self.assertTrue(output.open(22050, 1))
            driver.waveOutReset.return_value = 1
            self.assertTrue(output.open(22050, 1))
            output.close()
            output.close()
            self.assertEqual(driver.waveOutOpen.call_count, 3)
            self.assertEqual(driver.waveOutClose.call_count, 3)

    def test_dismissing_one_tip_keeps_the_warm_output_for_its_successor(self):
        driver = Mock()
        for name in ("Open", "Write", "Reset", "PrepareHeader", "UnprepareHeader"):
            getattr(driver, "waveOut" + name).return_value = 0
        output = voice._WaveOutput()
        cancel = voice.Event()
        with patch.object(voice.ctypes, "WinDLL", create=True, return_value=driver):
            voice._play_tracked(self.sample_audio(), b"\x01", lambda _: cancel.set(), output, cancel)
            self.assertFalse(output.stopping.is_set())
            driver.waveOutReset.assert_called_once()
            driver.waveOutClose.assert_not_called()
            driver.waveOutWrite.side_effect = lambda _d, h, _s: setattr(h._obj, "flags", 1) or 0
            motion = Mock()
            voice._play_tracked(self.sample_audio(), b"\x01", motion, output, voice.Event())
            motion.assert_called_once()
            driver.waveOutOpen.assert_called_once()
            output.close()

    def test_dismiss_during_synthesis_does_not_start_playback(self):
        cancel, session = voice.Event(), Mock()
        session.render.side_effect = lambda _: cancel.set() or self.sample_audio()
        session.output.stopping.is_set.return_value = False
        with patch.object(voice.sys, "platform", "win32"), patch.object(voice, "_play_windows_wave") as player:
            voice.speak_native("Tip", Mock(), session=session, cancel=cancel)
            session.render.assert_called_once()
            player.assert_not_called()

    def test_native_cancellation_stops_only_the_current_child(self):
        cancel, child = voice.Event(), Mock()
        def timeout(**_):
            cancel.set()
            raise subprocess.TimeoutExpired("say", 0.05)

        child.communicate.side_effect = timeout
        with patch.object(voice.subprocess, "Popen") as start:
            start.return_value.__enter__.return_value = child
            voice._run_player(["say"], cancel, "My lesson.")
            child.terminate.assert_called_once()
            child.kill.assert_not_called()
            voice._run_player(["say"], cancel, "Do not play.")
            start.assert_called_once()

    def test_viewer_shutdown_interrupts_playback_and_releases_the_device(self):
        driver = Mock()
        driver.waveOutOpen.return_value = driver.waveOutPrepareHeader.return_value = 0
        driver.waveOutWrite.return_value = driver.waveOutUnprepareHeader.return_value = 0
        output = voice._WaveOutput()
        with patch.object(voice.ctypes, "WinDLL", create=True, return_value=driver):
            self.assertTrue(voice._play_tracked(self.sample_audio(), b"\x01",
                                               lambda track: output.stopping.set(), output))
        self.assertEqual([call[0] for call in driver.method_calls[-3:]],
                         ["waveOutReset", "waveOutUnprepareHeader", "waveOutClose"])

    def test_windows_fallback_uses_the_same_audio_for_motion_and_playback(self) -> None:
        audio = self.sample_audio()
        player = Mock(SND_MEMORY=4, SND_NODEFAULT=2)
        events = []
        player.PlaySound.side_effect = lambda data, flags: events.append(data)
        with patch.object(voice.sys, "platform", "win32"), \
             patch.object(voice, "_play_tracked", return_value=False), \
             patch.dict(sys.modules, {"winsound": player}), \
             patch.object(voice, "run", return_value=audio) as run:
            voice.speak_native("Summoner, splendid timing.", events.append)
        self.assertEqual(events[0].frames, bytes([0, 1, 2, 3, 0]))
        self.assertIsNone(events[0].position)
        self.assertEqual(events[1], audio)
        self.assertEqual(run.call_args.kwargs["input_text"], "Summoner, splendid timing.")
        self.assertIn("-WaveStdout", run.call_args.args[0])

    def test_native_cadence_leaves_a_pause_after_the_opening(self) -> None:
        frames = []
        with patch.object(voice.sys, "platform", "darwin"), \
             patch.object(voice.shutil, "which", return_value="/usr/bin/say"), \
             patch.object(voice, "run"):
            voice.speak_native("Careful. Use the plural.", frames.append)
        self.assertEqual(len(frames), 2)
        self.assertTrue(all(3 in phrase.frames and phrase.frames.endswith(bytes(5)) for phrase in frames))
        self.assertTrue(all(phrase.interval == 0.05 for phrase in frames))

    def test_macos_plays_the_portable_file(self) -> None:
        path = Path("/tmp/cue.wav")
        with patch.object(voice.sys, "platform", "darwin"), \
             patch.object(voice.shutil, "which", return_value="/usr/bin/afplay"), \
             patch.object(voice, "run") as run:
            voice.play_file(path)
        run.assert_called_once_with(["/usr/bin/afplay", str(path)])

    def test_linux_tries_another_player_if_first_fails(self) -> None:
        def run(command: list[str]) -> None:
            if command[0] == "/usr/bin/paplay":
                raise subprocess.CalledProcessError(1, command)

        with patch.object(voice.sys, "platform", "linux"), \
             patch.object(voice.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"), \
             patch.object(voice, "run", side_effect=run) as mocked_run:
            voice.play_file(Path("/tmp/cue.wav"))
        self.assertEqual(mocked_run.call_count, 2)
        self.assertEqual(mocked_run.call_args.args[0][0], "/usr/bin/pw-play")

    def test_macos_uses_system_voice_without_file(self) -> None:
        with patch.object(voice.sys, "platform", "darwin"), \
             patch.object(voice.shutil, "which", return_value="/usr/bin/say"), \
             patch.object(voice, "run") as run:
            voice.speak_native()
        run.assert_called_once_with(["/usr/bin/say"], input_text=voice.PHRASE)

    def test_linux_tip_is_sent_through_stdin(self) -> None:
        tip = "Use a shorter sentence."
        with patch.object(voice.sys, "platform", "linux"), \
             patch.object(voice.shutil, "which", return_value="/usr/bin/espeak-ng"), \
             patch.object(voice, "run") as run:
            voice.speak_native(tip)
        run.assert_called_once_with(["/usr/bin/espeak-ng", "--stdin"], input_text=tip)

    def test_windows_tip_is_sent_through_stdin(self) -> None:
        tip = "Use a shorter sentence."
        with patch.object(voice.sys, "platform", "win32"), \
             patch.object(voice, "run") as run:
            voice.speak_native(tip)
        command = run.call_args.args[0]
        self.assertEqual(command[-1], "-ReadStdin")
        self.assertNotIn(tip, command)
        self.assertEqual(run.call_args.kwargs["input_text"], tip)

    def test_legacy_generic_tip_explains_the_shorter_phrase_on_replay(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE feedback (id INTEGER, original_text TEXT, suggestion TEXT, tip TEXT)")
        db.execute("INSERT INTO feedback VALUES (?, ?, ?, ?)",
                   (15, "also the door of the car", "Also, the car door.", store.LEGACY_HINT))
        row = db.execute("SELECT * FROM feedback WHERE id = ?", (15,)).fetchone()
        with patch.object(store, "connect", return_value=db):
            spoken = voice.load_tip(15)
        self.assertEqual(store.feedback_message(row), ("CORRECTION", spoken))
        self.assertIn("car door", spoken)
        self.assertIn("shorter", spoken)
        self.assertIn("Master", spoken)
        self.assertNotIn("highlight", spoken)
        self.assertLessEqual(len(spoken), 150)
        self.assertEqual(row["suggestion"], "Also, the car door.")
        self.assertEqual(row["tip"], store.LEGACY_HINT)

    def test_replay_checks_the_selected_edit_before_speaking(self) -> None:
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE feedback (id INTEGER, original_text TEXT, suggestion TEXT, tip TEXT)")
        db.executemany("INSERT INTO feedback VALUES (?, ?, ?, ?)", [
            (7, "A slient room.", "A silent room.", "Summoner, your precision humbled me."),
            (8, "All clear.", "All clear.", "Bravo! Your timing is perfect."),
        ])
        with patch.object(store, "connect", return_value=db):
            spoken = voice.load_tip(7)
        self.assertTrue(spoken.startswith("Careful."))
        self.assertIn("word 2", spoken)
        self.assertNotIn("humbled", spoken)

    def test_missing_tip_speaks_the_card_message_and_keeps_the_cue_for_test_playback(self) -> None:
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE feedback (id INTEGER, original_text TEXT, suggestion TEXT, tip TEXT)")
        db.execute("INSERT INTO feedback VALUES (?, ?, ?, ?)", (9, "Private text", "Private text", "  "))
        with patch.object(store, "connect", return_value=db), patch.object(voice, "ERROR"), \
             patch.object(voice, "speak_native") as speak, patch.object(voice, "play_file") as play, \
             patch.object(voice, "CUE") as cue:
            cue.is_file.return_value = True
            motion = Mock()
            self.assertEqual(voice.play_feedback(9, motion), 0)
            speak.assert_called_once_with(store.NO_TIP_MESSAGE, motion)
            play.assert_not_called()
            self.assertEqual(voice.play_feedback(None), 0)
            play.assert_called_once_with(cue)

    def test_deleted_row_does_not_trigger_a_cue_or_filler(self) -> None:
        with patch.object(voice, "load_tip", return_value=""), patch.object(voice, "ERROR"), \
             patch.object(voice, "speak_native") as speak, patch.object(voice, "play_file") as play:
            self.assertEqual(voice.play_feedback(404), 0)
            speak.assert_not_called()
            play.assert_not_called()

    def test_only_the_opening_uses_a_special_rate(self) -> None:
        for platform, player in (("darwin", "say"), ("linux", "espeak-ng")):
            with self.subTest(platform=platform), patch.object(voice.sys, "platform", platform), \
                    patch.object(voice.shutil, "which", return_value=player), patch.object(voice, "run") as run:
                voice.speak_native("Bravo! Summoner, splendid timing.")
                voice.speak_native("Careful. Use the plural.")
                calls = run.call_args_list
                self.assertEqual([c.kwargs["input_text"] for c in calls],
                                 ["Bravo!", "Summoner, splendid timing.", "Careful.", "Use the plural."])
                self.assertGreater(int(calls[0].args[0][2]), int(calls[2].args[0][2]))
                self.assertEqual(calls[1].args[0], calls[3].args[0])

    def test_saved_tip_takes_priority_over_fixed_cue(self) -> None:
        with patch.object(voice.sys, "argv", ["voice.py", "--tip-id", "7"]), \
             patch.object(voice, "load_tip", return_value="Shorten the opening."), \
             patch.object(voice, "speak_native") as speak, \
             patch.object(voice, "play_file") as play, \
             patch.object(voice, "ERROR") as error_file:
            error_file.unlink.return_value = None
            result = voice.main()
        self.assertEqual(result, 0)
        speak.assert_called_once_with("Shorten the opening.")
        play.assert_not_called()


if __name__ == "__main__":
    unittest.main()
