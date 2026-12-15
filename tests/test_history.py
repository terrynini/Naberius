"""Query behavior and exact word differences against synthetic local data."""

import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import naberius_history as history
import naberius_store as store


class DifferenceTests(unittest.TestCase):
    def test_unchanged_text_never_runs_a_matcher(self):
        text = "  A long line. " * 20_000
        with patch.object(history.difflib, "SequenceMatcher") as matcher:
            self.assertEqual(list(history.diff_parts(text, text)), [(text, text, False)])
            matcher.assert_not_called()

    def test_diffs_keep_every_character_and_trim_repeated_edges(self):
        common = "\t\n" + "crane " * 2000
        old = common + "fly." + common
        new = common + "flies." + common
        parts = list(history.diff_parts(old, new))
        self.assertEqual([p for p in parts if p[2]], [("fly.", "flies.", True)])
        for original, changed in ((old, new), ("", "New"), ("A ", ""), ("A", " A"),
                                  ("A\nB\n", "A\r\nB\n"), ("一只鸟", "一隻鳥"), ("I sing", "I will sing")):
            parts = list(history.diff_parts(original, changed))
            self.assertEqual("".join(p[0] for p in parts), original)
            self.assertEqual("".join(p[1] for p in parts), changed)

    def test_very_large_repetitive_edits_have_a_bounded_fallback(self):
        a, b = "a " * 15000, "b " * 15000
        with patch.object(history.difflib, "SequenceMatcher") as match:
            parts = list(history.diff_parts(a, b))
            self.assertEqual("".join(p[0] for p in parts), a)
            self.assertEqual("".join(p[1] for p in parts), b)
            match.assert_not_called()


class HistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        paths = patch.multiple(store, ROOT=folder, DB_PATH=folder / "history.sqlite3")
        paths.start()
        self.addCleanup(paths.stop)
        self.db = store.connect()
        self.addCleanup(self.db.close)

    @staticmethod
    def save(original="It fly.", changed="It flies.", tip="Careful. One crane flies.", category="grammar"):
        return store.save(dict(original_text=original, mode="CLI", result_file="sample.md",
                               feedback="Archived"), parsed=(changed, tip), category=category)

    def ids(self, **kwargs):
        rows, total, _ = history.history_page(self.db, history.HistoryFilter(**kwargs))
        self.assertEqual(len(rows), total)
        return [row["id"] for row in rows]

    def test_case_insensitive_literal_search_and_paging_with_original_row_ids(self):
        row_id = self.save("I'm 50% sure_1. 一", "The rephrasing.", "Careful. Speak plainly, Master.")
        self.db.executemany(
            """INSERT INTO feedback(original_text, created_utc, mode, feedback, result_file, verdict)
               VALUES (?, '2025-10-12', 'CLI', 'ok', 'test.md', 'PRAISE')""",
            [(str(i),) for i in range(500)],
        )
        self.db.commit()
        rows, count, page = history.history_page(self.db, history.HistoryFilter(), 0)
        self.assertEqual((len(rows), count, page), (500, 501, 0))
        rows, count, page = history.history_page(self.db, history.HistoryFilter(), 50)
        self.assertEqual(([r["id"] for r in rows], count, page), ([row_id], 501, 1))
        for term in ("I'm", "50%", "_", "一", "REPHRASING", "plainly", "#1"):
            self.assertEqual(self.ids(query=term), [row_id])
        for term in ("#9999999999999999999", "%like", "' OR 1=1 --"):
            self.assertEqual(self.ids(query=term), [])
        store.delete_feedback(row_id)
        self.assertEqual(history.history_page(self.db, history.HistoryFilter(), 1)[2], 0)

    def test_date_category_verdict_and_id_intersect_on_local_calendar_day(self):
        a = self.save()
        b = self.save(category="spelling")
        stamp = "2024-02-29T23:58:11+00:00"
        day = datetime.fromisoformat(stamp).astimezone().date()
        self.db.execute("UPDATE feedback SET created_utc = ?", (stamp,))
        self.db.commit()
        self.assertEqual(self.ids(category="grammar", start=day, end=day), [a])
        self.assertEqual(self.ids(verdict="CORRECTION", start=day, end=day), [b, a])
        self.assertFalse(self.ids(start=day + timedelta(days=1)))
        self.assertFalse(self.ids(end=day - timedelta(days=1)))
        self.assertFalse(self.ids(category="grammar", query=f"#{b}"))
        with self.assertRaises(ValueError):
            history.HistoryFilter(start=day, end=day - timedelta(days=1))

    def test_dispute_and_override_are_reversible_without_editing_source_or_model_labels(self):
        a, b = self.save(), self.save("I sing.", "I sing.", "Bravo! Sing on.", None)
        source = "SELECT id, original_text, suggestion, feedback, tip, verdict, category FROM feedback"
        before = [tuple(row) for row in self.db.execute(source)]
        self.assertFalse(store.set_category(b, "spelling"))
        self.assertTrue(store.set_category(a, "spelling"))
        rows, _, _ = history.history_page(self.db, history.HistoryFilter(query=f"#{a}"))
        self.assertEqual(rows[0]["category"], "spelling")
        store.set_rating(a, "helpful")
        self.assertEqual(self.ids(verdict="HELPFUL", category="spelling"), [a])
        self.assertFalse(self.ids(category="grammar"))
        self.assertEqual(store.review_statistics(self.db)[0].categories, {"spelling": 1})
        store.set_rating(a, "disputed")
        total, daily = store.review_statistics(self.db)
        self.assertEqual((total.prompts, total.disputed, total.correct_rate), (2, 1, 1))
        self.assertFalse(total.categories)
        self.assertEqual(self.ids(verdict="DISPUTED"), [a])
        self.assertFalse(self.ids(category="spelling"))
        self.assertEqual(self.ids(verdict="PRAISE"), [b])
        self.assertEqual(next(iter(daily.values())).prompts, 2)
        store.set_rating(b, "disputed")
        self.assertIsNone(store.review_statistics(self.db)[0].correct_rate)
        self.assertEqual([tuple(row) for row in self.db.execute(source)], before)
        store.set_rating(a, None)
        store.set_rating(b, None)
        store.set_category(a, None)
        total = store.review_statistics(self.db)[0]
        self.assertEqual((total.correct_rate, total.categories), (0.5, {"grammar": 1}))
        self.assertEqual(self.ids(), [b, a])

    def test_periods_compare_same_length_windows_and_weight_each_prompt(self):
        today = date(2024, 3, 1)
        daily = {
            today: store.ReviewCounts(praise=1, disputed=3),
            today - timedelta(days=1): store.ReviewCounts(corrections=9, categories={"grammar": 9}),
            today - timedelta(days=6): store.ReviewCounts(no_tip=2),
            today - timedelta(days=7): store.ReviewCounts(praise=1),
            today - timedelta(days=13): store.ReviewCounts(corrections=1),
            today - timedelta(days=14): store.ReviewCounts(corrections=40),
            today + timedelta(days=1): store.ReviewCounts(praise=20),
        }
        week, prior = history.periods(daily, today, 7)
        self.assertEqual(week.start, date(2024, 2, 24))
        self.assertEqual(week.counts.correct_rate, 0.1)
        self.assertEqual(week.counts.prompts, 15)
        self.assertEqual(week.active_days, 3)
        self.assertEqual(week.counts.categories, {"grammar": 9})
        self.assertEqual(prior.counts.correct_rate, 0.5)
        self.assertEqual(prior.end + timedelta(days=1), week.start)
        month, earlier = history.periods(daily, today, 30)
        self.assertEqual(month.counts.prompts, 57)
        self.assertIsNone(earlier.counts.correct_rate)

    def test_practice_and_common_fixes_skip_disputed_data_and_link_to_exact_examples(self):
        a = self.save()
        b = self.save("A bird fly.", "A bird flies.")
        duplicate = self.save()
        disputed = self.save("A typo.", "A type.")
        store.set_rating(disputed, "disputed")
        self.save("No edit.", "No edit.", "Bravo! Well done.", None)
        self.save("A " * 150, "Very long.")
        counts = store.review_statistics(self.db)
        period = history.periods(counts[1], date.today(), 7)[0]
        rows = history.short_corrections(self.db, period)
        self.assertEqual(len(rows), 3)
        common = history.changes(rows)
        self.assertEqual(len(common), 1)
        self.assertEqual((common[0].before, common[0].after), ("fly", "flies"))
        self.assertEqual(common[0].ids, (duplicate, b, a))
        self.assertEqual(self.ids(matches=common[0].ids), [duplicate, b, a])
        cards = history.practice_cards(rows)
        self.assertEqual(len(cards), 2)
        for row_id, first, second, answer, tip in cards:
            self.assertEqual((first, second)[answer], "It flies." if row_id == duplicate else "A bird flies.")
            self.assertIn("One crane", tip)
        self.assertEqual(store.review_statistics(self.db), counts)
        store.set_rating(a, "disputed")
        self.assertEqual(self.ids(matches=common[0].ids), [duplicate, b])

    def test_practice_quiz_bounds_and_preserves_exact_content(self):
        for i in range(8):
            self.save(f"Bird {i} fly.", f"Bird {i} flies.")
        self.save("No extra spaces.", "No  extra spaces.")
        period = history.periods(store.review_statistics(self.db)[1], date.today(), 7)[0]
        cards = history.practice_cards(history.short_corrections(self.db, period))
        self.assertEqual(len(cards), 5)
        for _, first, second, correct, _ in cards:
            self.assertTrue((first, second)[correct].endswith("flies."))

    def test_only_known_ratings_and_categories_can_be_saved(self):
        a = self.save()
        for action in (store.set_rating, store.set_category):
            with self.assertRaises(ValueError):
                action(a, "invalid")
        self.assertEqual(self.ids(), [a])
