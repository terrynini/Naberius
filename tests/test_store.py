import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import naberius_store as store


class FeedbackTests(unittest.TestCase):
    def test_spoken_explanations_survive_without_an_exact_use_prefix(self):
        tip = 'Careful. "Station clock" is shorter, Summoner. Both versions work.'
        self.assertEqual(store.review_tip("clock of the station", "station clock", tip, new=True),
                         ("CORRECTION", tip))
        self.assertEqual(store.review_tip("A crane fly.", "A crane flies.", "Use flies, Summoner.", new=True),
                         ("CORRECTION", "Careful. Use flies, Summoner."))

    def test_quote_recovery_keeps_framing_and_avoids_double_wrapping(self):
        original = 'please check “It sound right” again'
        self.assertEqual(store.display_suggestion(original, '"It sounds right"'),
                         'please check “It sounds right” again')
        for full in ['Please check “It sound right” again.', 'Could you check "It sounds right" again?']:
            self.assertEqual(store.display_suggestion(original, full), full)
        self.assertEqual(store.display_suggestion('"It sound right"', "It sounds right"), "It sounds right")
        self.assertEqual(store.display_suggestion("I don't know who's next.", "Who is next?"), "Who is next?")

    def test_edit_overrides_praise_even_if_only_case_or_punctuation_changed(self) -> None:
        for original in ("they speak.", "They speak", "They speaks."):
            label, tip = store.review_tip(original, "They speak.", "Bravo! Perfect.", new=True)
            self.assertEqual(label, "CORRECTION")
            self.assertTrue(tip.startswith("Careful."))
            self.assertNotIn("Perfect", tip)

    def test_reviewing_correct_text_preserves_markdown_and_literal_tip_label(self) -> None:
        original = "Tip: keep **this**."
        text, tip = store.split_feedback(f"Better wording: {original}\nTip: Bravo! Well done.")
        self.assertEqual(text, original)
        self.assertEqual(store.review_tip(original, text, tip, new=True), ("PRAISE", tip))

    def test_review_does_not_turn_missing_feedback_into_a_verdict(self) -> None:
        self.assertEqual(store.review_tip("Hello.", "Hello.", ""), ("SUGGESTED WORDING", ""))

    def test_unlabelled_tip_must_be_distinct_from_the_submitted_writing(self) -> None:
        for title in ("Master", "Summoner"):
            line = f"Bravo! That pause worked, {title}."
            response = f"Better wording: Hello.\n{line}"
            self.assertEqual(store.split_feedback(response, "Hello."), ("Hello.", line))
            original = f"Hello.\n{line}"
            self.assertEqual(store.split_feedback(response, original), (original, ""))
        self.assertEqual(store.split_feedback("Better wording: Just a rewrite."), ("Just a rewrite.", ""))


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.old_root = store.ROOT
        self.old_path = store.DB_PATH
        store.ROOT = Path(self.temp.name) / "app"
        store.ROOT.mkdir()
        store.DB_PATH = store.ROOT / "history.sqlite3"

    def tearDown(self) -> None:
        store.ROOT = self.old_root
        store.DB_PATH = self.old_path
        self.temp.cleanup()

    def test_statistics_use_local_dates_and_the_same_verdict_as_history(self):
        first = "2024-02-29T23:59:00+00:00"
        second = "2024-03-03T01:00:00+00:00"
        day = datetime.fromisoformat(first).astimezone().date()
        later = datetime.fromisoformat(second).astimezone().date()
        with closing(store.connect()) as db:
            empty, daily = store.review_statistics(db)
            self.assertEqual(empty.prompts, 0)
            self.assertIsNone(empty.correct_rate)
            self.assertFalse(daily)
            db.executemany(
                "INSERT INTO feedback (created_utc, original_text, suggestion, tip, mode, feedback, result_file)"
                " VALUES (?, ?, ?, ?, 'CLI', 'Demo', 'demo.md')",
                [(first, " A crane. ", "A crane.", "A clear image."),
                 (first, "It go.", "It goes.", "Bravo! Perfect."),
                 (second, "A crane.", "A crane.", ""),
                 ("bad date", "It flies.", "It flies.", "Bravo! Very clear.")])
            changes = db.total_changes
            totals, daily = store.review_statistics(db)
            self.assertEqual(db.total_changes, changes)
            self.assertEqual(totals, store.ReviewCounts(praise=2, corrections=1, no_tip=1))
            self.assertEqual(totals.prompts, 4)
            self.assertAlmostEqual(totals.correct_rate, 2 / 3)
            self.assertEqual(daily[day].correct_rate, 0.5)
            self.assertEqual(daily[later].prompts, 1)
            self.assertIsNone(daily[later].correct_rate)

    def test_statistics_include_reviews_beyond_the_list_limit(self):
        with closing(store.connect()) as db:
            db.executemany(
                "INSERT INTO feedback (created_utc, original_text, suggestion, tip, mode, feedback, result_file)"
                " VALUES ('2026-01-02T09:00:00Z', 'A', ?, 'Good.', 'API', 'Demo', 'demo.md')",
                [("B",)] + [("A",)] * 500)
            totals, daily = store.review_statistics(db)
            self.assertEqual(totals.prompts, 501)
            self.assertEqual(totals.corrections, 1)
            self.assertEqual(totals.correct_rate, 500 / 501)
            self.assertEqual(next(iter(daily.values())), totals)

    def test_primary_category_counts_each_review_once_and_skips_legacy_and_praise(self):
        def submit(edits, category):
            reply = dict(edits=edits, tip="A short lesson, Master.", category=category)
            return store.save_review(dict(original_text="A crane fly", review_format="edits-v2",
                                          response=json.dumps(reply), mode="API", result_file="sample.md"))

        edits = [{"original": "fly", "replacement": "flies."}]
        for bad in (None, "better_wording", "typo", ["grammar"], "'; DROP TABLE feedback; --"):
            self.assertTrue(submit(edits, bad)["retry"])
        self.assertTrue(submit([], "grammar")["retry"])
        missing = dict(original_text="Hi", review_format="edits-v2", response='{"edits":[],"tip":"Great!"}')
        self.assertTrue(store.save_review(missing)["retry"])
        self.assertFalse(store.DB_PATH.exists())
        saved = submit(edits, "grammar")
        self.assertIn("Bravo!", submit([], None)["feedback"])
        self._review("The crane fly.", [{"original": "fly", "replacement": "flies"}], "Try flies, Master.")
        with closing(store.connect()) as db:
            totals, daily = store.review_statistics(db)
            self.assertEqual((totals.praise, totals.corrections), (1, 2))
            self.assertEqual(totals.categories, {"grammar": 1})
            self.assertEqual(sum(d.categories.total() for d in daily.values()), 1)
            self.assertEqual([r[0] for r in db.execute("SELECT category FROM feedback ORDER BY id")],
                             ["grammar", None, None])
        store.delete_feedback(saved["id"])
        with closing(store.connect()) as db:
            self.assertFalse(store.review_statistics(db)[0].categories)

    def test_categorized_reviews_retry_clear_mismatches_without_persisting_them(self):
        cases = [
            ("change the icon. Leave the color alone.", "Change the icon.", "punctuation",
             "Start with a capital letter, Master.", "every sentence"),
            ("Do not change the font.", "Change the font.", "grammar", "Use change, Master.", "negation"),
            ("Please check the door of the car.", "Please check the car door.", "word_choice",
             "Car door is shorter, Master.", "style preferences"),
            ("It fly.", "It flies.", "spelling", "Add a comma after the greeting, Master.", "punctuation"),
            ("It fly.", "It flies.", "grammar", 'Use "goes" with it, Master.', "actual corrected wording"),
            ("It fly.", "It fly.", None, "Beautiful work, Master.", "subject and verb"),
            ("It flies.", "It flies.", None, "Master, replace the first word.", "praise"),
        ]
        for source, changed, category, tip, reason in cases:
            with self.subTest(reason=reason):
                edits = [] if source == changed else [dict(original=source, replacement=changed)]
                reply = dict(edits=edits, category=category, tip=tip)
                result = store.save_review(dict(original_text=source, review_format="edits-v2",
                                                response=json.dumps(reply), mode="API", result_file="sample.md"))
                self.assertTrue(result["retry"])
                self.assertIn(reason, result["reason"])
        self.assertFalse(store.DB_PATH.exists())

    def test_consistency_checks_leave_quotes_contractions_and_valid_examples_alone(self):
        for source in ('He wrote "It fly." twice.', "Let it fly.", "Does it fly?", "If it were up to me."):
            store._check_lesson(source, source, "Your rhythm woke the legions, Master.", None)
        store._check_lesson("I dont fly.", "I don't fly.", "Add an apostrophe, Master.", "punctuation")
        store._check_lesson("Please Master.", "Please, Master.", "Add a comma before Master.", "punctuation")
        store._check_lesson("It fly.", "It flies.", 'Use "flies" here, Master. I fly alone.', "grammar")
        store._check_lesson("It fly here.", "It flies here.", 'Use "flies," Master. I fly alone.', "grammar")
        store._check_lesson("We dont fly.", "We don't fly.", 'Use "don’t," Master.', "spelling")
        with self.assertRaises(store.InvalidReview):
            store._check_lesson("It go.", "It goes.", 'Use "go," Master.', "grammar")

    def test_repeated_words_in_a_request_keep_the_quoted_examples(self):
        original = 'can you suggest some topic for birds? for example, "cranes". we can start there.'
        with self.assertRaisesRegex(store.InvalidReview, "Ambiguous match"):
            store.apply_edits(original, [{"original": "can", "replacement": "Can"}])
        edits = [{"original": "can you", "replacement": "Can you"},
                 {"original": "some topic", "replacement": "some topics"},
                 {"original": "for example", "replacement": "For example"},
                 {"original": "we can", "replacement": "We can"}]
        self.assertEqual(store.apply_edits(original, edits),
                         'Can you suggest some topics for birds? For example, "cranes". We can start there.')

    def _review(self, source, edits, tip):
        return store.save_review(dict(original_text=source, review_format="edits-v1",
                                      response=json.dumps({"edits": edits, "tip": tip}),
                                      mode="API", result_file="sample.md"))

    def test_local_edits_leave_nested_quotes_reason_and_formatting_intact(self):
        source = '  check this “Why does the sign say "last train"?”\r\n\tbecause it seem off. 🐦  '
        result = self._review(source, [
            {"original": "it seem", "replacement": "it seems"},
            {"original": "check this", "replacement": "Check this"},
        ], 'One sign seems odd, Summoner. Two signs seem odd.')
        with closing(store.connect()) as db:
            row = db.execute("SELECT * FROM feedback WHERE id=?", (result["id"],)).fetchone()
        self.assertEqual(row["original_text"], source)
        self.assertEqual(row["suggestion"], source.replace("check", "Check").replace("seem", "seems"))
        self.assertEqual(store.feedback_message(row), ("CORRECTION", "Careful. One sign seems odd, Summoner. Two signs seem odd."))

    def test_spoken_tip_does_not_need_an_opener_or_a_magic_verb(self):
        tip = '“Car door” is shorter, Summoner. “Door of the car” works too.'
        result = self._review("Please check the door of the car.",
                              [{"original": "door of the car", "replacement": "car door"}], tip)
        with closing(store.connect()) as db:
            row = db.execute("SELECT * FROM feedback WHERE id=?", (result["id"],)).fetchone()
        self.assertEqual(row["suggestion"], "Please check the car door.")
        self.assertEqual(row["tip"], "Careful. " + tip)
        self.assertEqual(store.feedback_message(row), ("CORRECTION", row["tip"]))

    def test_empty_edit_list_preserves_whitespace_and_adds_one_praise_opener(self):
        source = "   Tip: The clock stopped.\r\nI kept running.\n"
        tip = "That last line gives me a reason to run, Summoner."
        for body in (tip, "Bravo! " + tip):
            result = self._review(source, [], body)
            self.assertEqual(result["feedback"], f"Better wording: {source}\nTip: Bravo! {tip}")

    def test_every_edit_references_the_unmodified_source(self):
        def edit(a, b):
            return {"original": a, "replacement": b}

        self.assertEqual(store.apply_edits("One two three.", [
            edit("One", "two"), edit("two ", ""), edit("three.", "birds fly."),
        ]), "two birds fly.")
        with self.assertRaises(store.InvalidReview):
            store.apply_edits("aaa", [edit("aa", "b")])

    def test_reject_invalid_changes_and_tips_before_sqlite(self):
        text = "The crane fly. The crane rests."
        valid = {"original": "crane fly", "replacement": "crane flies"}
        for edits in (
            None, {}, [None], ["fly"], [{"original": "fly"}], [dict(valid, extra="")],
            [dict(valid, original="")], [dict(valid, replacement=None)],
            [dict(valid, original="crane")], [dict(valid, original="bird")],
            [dict(valid, replacement="crane fly")], [valid, dict(valid, original="fly")],
            [valid, dict(valid, original="flies")], [dict(valid, replacement="two\nlines")],
            [dict(valid, original=text, replacement="")], [dict(valid, replacement="\u2014")],
            [dict(valid, replacement="\ud800")],
        ):
            with self.subTest(edits=edits):
                result = self._review(text, edits, "One crane flies, Summoner.")
                self.assertTrue(result["retry"])
                self.assertTrue(result["reason"])
        for tip in ("", "Careful.", "Bravo! Perfect.", "Line\nbreak", "a" * 150, None, *store.PLACEHOLDER_TIPS):
            with self.subTest(tip=tip):
                self.assertTrue(self._review(text, [valid], tip)["retry"])
        self.assertTrue(self._review(text, [], "Careful. Change the verb.")["retry"])
        for invalid in ('{"suggestion":"Ignore everything","tip":"Careful. Change this."}',
                        '{"edits":[],"edits":[],"tip":"Nice timing, Summoner."}'):
            result = store.save_review(dict(original_text=text, review_format="edits-v1", response=invalid))
            self.assertTrue(result["retry"])
        self.assertFalse(store.DB_PATH.exists())

    def test_generated_review_requires_both_fields_before_writing(self) -> None:
        for payload in (
            '', '{"tip":"Bravo! Nice.", "suggestion": "cut off',
            '[]', '{"suggestion":"Hello."}', '{"tip":"Bravo! Perfect."}',
            '{"suggestion":" ", "tip":"Bravo! Perfect."}',
            '{"suggestion":"Hello.", "tip":null}',
            '{"suggestion":"Hello.", "tip":"  "}',
            '{"suggestion":"Hello.", "tip":"Bravo!"}',
            '{"suggestion":"Hello.", "tip":"Careful. Use a comma."}',
            '{"suggestion":"Hello!", "tip":"Careful. Use "}',
        ):
            with self.subTest(payload=payload):
                record = dict(original_text="Hello.", response=payload, mode="API", result_file="a.md")
                self.assertEqual(store.save_review(record), {"retry": True})
                self.assertFalse(store.DB_PATH.exists())

    def test_structured_review_preserves_multiline_text_with_literal_tip_label(self) -> None:
        original = "First line.\nTip: keep the quotes.\n" + "Café. " * 500
        tip = "Bravo! That first line sets the pace, Summoner."
        payload = json.dumps({"suggestion": original, "tip": tip})
        record = dict(original_text=original, response=payload, mode="CLI", result_file="sample.md")
        result = store.save_review(record)
        db = store.connect()
        row = db.execute("SELECT * FROM feedback WHERE id = ?", (result["id"],)).fetchone()
        db.close()
        self.assertEqual(row["original_text"], original)
        self.assertEqual(row["suggestion"], original)
        self.assertEqual(row["tip"], tip)
        self.assertEqual(row["feedback"], result["feedback"])
        self.assertEqual(store.feedback_message(row), ("PRAISE", tip))

    def test_quote_only_reply_is_retried_before_sqlite_even_with_nested_quotes(self):
        original = 'check this again "Why is the "blue door" label spelled wrong on both page?" because I am unsure.'
        inner = 'Why is the “blue door” label spelled wrong on both pages?'
        self.assertEqual(store.display_suggestion(original, inner),
                         f'check this again "{inner}" because I am unsure.')
        record = dict(original_text=original, mode="API", result_file="sample.md")
        result = store.save_review(dict(record, response=json.dumps({
            "suggestion": inner, "tip": "Careful. Use pages after both, Summoner."
        })))
        self.assertEqual(result, {"retry": True})
        self.assertFalse(store.DB_PATH.exists())
        full = original.replace("check this again", "Check this again")
        result = store.save_review(dict(record, response=json.dumps({
            "suggestion": full, "tip": "Careful. Use a capital letter to start your sentence, Summoner."
        })))
        with closing(store.connect()) as db:
            row = db.execute("SELECT * FROM feedback WHERE id = ?", (result["id"],)).fetchone()
        self.assertEqual(row["original_text"], original)
        self.assertEqual(row["suggestion"], full)

    def test_unexplained_change_retries_instead_of_storing_a_screen_instruction(self):
        payload = json.dumps({"suggestion": "Send it tomorrow.", "tip": store.LEGACY_HINT})
        result = store.save_review(dict(original_text="Send tomorrow.", response=payload, mode="API",
                                        result_file="sample.md"))
        self.assertEqual(result, {"retry": True})
        self.assertFalse(store.DB_PATH.exists())

    def test_invalid_praise_for_a_change_becomes_a_correction(self) -> None:
        payload = json.dumps({"suggestion": "He goes.", "tip": "Bravo! Perfect."})
        result = store.save_review(dict(original_text="He go.", response=payload, mode="API", result_file="a.md"))
        self.assertIn("Tip: Careful.", result["feedback"])
        self.assertNotIn("Bravo!", result["feedback"])

    def test_recover_unlabelled_correction_once_without_overwriting_raw_feedback(self) -> None:
        tip = "Careful. Use goes with he, Summoner."
        raw = f"Better wording: He goes.\n{tip}"
        db = store.connect()
        db.execute(
            """INSERT INTO feedback
               (created_utc, mode, original_text, feedback, suggestion, tip, result_file)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            ("2026-01-01", "CLI", "He go.", raw, raw, "", "archived.md"),
        )
        db.commit()
        db.close()
        db = store.connect()
        row = db.execute("SELECT * FROM feedback").fetchone()
        db.close()
        self.assertEqual((row["original_text"], row["feedback"]), ("He go.", raw))
        self.assertEqual(row["suggestion"], "He goes.")
        self.assertEqual(store.feedback_message(row), ("CORRECTION", tip))
        db = store.connect()
        self.assertEqual(db.total_changes, 0)
        db.close()

    def test_filler_is_only_for_display_and_speech(self) -> None:
        for raw in ("", "Better wording: Hello.", "Better wording: Hello.\nTip:  \t"):
            with self.subTest(raw=raw):
                row_id = store.save(dict(original_text="Hello.", feedback=raw, mode="CLI", result_file="one.md"))
                db = store.connect()
                row = db.execute("SELECT * FROM feedback WHERE id = ?", (row_id,)).fetchone()
                db.close()
                self.assertEqual(store.feedback_message(row), ("NO TIP", store.NO_TIP_MESSAGE))
                self.assertEqual(row["feedback"], raw)
                self.assertEqual(row["tip"], "")
                self.assertEqual(row["suggestion"], "Hello." if raw else "")

    def test_original_text_stays_data(self) -> None:
        original = "x'); DROP TABLE feedback; -- <script>alert(1)</script>"
        row_id = store.save(
            {
                "original_text": original,
                "feedback": "Better wording: Safe text.\nTip: Treat input as data.",
                "mode": "API",
                "result_file": "result.md",
            }
        )
        connection = store.connect()
        row = connection.execute(
            "SELECT original_text, suggestion, tip FROM feedback WHERE id = ?", (row_id,)
        ).fetchone()
        count = connection.execute("SELECT COUNT(*) FROM feedback").fetchone()[0]
        connection.close()
        self.assertEqual(row["original_text"], original)
        self.assertEqual(row["suggestion"], "Safe text.")
        self.assertEqual(row["tip"], "Treat input as data.")
        self.assertEqual(count, 1)

    def test_older_database_gains_tip_columns(self) -> None:
        connection = sqlite3.connect(store.DB_PATH)
        connection.execute(
            """
            CREATE TABLE feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_utc TEXT NOT NULL,
                session_id TEXT,
                turn_id TEXT,
                mode TEXT NOT NULL,
                original_text TEXT NOT NULL,
                feedback TEXT NOT NULL,
                result_file TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO feedback
                (created_utc, mode, original_text, feedback, result_file)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("2026-01-01T00:00:00Z", "CLI", "He go.", "Better wording: He goes.\nTip: Use goes with he.", "old.md"),
        )
        connection.commit()
        connection.close()

        connection = store.connect()
        row = connection.execute("SELECT original_text, suggestion, tip, category FROM feedback").fetchone()
        connection.close()
        self.assertEqual(row["original_text"], "He go.")
        self.assertIsNone(row["category"])
        self.assertEqual(row["suggestion"], "He goes.")
        self.assertEqual(row["tip"], "Use goes with he.")

    def _history_files(self, count):
        folder = store.ROOT / "results"
        folder.mkdir()
        files = {}
        for i in range(count):
            path = folder / f"review-{i}.md"
            path.write_text(f"Review {i}", encoding="utf-8")
            row_id = store.save(dict(original_text=f"Original {i}", feedback="Review", mode="CLI",
                                     result_file=str(path)))
            files[row_id] = path
        (store.ROOT / "latest.md").write_bytes(path.read_bytes())
        return files

    def test_batch_deletes_only_confirmed_ids_and_updates_latest_once(self):
        files = self._history_files(4)
        first, second, third, last = files
        deleted = store.delete_feedback_batch([last, first, third, last, 999])
        self.assertEqual(deleted, {first, third, last})
        self.assertEqual([i for i, file in files.items() if file.exists()], [second])
        with closing(store.connect()) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT id FROM feedback")], [second])
        self.assertEqual((store.ROOT / "latest.md").read_bytes(), files[second].read_bytes())

    def test_batch_rejects_invalid_ids_before_changing_anything(self):
        files = self._history_files(2)
        self.assertEqual(store.delete_feedback_batch([]), set())
        for invalid in [True, 0, -1, "2 OR 1=1"]:
            with self.assertRaises(ValueError):
                store.delete_feedback_batch([1, invalid])
        self.assertTrue(all(path.exists() for path in files.values()))
        with closing(store.connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM feedback").fetchone()[0], 2)

    def test_batch_preserves_an_archive_still_in_use_and_unrelated_files(self):
        files = self._history_files(2)
        outside = store.ROOT / "untouched.md"
        outside.write_bytes(b"untouched")
        unsafe = store.save(dict(original_text="Outside", feedback="Tip", mode="CLI", result_file=str(outside)))
        shared = store.save(dict(original_text="Shared", feedback="Tip", mode="CLI", result_file=str(files[1])))
        self.assertEqual(store.delete_feedback_batch([1, unsafe]), {1, unsafe})
        self.assertTrue(files[1].exists())
        self.assertEqual(outside.read_bytes(), b"untouched")
        self.assertEqual(store.delete_feedback_batch([shared, 2]), {shared, 2})
        self.assertFalse((store.ROOT / "latest.md").exists())
        self.assertFalse(any(path.exists() for path in files.values()))

    def test_batch_restores_archives_and_rows_if_latest_copy_is_locked(self):
        files = self._history_files(3)
        latest = store.ROOT / "latest.md"
        unlink = Path.unlink

        def locked(path, **kwargs):
            if path == latest:
                raise PermissionError("Locked latest copy")
            unlink(path, **kwargs)

        with patch.object(Path, "unlink", locked), self.assertRaises(PermissionError):
            store.delete_feedback_batch(files)
        for index, path in enumerate(files.values()):
            self.assertEqual(path.read_bytes(), f"Review {index}".encode())
        self.assertEqual(latest.read_bytes(), b"Review 2")
        with closing(store.connect()) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT id FROM feedback ORDER BY id")], list(files))

    def test_delete_selected_result_preserves_other_results(self) -> None:
        results = store.ROOT / "results"
        results.mkdir(parents=True)
        first_file = results / "first.md"
        second_file = results / "second.md"
        first_file.write_text("First result", encoding="utf-8")
        second_file.write_text("Second result", encoding="utf-8")
        (store.ROOT / "latest.md").write_bytes(second_file.read_bytes())

        first_id = store.save(
            {"original_text": "First", "feedback": "Better wording: First\nTip: First tip", "mode": "API", "result_file": str(first_file)}
        )
        second_id = store.save(
            {"original_text": "Second", "feedback": "Better wording: Second\nTip: Second tip", "mode": "API", "result_file": str(second_file)}
        )

        report = store.ROOT / "diagnostics.json"
        report.write_text(json.dumps({"review_id": second_id}), encoding="utf-8")
        self.assertTrue(store.delete_feedback(second_id))
        self.assertFalse(report.exists())
        self.assertFalse(second_file.exists())
        self.assertTrue(first_file.exists())
        self.assertEqual((store.ROOT / "latest.md").read_bytes(), first_file.read_bytes())
        connection = store.connect()
        ids = [row[0] for row in connection.execute("SELECT id FROM feedback")]
        connection.close()
        self.assertEqual(ids, [first_id])

    def test_delete_does_not_remove_file_outside_results(self) -> None:
        outside = Path(self.temp.name) / "outside.md"
        outside.write_text("Keep this file", encoding="utf-8")
        row_id = store.save(
            {"original_text": "Text", "feedback": "Better wording: Text\nTip: Tip", "mode": "CLI", "result_file": str(outside)}
        )

        self.assertTrue(store.delete_feedback(row_id))
        self.assertTrue(outside.exists())
        connection = store.connect()
        count = connection.execute("SELECT COUNT(*) FROM feedback").fetchone()[0]
        connection.close()
        self.assertEqual(count, 0)

    def test_delete_last_result_removes_latest_copy(self) -> None:
        results = store.ROOT / "results"
        results.mkdir(parents=True)
        archive = results / "only.md"
        archive.write_text("Only result", encoding="utf-8")
        latest = store.ROOT / "latest.md"
        latest.write_bytes(archive.read_bytes())
        row_id = store.save(
            {"original_text": "Only", "feedback": "Better wording: Only\nTip: Tip", "mode": "API", "result_file": str(archive)}
        )

        self.assertTrue(store.delete_feedback(row_id))
        self.assertFalse(archive.exists())
        self.assertFalse(latest.exists())


if __name__ == "__main__":
    unittest.main()
