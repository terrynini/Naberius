"""Local delivery, retries and upgrades. No model, viewer, key or network access."""

import json
import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import naberius_store as store


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.db = self.folder / "history.sqlite3"
        local = patch.multiple(store, ROOT=self.folder, DB_PATH=self.db)
        local.start()
        self.addCleanup(local.stop)
        self.record = dict(session_id="local", turn_id="1", mode="CLI",
                           original_text="It fly.", review_format="edits-v2",
                           result_file=str(self.folder / "results" / "one.md"),
                           response=json.dumps(dict(edits=[dict(original="fly", replacement="flies")],
                                                    category="grammar", tip="One bird flies, Master.")))

    def pending(self):
        with closing(store.connect()) as db:
            return [r["id"] for r in store.pending_reviews(db)]

    def test_claim_before_call_deduplicates_concurrent_hooks(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            claims = list(pool.map(store.begin_review, [self.record] * 6))
        self.assertEqual(claims.count({"duplicate": True}), 5)
        job = next(c for c in claims if "job_id" in c)
        saved = store.save_review({**self.record, **job})
        store.fail_review(job["job_id"])
        self.assertTrue(store.begin_review(self.record)["duplicate"])
        self.assertEqual(store.save_review(self.record), {**saved, "duplicate": True})
        self.assertEqual(self.pending(), [saved["id"]])

    def test_distinct_messages_in_one_turn_are_reserved_and_saved_independently(self):
        # A writer can send several messages before the active Codex turn ends.
        records = [{**self.record, "original_text": text} for text in
                   ("It fly.", "It fly. Again.", "It fly. again.", "It fly. Again. ")]
        with ThreadPoolExecutor(max_workers=4) as pool:
            claims = list(pool.map(store.begin_review, records))
        self.assertEqual(len({claim["job_id"] for claim in claims}), len(records))
        for entry in records:
            self.assertEqual(store.begin_review(entry), {"duplicate": True})
        with closing(store.connect()) as db:
            self.assertNotIn("It fly.", "".join(db.iterdump()))
        with self.assertRaises(ValueError):
            store.save_review({**records[1], **claims[0]})
        for entry, claim in reversed(list(zip(records, claims))):
            result = store.save_review({**entry, **claim})
            self.assertEqual(store.begin_review(entry), {"duplicate": True})
            self.assertEqual(store.save_review(entry), {**result, "duplicate": True})
        with closing(store.connect()) as db:
            self.assertEqual([r["original_text"] for r in store.pending_reviews(db)],
                             [entry["original_text"] for entry in reversed(records)])

    def test_old_turn_only_reservation_can_finish_without_blocking_a_followup(self):
        claim = store.begin_review({"session_id": "local", "turn_id": "1"})
        followup = {**self.record, "original_text": "It fly. Follow up!"}
        other = store.begin_review(followup)
        self.assertNotEqual(claim["job_id"], other["job_id"])
        store.save_review({**self.record, **claim})
        store.save_review({**followup, **other})
        self.assertEqual(len(self.pending()), 2)

    def test_simultaneous_writes_are_atomic_and_session_specific(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            answers = list(pool.map(store.save_review, [self.record] * 4))
        self.assertEqual(len({r["id"] for r in answers}), 1)
        self.assertEqual(sum("duplicate" in r for r in answers), 3)
        store.save_review({**self.record, "session_id": "other"})
        for turn in (None, "", "  ", ""):
            store.save_review({**self.record, "turn_id": turn})
        self.assertEqual(len(self.pending()), 6)

    def test_failed_review_can_be_retried_without_storing_writing(self):
        first = store.begin_review(self.record)
        store.fail_review(first["job_id"])
        second = store.begin_review(self.record)
        self.assertNotEqual(first["job_id"], second["job_id"])
        with self.assertRaises(ValueError):
            store.save_review({**self.record, **first})
        with closing(store.connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM feedback").fetchone()[0], 0)
            self.assertNotIn("It fly.", "".join(db.iterdump()))
        store.save_review({**self.record, **second})
        self.assertEqual(len(self.pending()), 1)

    def test_registration_expires_and_old_delivery_is_silent(self):
        with patch.object(store.time, "time", return_value=1000):
            first = store.begin_review(self.record)
        with patch.object(store.time, "time", return_value=1001 + store.JOB_TIMEOUT):
            retry = store.begin_review(self.record)
        self.assertNotEqual(first["job_id"], retry["job_id"])
        store.save_review({**self.record, **retry})
        with patch.object(store.time, "time", return_value=9_000_000_000):
            self.assertFalse(self.pending())
        with closing(store.connect()) as db:
            self.assertEqual(store.review_statistics(db)[0].prompts, 1)

    def test_order_states_and_deletion(self):
        ids = [store.save_review({**self.record, "turn_id": str(i)})["id"] for i in range(4)]
        self.assertEqual(self.pending(), ids)
        with closing(store.connect()) as db:
            self.assertEqual([r["id"] for r in store.pending_reviews(db, ids[1])], ids[2:])
        store.mark_delivery(ids[0], "speaking")
        store.mark_delivery(ids[0], "completed")
        store.mark_delivery(ids[0], "dismissed")
        store.mark_delivery(ids[1], "muted")
        store.delete_feedback(ids[2])
        self.assertEqual(self.pending(), ids[3:])
        with closing(store.connect()) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT state FROM review_jobs ORDER BY id")],
                             ["completed", "muted", "pending"])

    def test_recent_activity_exposes_only_outcomes_and_times_then_expires(self):
        self.record["turn_id"] = "private-id"
        saved = store.save_review(self.record)
        failed = store.begin_review({"turn_id": "other"})
        store.fail_review(failed["job_id"], "request_failed")
        store.begin_review({"turn_id": "never-finished"})
        with closing(store.connect()) as db:
            activity = store.recent_activity(db)
            self.assertEqual([r["status"] for r in activity], ["reviewing", "request_failed", "pending"])
            self.assertEqual(set(activity[0].keys()), {"id", "feedback_id", "status", "started_at"})
            self.assertEqual(activity[-1]["feedback_id"], saved["id"])
            with patch.object(store.time, "time", return_value=activity[0]["started_at"] + 310):
                self.assertEqual([r["status"] for r in store.recent_activity(db)],
                                 ["timed_out", "request_failed", "missed"])
            with patch.object(store.time, "time", return_value=activity[0]["started_at"] + 86405):
                self.assertFalse(store.recent_activity(db))
                store.begin_review({"turn_id": "next"})
            self.assertEqual(db.execute("SELECT count(*) FROM review_jobs").fetchone()[0], 2)

    def test_archives_are_escaped_and_latest_follows_save_order(self):
        record = {**self.record, "original_text": "</pre>& It fly.", "write_archive": True}
        store.save_review(record)
        archive = Path(record["result_file"])
        latest = self.folder / "latest.md"
        self.assertEqual(latest.read_bytes(), archive.read_bytes())
        self.assertIn("&lt;/pre&gt;&amp; It fly.", archive.read_text(encoding="utf-8"))
        self.assertTrue(store.save_review(record)["duplicate"])
        other = archive.with_name("two.md")
        saved = store.save_review({**record, "result_file": str(other), "turn_id": "2", "mode": "API"})
        self.assertEqual(other.read_bytes(), latest.read_bytes())
        store.delete_feedback(saved["id"])
        self.assertEqual(latest.read_bytes(), archive.read_bytes())

    def test_unwritable_latest_still_delivers_without_partial_files(self):
        target = self.folder / "latest.md"
        target.write_bytes(b"previous")
        original_write = store._atomic_write

        def locked(path, data):
            if path == target:
                raise PermissionError()
            original_write(path, data)

        with patch.object(store, "_atomic_write", side_effect=locked):
            result = store.save_review({**self.record, "write_archive": True})
        self.assertTrue(result["archive_failed"])
        self.assertFalse(Path(self.record["result_file"]).exists())
        self.assertEqual(target.read_bytes(), b"previous")
        self.assertEqual(self.pending(), [result["id"]])

    def test_upgrade_keeps_history_categories_and_ids_without_notifications(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("""CREATE TABLE feedback(id INTEGER PRIMARY KEY, created_utc, session_id, turn_id,
                          mode, original_text, feedback, suggestion, tip, category, result_file)""")
            db.execute("""INSERT INTO feedback VALUES(57, '2025-03-01', 'local', '1', 'API', 'It fly.',
                          'unmodified', 'It flies.', 'Careful. It flies.', 'grammar', '57.md')""")
        self.assertFalse(self.pending())
        self.assertTrue(store.begin_review(self.record)["duplicate"])
        self.assertIn("job_id", store.begin_review({**self.record, "original_text": "Another follow-up."}))
        with closing(store.connect()) as db:
            self.assertEqual(db.total_changes, 0)
            self.assertEqual(tuple(db.execute("SELECT id, feedback, category, verdict FROM feedback").fetchone()),
                             (57, "unmodified", "grammar", "CORRECTION"))
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], store.SCHEMA_VERSION)

    def test_newer_history_is_left_alone(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("PRAGMA user_version = 999")
        with self.assertRaisesRegex(sqlite3.DatabaseError, "newer version"):
            store.connect()
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 999)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0], 0)
