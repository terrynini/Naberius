"""The README tour must work without a hook, credentials or an installed history."""

import gc
import json
import sys
import tempfile
import tkinter as tk
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import demo
import naberius_history as history
import naberius_settings as settings
import naberius_store as store
import voice


class DemoTests(unittest.TestCase):
    def test_tour_examples_and_profile_lifetime(self):
        with tempfile.TemporaryDirectory() as directory:
            outside = Path(directory)
            keep = outside / "diagnostics.json"
            keep.write_text("untouched", encoding="utf-8")
            with (patch.multiple(store, ROOT=outside, DB_PATH=outside / "history.sqlite3"),
                  patch.object(settings, "ROOT", outside), demo.demo_profile() as folder):
                self.assertEqual({store.DB_PATH.parent, settings.ROOT, voice.CUE.parent,
                                  voice.ERROR.parent, voice.ROOT}, {folder})
                self.assertNotEqual(folder, outside)
                self.assertFalse(settings.has_key())
                self.assertEqual(json.loads(settings.read_report())["review_id"], 600)
                with closing(store.connect()) as db:
                    rows, count, _ = history.history_page(db, history.HistoryFilter())
                    self.assertEqual((count, len(rows)), (600, history.PAGE_SIZE))
                    self.assertEqual([r["verdict"] for r in rows[:6]],
                                     ["CORRECTION", "CORRECTION", "PRAISE", "CORRECTION", "CORRECTION", "NO TIP"])
                    self.assertEqual({r["category"] for r in rows[:5] if r["category"]}, set(store.CATEGORIES))
                    self.assertEqual(rows[6]["rating"], "helpful")
                    self.assertEqual(rows[7]["original_text"], "The screen went dark.\nI kept typing.")
                    results, _, _ = history.history_page(db, history.HistoryFilter(query="nineteen legions"))
                    self.assertEqual([r["id"] for r in results], [600])
                    jobs = store.recent_activity(db)
                    self.assertIn((597, "missed"), [(j["feedback_id"], j["status"]) for j in jobs])
                    self.assertIn((None, "request_failed"), [(j["feedback_id"], j["status"]) for j in jobs])
                    self.assertFalse(store.pending_reviews(db))
                store.delete_feedback_batch([598, 599, 600])
                self.assertFalse(settings.read_report())
            self.assertFalse(folder.exists())
            self.assertEqual(keep.read_text(encoding="utf-8"), "untouched")
            self.assertEqual(list(outside.iterdir()), [keep])
        with demo.demo_profile(), closing(store.connect()) as db:
            self.assertEqual(history.history_page(db, history.HistoryFilter())[1], 600)

    def test_both_periods_and_quiz_work_across_month_and_year_boundaries(self):
        for day in (datetime(2027, 1, 1, 0, 1), datetime(2028, 2, 29, 19, 24)):
            with self.subTest(day=day), demo.demo_profile(day.astimezone(timezone.utc)), closing(store.connect()) as db:
                _, daily = store.review_statistics(db)
                self.assertLessEqual(max(daily), day.date())
                for days in (7, 30):
                    recent, prior = history.periods(daily, day.date(), days)
                    self.assertTrue(prior.counts.prompts)
                    examples = history.short_corrections(db, recent)
                    self.assertEqual(len(history.practice_cards(examples)), 5)
                    self.assertIn(("carry", "carries"), [(c.before, c.after) for c in history.changes(examples)])

    def test_pair_uses_distinct_messages_in_one_turn_and_only_temporary_files(self):
        with demo.demo_profile() as folder, patch("subprocess.Popen", side_effect=AssertionError):
            viewer = Mock()
            demo.send_samples(viewer)
            viewer.read_new_reviews.assert_called_once_with()
            with closing(store.connect()) as db:
                pending = store.pending_reviews(db)
                self.assertEqual([row["id"] for row in pending], [601, 602])
                self.assertEqual([store.feedback_message(row)[0] for row in pending], ["CORRECTION", "PRAISE"])
                turns = db.execute("SELECT COUNT(DISTINCT turn_id) FROM feedback WHERE id > 600")
                self.assertEqual(turns.fetchone()[0], 1)
            self.assertEqual(json.loads(settings.read_report())["review_id"], 602)
            self.assertEqual(len(list((folder / "results").glob("*.md"))), 2)
            self.assertIn("knocked twice", (folder / "latest.md").read_text(encoding="utf-8"))
            settings.save_preferences("cli", settings.DEFAULT_MODEL, diagnostics=False)
            demo.send_samples(viewer)
            self.assertFalse(settings.read_report())
            self.assertIn("guards", voice.load_tip(603))
        self.assertFalse(folder.exists())

    def test_demo_controls_without_real_settings_or_speech(self):
        gc.collect()
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"Tk display unavailable: {exc}")
        root.withdraw()
        with (demo.demo_profile(), patch.object(tk, "Tk", return_value=root),
              patch.object(settings, "environment_source", side_effect=AssertionError),
              patch.object(settings, "save_key", side_effect=AssertionError),
              patch.object(voice, "play_feedback", side_effect=AssertionError)):
            try:
                viewer = demo.open_demo()
                self.assertIn("demo", root.title().lower())
                self.assertEqual(viewer.listing.selection(), ("600",))
                self.assertIsNone(viewer.review_event)
                if sys.platform == "win32":
                    viewer.open_settings()
                    page = viewer.settings_page
                    self.assertEqual(page.key_entry.cget("state"), "disabled")
                    page.options["cli"].invoke()
                    page.save_button.invoke()
                    self.assertEqual(settings.preferences().mode, "cli")
                    viewer.close_settings()
                with patch.object(viewer, "queue_alert") as enqueue:
                    demo.send_samples(viewer)
                    self.assertEqual([call.args[0]["id"] for call in enqueue.call_args_list], [601, 602])
                    self.assertEqual(viewer.listing.selection(), ("602",))
            finally:
                root.destroy()
                for timer in root.tk.splitlist(root.tk.call("after", "info")):
                    root.tk.call("after", "cancel", timer)
