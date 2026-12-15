"""Check the viewer and popup without using the real history, clipboard or speaker."""

import gc
import runpy
import sys
import tempfile
import tkinter as tk
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
import naberius_store as store
import naberius_settings as settings
import naberius_panels as panels
import voice

Viewer = runpy.run_path(str(SRC / "viewer.pyw"))["NaberiusViewer"]


class ViewerTests(unittest.TestCase):
    def setUp(self):
        # Finalize the previous window's Tk objects here, before a speech thread can collect them.
        gc.collect()
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        root.withdraw()

        def close_window():
            root.destroy()
            # Stop deferred callbacks before another test pumps Tk's event loop.
            for timer in root.tk.splitlist(root.tk.call("after", "info")):
                root.tk.call("after", "cancel", timer)

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        paths = patch.multiple(store, ROOT=folder, DB_PATH=folder / "history.sqlite3")
        paths.start()
        self.addCleanup(paths.stop)
        preferences = patch.multiple(settings, ROOT=folder, environment_source=lambda: None)
        preferences.start()
        self.addCleanup(preferences.stop)
        # Run Tk destroy callbacks while the temporary paths still apply.
        self.addCleanup(close_window)
        with patch.object(tk, "Tk", return_value=root):
            self.viewer = Viewer(False, None, None)
        self.original = "  A crane fly.\r\n\tCafé. " + ("Quiet. " * 20) + "\n"
        self.suggestion = self.original.replace("fly.", "flies.")

    @unittest.skipUnless(sys.platform == "win32", "Windows settings")
    def test_settings_manage_key_without_displaying_it_or_changing_history(self):
        viewer = self.viewer
        viewer.settings_button.invoke()
        panel = viewer.settings_page
        self.assertTrue(panel.key_entry.cget("show"))
        self.assertTrue(panel.remove_button.instate(["disabled"]))
        panel.options["saved"].invoke()
        panel.key_entry.insert(0, "sk-synthetic-only")
        panel.model_entry.delete(0, "end")
        panel.model_entry.insert(0, "example-model")
        panel.save_button.invoke()
        self.assertEqual(panel.key_entry.get(), "")
        self.assertTrue(settings.has_key())
        self.assertEqual(settings.preferences(), ("saved", "example-model", False))
        viewer.back_button.invoke()
        viewer.settings_button.invoke()
        panel = viewer.settings_page
        self.assertEqual(panel.key_entry.get(), "")
        self.assertEqual(panel.mode.get(), "saved")
        self.assertEqual(panel.model_entry.get(), "example-model")
        self.assertFalse(panel.remove_button.instate(["disabled"]))
        with patch.object(settings, "save_key") as saved:
            panel.options["cli"].invoke()
            panel.reset_model()
            panel.save_button.invoke()
            saved.assert_not_called()
        self.assertEqual(settings.preferences(), ("cli", settings.DEFAULT_MODEL, False))
        with patch("tkinter.messagebox.askyesno", return_value=False) as confirm:
            panel.remove_button.invoke()
            self.assertEqual(confirm.call_args.kwargs["default"], "no")
        self.assertTrue(settings.has_key())
        with patch("tkinter.messagebox.askyesno", return_value=True):
            panel.remove_button.invoke()
        self.assertFalse(settings.has_key())
        viewer.close_settings()
        self.assertIsNone(viewer.settings_page)
        self.assertEqual(viewer.latest_id(), 0)

    @unittest.skipUnless(sys.platform == "win32", "Windows settings")
    def test_report_controls_fit_small_windows_and_keep_consent_explicit(self):
        viewer = self.viewer
        root = viewer.root
        root.attributes("-alpha", 0)
        root.geometry(f"{viewer.px(720)}x{viewer.px(420)}")
        root.deiconify()
        viewer.open_settings()
        root.update()
        page = viewer.settings_page
        self.assertFalse(page.diagnostics.get())
        self.assertTrue(page.report_button.instate(["disabled"]))
        self.assertLessEqual(page.save_button.winfo_rooty() + page.save_button.winfo_height(),
                             root.winfo_rooty() + root.winfo_height())
        self.assertLessEqual(page.report_toggle.winfo_rootx() + page.report_toggle.winfo_reqwidth(),
                             page.report_button.winfo_rootx())
        page.report_toggle.invoke()
        self.assertFalse(settings.preferences()[2])
        page.save_button.invoke()
        self.assertTrue(settings.preferences()[2])
        self.assertFalse(page.report_button.instate(["disabled"]))
        page.report_button.invoke()
        self.assertIn("No report yet", page.notice.cget("text"))
        settings.save_report({"mode": "CLI", "response": '{"edits":[],"tip":"Sample text"}'}, {"id": 42})
        page.report_button.invoke()
        window = next(child for child in page.winfo_children() if isinstance(child, tk.Toplevel))
        body = next(child for child in window.winfo_children() if isinstance(child, tk.Text))
        self.assertIn("Sample text", body.get("1.0", "end"))
        self.assertEqual(body.cget("state"), "disabled")
        window.destroy()
        page.report_toggle.invoke()
        page.save_button.invoke()
        self.assertEqual(settings.read_report(), "")

    @unittest.skipUnless(sys.platform == "win32", "Windows settings")
    def test_key_override_validation_and_discard(self):
        with patch.object(settings, "environment_source", return_value="OPENAI_API_KEY"):
            self.viewer.open_settings()
        page = self.viewer.settings_page
        self.assertIn("OPENAI_API_KEY", page.description.cget("text"))
        page.options["saved"].invoke()
        self.assertNotIn("OPENAI_API_KEY", page.description.cget("text"))
        page.key_entry.insert(0, "sk-synthetic-only")
        page.model_entry.delete(0, "end")
        page.model_entry.insert(0, "sk-synthetic-only")
        page.save_button.invoke()
        self.assertFalse(settings.has_key())
        self.assertFalse((settings.ROOT / "settings.json").exists())
        self.viewer.close_settings()
        self.viewer.open_settings()
        self.assertEqual(self.viewer.settings_page.key_entry.get(), "")
        self.assertEqual(self.viewer.settings_page.mode.get(), "auto")

    def test_history_drag_uses_whole_rows_and_double_click_restores_auto_size(self):
        viewer = self.viewer
        root = viewer.root
        root.attributes("-alpha", 0)
        root.geometry(f"{viewer.px(900)}x{viewer.px(700)}")
        root.deiconify()
        root.update()
        grip = viewer.history_grip
        default = viewer.listing.cget("height")
        start = viewer.listing.winfo_height()
        grip.event_generate("<ButtonPress-1>", x=10, y=5, time=1000)
        grip.event_generate("<B1-Motion>", x=10, y=5 + viewer.row_height, time=1100)
        grip.event_generate("<ButtonRelease-1>", x=10, y=5, time=1200)
        root.update()
        self.assertEqual(viewer.listing.winfo_height(), start + viewer.row_height)
        viewer.refresh()
        root.geometry(f"{viewer.px(750)}x{viewer.px(420)}")
        root.update()
        self.assertGreaterEqual(viewer.listing.cget("height"), 1)
        self.assertGreater(viewer.original.winfo_height(), viewer.px(45))
        root.geometry(f"{viewer.px(900)}x{viewer.px(700)}")
        root.update()
        self.assertEqual(viewer.listing.cget("height"), default + 1)
        for t in (3000, 3100):
            grip.event_generate("<ButtonPress-1>", x=10, y=5, time=t)
            grip.event_generate("<ButtonRelease-1>", x=10, y=5, time=t + 40)
        root.update()
        self.assertIsNone(viewer.history_rows)
        self.assertEqual(viewer.listing.cget("height"), default)

    def test_text_size_preserves_both_texts_and_their_highlights(self):
        viewer = self.viewer
        viewer.show_diff(self.original, self.suggestion)
        default = viewer.reading_size
        initial_row = viewer.row_height
        initial_font = viewer.list_font.metrics("linespace")
        for body in (viewer.tip_body, viewer.original, viewer.suggestion):
            self.assertEqual(str(body.cget("font")), str(viewer.reading_font))
        viewer.increase.invoke()
        self.assertGreater(viewer.reading_size, default)
        for _ in range(12):
            viewer.increase.invoke()
        self.assertTrue(viewer.increase.instate(["disabled"]))
        self.assertGreater(viewer.row_height, initial_row)
        self.assertGreater(viewer.list_font.metrics("linespace"), initial_font)
        for _ in range(12):
            viewer.decrease.invoke()
        self.assertTrue(viewer.decrease.instate(["disabled"]))
        viewer._text_size(0)
        self.assertEqual(viewer.reading_size, default)
        self.assertEqual(viewer.row_height, initial_row)
        self.assertEqual(viewer.list_font.metrics("linespace"), initial_font)
        for body, text, tag, edit in (
            (viewer.original, self.original, "removed", "fly."),
            (viewer.suggestion, self.suggestion, "added", "flies."),
        ):
            self.assertEqual(body.get("1.0", "end-1c"), text)
            self.assertEqual(body.get(*body.tag_ranges(tag)), edit)
            self.assertEqual(body.cget("state"), "disabled")

    def test_history_and_speech_labels_match_the_selected_feedback(self):
        viewer = self.viewer
        self.assertTrue(viewer.speak_button.instate(["disabled"]))
        for suggestion, tip, label, action in (
            ("The lights flicker.", "Bravo! Good timing.", "Praise", "Speak praise"),
            ("The lights flickered.", "Careful. Use past tense.", "Correction", "Speak correction"),
            ("", "", "No tip", "Speak message"),
        ):
            row_id = store.save(dict(original_text="The lights flicker.", feedback="Stored result",
                                     mode="CLI", result_file="test.md"), parsed=(suggestion, tip))
            viewer.refresh(select_latest=True)
            self.assertEqual(viewer.listing.item(str(row_id), "text").strip(), label)
            self.assertEqual(viewer.speak_button.cget("text"), action)
            self.assertEqual(viewer.tip_body.get("1.0", "end-1c"), tip or store.NO_TIP_MESSAGE)

    def test_narrow_history_preview_keeps_full_original(self):
        viewer = self.viewer
        row_id = str(store.save(dict(original_text=self.original, feedback=self.suggestion,
                                     mode="CLI", result_file="test.md")))
        viewer.refresh(select_latest=True)
        viewer.listing.column("preview", width=viewer.px(190))
        viewer._fit_previews()
        preview = viewer.listing.set(row_id, "preview")
        self.assertTrue(preview.endswith("…"))
        self.assertLess(viewer.list_font.measure(preview), viewer.listing.column("preview", "width"))
        viewer.listing.column("preview", width=viewer.px(1800))
        viewer._fit_previews()
        self.assertEqual(viewer.listing.set(row_id, "preview"), " ".join(self.original.split()))
        self.assertEqual(viewer.original.get("1.0", "end-1c"), self.original)

    def test_copy_buttons_preserve_full_text_and_whitespace(self):
        viewer = self.viewer
        self.assertTrue(viewer.copy_original_button.instate(["disabled"]))
        viewer.show_diff(self.original, self.suggestion)
        with patch.object(viewer.root, "clipboard_clear"), patch.object(viewer.root, "clipboard_append") as append:
            viewer.copy_original_button.invoke()
            append.assert_called_once_with(self.original)
            self.assertIn("Original text copied", viewer.status.get())
            viewer.copy_suggestion_button.invoke()
            append.assert_called_with(self.suggestion)
            self.assertIn("Suggested wording copied", viewer.status.get())

    def test_long_line_wrapping_preserves_both_copy_buttons_and_keyboard_selection(self):
        viewer = self.viewer
        original = "\t" + ("Quiet café. " * 400) + "fly." + ("\U0001f426" * 3600) + "\r\n\n"
        suggestion = original.replace("fly.", "flies.")
        viewer.show_diff(original, suggestion)
        with patch.object(viewer, "copy_text") as copy:
            for body, full, button in ((viewer.original, original, viewer.copy_original_button),
                                       (viewer.suggestion, suggestion, viewer.copy_suggestion_button)):
                self.assertTrue(body.tag_ranges("layout"))
                button.invoke()
                self.assertEqual(copy.call_args.args[0], full)
                body.tag_add("sel", "1.1", "end-3c")
                self.assertEqual(viewer._copy_selection(Mock(widget=body)), "break")
                self.assertEqual(copy.call_args.args[0], full[1:-2])

    def test_one_diff_per_selection_even_when_tree_changes_and_tk_events_arrive(self):
        viewer = self.viewer
        with patch.object(viewer, "show_diff", wraps=viewer.show_diff) as diff:
            self._seed_history()
            viewer.root.update()
            viewer.show_selected()
            self.assertEqual(diff.call_count, 1)
            viewer.listing.selection_set("2")
            viewer.root.update()
            viewer.refresh()
            viewer.root.update()
            self.assertEqual(diff.call_count, 2)

    def _seed_history(self):
        for i in range(1, 6):
            store.save(dict(original_text=f"Line {i}", feedback=f"Better wording: Line {i}\nTip: Bravo! Clear.",
                            mode="CLI", result_file=f"sample-{i}.md"))
        self.viewer.last_seen_id = self.viewer.latest_id()
        self.viewer.refresh(select_latest=True)

    def test_statistics_follow_new_reviews_and_deletions_without_changing_the_tab(self):
        viewer = self.viewer
        root, stats = viewer.root, viewer.stats
        root.attributes("-alpha", 0)
        root.deiconify()
        viewer.tabs.select(stats)
        root.update()
        self.assertEqual(stats.values[1].cget("text"), "N/A")
        self.assertFalse(stats.daily)
        for suggestion, tip in (("It flies.", "Bravo! Good."), ("It flew.", "Careful. Past tense."), ("", "")):
            store.save(dict(original_text="It flies.", feedback="Demo", mode="CLI", result_file="test.md"),
                       parsed=(suggestion, tip))
        with patch.object(viewer, "queue_alert") as notify:
            viewer.read_new_reviews()
            self.assertEqual(notify.call_count, 3)
        self.assertEqual(viewer.tabs.select(), str(stats))
        self.assertEqual(stats.total.prompts, 3)
        self.assertEqual(stats.values[1].cget("text"), "50.0%")
        self.assertEqual(stats.daily[date.today()].no_tip, 1)
        self.assertIn("3 prompts", stats.detail.cget("text"))
        stats.metric.set("rate")
        stats.draw()
        canvas = stats.grid_view
        self.assertIn("50.0%", [canvas.itemcget(item, "text") for item in canvas.find_all()
                                if canvas.type(item) == "text"])
        viewer.tabs.select(viewer.page)
        root.update()
        viewer.listing.selection_set("2")
        with patch("tkinter.messagebox.askyesno", return_value=True):
            viewer.delete_selected()
        selection = viewer.listing.selection()
        viewer.tabs.select(stats)
        root.update()
        self.assertEqual(stats.values[1].cget("text"), "100.0%")
        self.assertEqual(stats.total.prompts, 2)
        self.assertEqual(viewer.listing.selection(), selection)

    @unittest.skipUnless(sys.platform == "win32", "Windows title-bar icons")
    def test_crane_icon_is_explicit_on_popups_including_transient_dialogs(self):
        viewer = self.viewer
        viewer.root.attributes("-alpha", 0)
        viewer.root.deiconify()
        viewer.root.update()
        expected = str(SRC / "naberius.ico")
        with patch.object(tk.Toplevel, "iconbitmap", autospec=True) as icon, \
                patch.object(viewer, "stack_alerts"):
            viewer.history_tools.find()
            dialog = viewer.history_tools.dialog
            icon.assert_called_with(dialog, expected)
            dialog.destroy()
            viewer.show_activity()
            icon.assert_called_with(viewer.activity, expected)
            viewer.activity.destroy()
            quiz = panels.PracticeWindow(viewer, [(1, "It go.", "It goes.", 1, "A tip.")])
            icon.assert_called_with(quiz, expected)
            quiz.destroy()
            viewer.queue_alert()
            alert = next(iter(viewer.alerts))
            icon.assert_called_with(alert, expected)
            alert.destroy()
            viewer.open_settings()
            with patch.object(settings, "read_report", return_value="Test"):
                viewer.settings_page.show_report()
            report = next(w for w in viewer.settings_page.winfo_children() if isinstance(w, tk.Toplevel))
            icon.assert_called_with(report, expected)
            report.destroy()

    def test_history_shows_categories_on_corrections_and_reflows_with_window_width(self):
        viewer, root = self.viewer, self.viewer.root
        root.attributes("-alpha", 0)
        root.geometry(f"{viewer.px(1120)}x{viewer.px(660)}")
        root.deiconify()
        data = dict(original_text="It fly.", feedback="Demo", mode="CLI fallback", result_file="test.md")
        for key in (*store.CATEGORIES, None):
            store.save(data, parsed=("It flies.", "Careful. One crane flies."), category=key)
        store.save(data, parsed=("It fly.", "Bravo! Good."), category="grammar")
        store.save(data, parsed=("", ""))
        viewer.last_seen_id = viewer.latest_id()
        viewer.refresh(select_latest=True)
        root.update()
        listing = viewer.listing
        self.assertEqual(listing.heading("category", "text"), "CATEGORY")
        self.assertIn("category", listing["displaycolumns"])
        self.assertIn("time", listing["displaycolumns"])
        for i, name in enumerate((*store.CATEGORIES.values(), "Uncategorized", "", ""), 1):
            self.assertEqual(listing.set(str(i), "category"), name)
        listing.selection_set("3")
        listing.focus("3")
        root.geometry(f"{viewer.px(720)}x{viewer.px(420)}")
        root.update()
        viewer._text_size(12)
        root.update()
        self.assertEqual(tuple(listing["displaycolumns"]), ("id", "category", "preview"))
        self.assertGreaterEqual(listing.column("category", "width"),
                                viewer.list_font.measure(store.CATEGORIES["punctuation"]) + viewer.px(20))
        self.assertIn(listing.set("3", "time"), viewer.row_metadata.cget("text"))
        self.assertIn("CLI fallback", viewer.row_metadata.cget("text"))
        self.assertTrue(viewer.row_metadata.winfo_ismapped())
        listing.selection_add("2")
        root.update()
        self.assertFalse(viewer.row_metadata.winfo_ismapped())
        listing.selection_set("3")
        viewer._text_size(0)
        root.geometry(f"{viewer.px(1120)}x{viewer.px(660)}")
        root.update()
        self.assertIn("mode", listing["displaycolumns"])
        self.assertFalse(viewer.row_metadata.winfo_ismapped())
        self.assertEqual(listing.selection(), ("3",))

    def test_category_breakdown_for_month_all_time_and_uncategorized_reviews(self):
        viewer = self.viewer
        root, stats = viewer.root, viewer.stats
        root.attributes("-alpha", 0)
        root.geometry(f"{viewer.px(720)}x{viewer.px(420)}")
        root.deiconify()
        for category in ("grammar", "spelling", "grammar", "punctuation", "word_choice", None):
            store.save(dict(original_text="It go.", feedback="Demo", mode="CLI", result_file="test.md"),
                       parsed=("It goes.", "Careful. Use goes, Master."), category=category)
        viewer.last_seen_id = viewer.latest_id()
        viewer.refresh(select_latest=True)
        viewer.listing.selection_set("4")
        viewer.show_selected()
        self.assertTrue(any(viewer.badge.itemcget(item, "text") == store.CATEGORIES["punctuation"]
                            for item in viewer.badge.find_all() if viewer.badge.type(item) == "text"))
        viewer.tabs.select(stats)
        root.update()
        stats.metric.set("categories")
        stats.draw()
        self.assertIn("5 of 6", stats.detail.cget("text"))
        self.assertFalse(stats.cells)
        labels = [stats.grid_view.itemcget(item, "text") for item in stats.grid_view.find_all()
                  if stats.grid_view.type(item) == "text"]
        self.assertTrue(set(store.CATEGORIES.values()).issubset(labels))
        self.assertIn("40.0%", labels)
        stats.previous.invoke()
        self.assertIn("No corrections", stats.detail.cget("text"))
        stats.period.invoke()
        self.assertIn("5 of 6", stats.detail.cget("text"))
        self.assertTrue(stats.previous.instate(["disabled"]))
        stats.metric.set("prompts")
        stats.draw()
        self.assertTrue(stats.cells)
        self.assertFalse(stats.all_time)

    def test_open_menu_never_rates_a_newly_selected_row(self):
        self._seed_history()
        viewer = self.viewer
        viewer.history_tools._capture_target()
        viewer.listing.selection_set("4")
        viewer.show_selected()
        viewer.history_tools.rate("disputed")
        with closing(store.connect()) as db:
            self.assertEqual(db.execute("SELECT count(rating) FROM feedback").fetchone()[0], 0)

    def test_narrow_window_large_type_keeps_first_line_and_fits_only_visible_previews(self):
        viewer = self.viewer
        viewer.root.attributes("-alpha", 0)
        viewer.root.geometry(f"{viewer.px(720)}x{viewer.px(420)}")
        viewer.root.deiconify()
        line = "A crane " * 30
        with closing(store.connect()) as db, db:
            db.executemany(
                """INSERT INTO feedback(created_utc, original_text, suggestion, feedback, tip, mode,
                                       result_file, verdict, category)
                   VALUES ('2026-08-01', ?, ?, 'Test', ?, 'CLI', 'demo.md', 'CORRECTION', 'punctuation')""",
                [(line, line + ".", "Careful. " + "Add a period. " * 8)] * 501,
            )
        viewer.last_seen_id = viewer.latest_id()
        viewer.refresh(select_latest=True)
        viewer.root.update()
        viewer._text_size(12)
        viewer.root.update()
        self.assertEqual(viewer.reading_size, 24)
        for body in (viewer.original, viewer.suggestion):
            bbox = body.dlineinfo("1.0")
            self.assertIsNotNone(bbox)
            self.assertLessEqual(bbox[1] + bbox[3], body.winfo_height())
        viewer.listing.see("2")
        viewer.root.update()
        viewer._fit_previews()
        first, last = viewer.preview_range
        self.assertLess(last - first, 20)
        self.assertTrue(viewer.listing.set("2", "preview").endswith("…"))
        viewer.history_tools.next.invoke()
        self.assertEqual(viewer.listing.get_children(), ("1",))

    def test_find_id_invalid_dates_and_clear_filter(self):
        viewer = self.viewer
        self._seed_history()
        with patch.object(tk.Toplevel, "deiconify"):
            viewer.history_tools.find()
            dialog = viewer.history_tools.dialog
            dialog.query.insert(0, "#2")
            dialog.start.insert(0, "2026-02-30")
            dialog.search()
            self.assertIn("valid date", dialog.hint.cget("text"))
            dialog.start.delete(0, "end")
            dialog.search()
        self.assertEqual(viewer.listing.get_children(), ("2",))
        self.assertEqual(viewer.listing.selection(), ("2",))
        viewer.history_tools.clear.invoke()
        self.assertEqual(len(viewer.listing.get_children()), 5)
        self.assertEqual(viewer.filters.query, "")

    def test_chart_drill_down_rating_and_category_override(self):
        viewer, stats = self.viewer, self.viewer.stats
        viewer.root.attributes("-alpha", 0)
        viewer.root.deiconify()
        self._seed_history()
        row_id = store.save(dict(original_text="It go.", feedback="Demo", mode="CLI", result_file="test.md"),
                            parsed=("It goes.", "Careful. Use goes, Master."), category="spelling")
        viewer.last_seen_id = row_id
        viewer.tabs.select(stats)
        viewer.root.update()
        stats.select(stats.today)
        stats.open_selected()
        viewer.root.update()
        self.assertEqual(len(viewer.listing.get_children()), 6)
        self.assertEqual(viewer.filters.start, date.today())
        self.assertEqual(viewer.filters.end, viewer.filters.start)
        viewer.tabs.select(stats)
        viewer.root.update()
        stats.metric.set("categories")
        stats.draw()
        stats.click(Mock(x=20, y=stats.grid_view.winfo_height() * 3 // 8))
        viewer.root.update()
        self.assertEqual(viewer.tabs.select(), str(viewer.page))
        self.assertEqual(viewer.filters.category, "spelling")
        self.assertEqual(viewer.listing.get_children(), (str(row_id),))
        tools = viewer.history_tools
        tools.categories.invoke(1)  # The first category after Reset is Grammar.
        self.assertFalse(viewer.listing.get_children())
        tools.clear.invoke()
        self.assertEqual(tools.category.get(), "grammar")
        self.assertEqual(viewer.listing.set(str(row_id), "category"), "Grammar")
        tools.options.invoke(1)
        self.assertEqual(tools.rating.get(), "disputed")
        self.assertIn("Disputed", viewer.listing.item(str(row_id), "text"))
        self.assertEqual(viewer.listing.set(str(row_id), "category"), "Grammar")
        stats.reload()
        self.assertEqual(stats.total.disputed, 1)
        self.assertEqual(stats.total.correct_rate, 1)
        tools.options.invoke(0)
        stats.reload()
        self.assertEqual(stats.total.disputed, 0)
        self.assertEqual(stats.total.categories, {"grammar": 1})
        self.assertEqual(tools.rating.get(), "helpful")
        tools.categories.invoke(0)
        self.assertEqual(viewer.listing.set(str(row_id), "category"), "Spelling")
        stats.reload()
        self.assertEqual(stats.total.categories, {"spelling": 1})
        viewer.listing.selection_add("1")
        viewer.show_selected()
        self.assertTrue(tools.review.instate(["disabled"]))

    def test_progress_quiz_and_history_use_saved_corrections_without_changing_scores(self):
        viewer = self.viewer
        root, progress = viewer.root, viewer.progress
        root.attributes("-alpha", 0)
        root.geometry(f"{viewer.px(720)}x{viewer.px(420)}")
        root.deiconify()
        viewer.tabs.select(progress)
        root.update()
        self.assertTrue(progress.practice_button.instate(["disabled"]))
        for i in range(4):
            store.save(dict(original_text=f"Bird {i} fly.", feedback="Demo", mode="CLI", result_file="test.md"),
                       parsed=(f"Bird {i} flies.", "Careful. One bird flies, Master."), category="grammar")
        store.set_rating(1, "disputed")
        viewer.last_seen_id = viewer.latest_id()
        progress.reload()
        root.update()
        self.assertEqual(progress.summary[0][0].cget("text"), "0.0%")
        self.assertEqual(progress.summary[1][0].cget("text"), "4")
        self.assertEqual(progress.examples[0].ids, (4, 3, 2))
        self.assertEqual(progress.practice_button.cget("text"), "Practice (3)")
        progress.days.set(30)
        progress.reload()
        self.assertEqual(progress.summary[2][0].cget("text"), "1 / 30")
        with patch.object(voice, "play_feedback") as play:
            progress.practice_button.invoke()
            quiz = progress.quiz
            quiz.choose(quiz.cards[0][3])
            quiz.choose(quiz.cards[0][3])
            self.assertEqual(quiz.matched, 1)
            self.assertIn("One bird flies", quiz.explanation.cget("text"))
            quiz.advance()
            self.assertEqual(quiz.position, 1)
            item = str(quiz.cards[1][0])
            quiz.review()
            root.update()
            self.assertEqual(viewer.listing.selection(), (item,))
            play.assert_not_called()
        self.assertEqual(viewer.latest_id(), 4)
        progress.select_change(0)
        self.assertEqual(viewer.listing.get_children(), ("4", "3", "2"))
        progress.focus_category()
        self.assertEqual(viewer.filters.category, "grammar")
        self.assertEqual(viewer.listing.get_children(), ("4", "3", "2"))

    def test_activity_explains_failure_without_prompt_text_and_links_saved_reviews(self):
        viewer = self.viewer
        viewer.root.attributes("-alpha", 0)
        self._seed_history()
        claim = store.begin_review(dict(original_text="Private unsaved message.", turn_id="pending"))
        viewer.read_new_reviews()
        self.assertEqual(viewer.activity_button.cget("text"), "Reviewing…")
        store.fail_review(claim["job_id"], "invalid_reply")
        viewer.show_activity()
        activity = viewer.activity
        self.assertIn("!", viewer.activity_button.cget("text"))
        self.assertEqual(activity.list.set(str(claim["job_id"]), "status"), "No usable reply")
        self.assertTrue(activity.open.instate(["disabled"]))
        self.assertNotIn("Private", str(viewer.jobs))
        activity.list.selection_set("4")
        activity.select()
        activity.open.invoke()
        self.assertEqual(viewer.listing.get_children(), ("4",))

    def test_calendar_navigation_and_small_window_layout(self):
        viewer = self.viewer
        root, stats = viewer.root, viewer.stats
        root.attributes("-alpha", 0)
        root.geometry(f"{viewer.px(720)}x{viewer.px(420)}")
        root.deiconify()
        viewer.tabs.select(stats)
        root.update()
        self.assertTrue(stats.next.instate(["disabled"]))
        self.assertEqual(max(stats.cells), stats.today)
        stats.select(date(2024, 3, 1))
        stats.move(-1)
        self.assertEqual(stats.selected, date(2024, 2, 29))
        self.assertEqual(len(stats.cells), 29)
        stats.select(date(2024, 1, 1))
        stats.previous.invoke()
        self.assertEqual(stats.selected, date(2023, 12, 1))
        stats.next.invoke()
        self.assertEqual(stats.selected, date(2024, 1, 1))
        stats.select(date(2024, 9, 1))  # Six rows with a Monday start.
        self.assertEqual(len(stats.cells), 30)
        left, top, right, bottom = stats.cells[date(2024, 9, 30)]
        self.assertGreater(bottom - top, viewer.px(12))
        self.assertLessEqual(bottom, stats.grid_view.winfo_height())
        stats.grid_view.event_generate("<Button-1>", x=(left + right) // 2, y=(top + bottom) // 2)
        self.assertEqual(stats.selected, date(2024, 9, 30))
        stats.select(stats.today + timedelta(days=1))
        self.assertEqual(stats.selected, stats.today)
        if sys.platform == "win32":
            viewer.open_settings()
            self.assertEqual(viewer.back_button.cget("text"), "Back to statistics")
            viewer.close_settings()
            root.update()
            self.assertEqual(viewer.tabs.select(), str(stats))

    def test_control_toggle_shift_range_and_cancel_batch_deletion(self):
        viewer = self.viewer
        self._seed_history()
        tree = viewer.listing
        viewer.root.attributes("-alpha", 0)
        viewer.root.geometry(f"{viewer.px(900)}x{viewer.px(740)}")
        viewer.root.deiconify()
        viewer.root.update()
        viewer._set_history_rows(5)
        viewer.root.update()

        times = iter(range(1000, 10000, 1000))

        def click(item, modifier=""):
            # Separate consecutive clicks on the same row from Tk's double-click gesture.
            t = next(times)
            x, y, _, h = tree.bbox(item)
            tree.event_generate(f"<{modifier}ButtonPress-1>", x=x + 50, y=y + h // 2, time=t)
            tree.event_generate("<ButtonRelease-1>", x=x + 50, y=y + h // 2, time=t + 10)
            viewer.root.update()

        click("4")
        toggle = "Command-" if sys.platform == "darwin" else "Control-"
        click("2", toggle)
        self.assertEqual(tree.selection(), ("4", "2"))
        click("2", toggle)
        self.assertEqual(tree.selection(), ("4",))
        click("2", "Shift-")
        self.assertEqual(tree.selection(), ("4", "3", "2"))
        click("5", toggle)
        viewer.refresh()
        self.assertEqual(tree.selection(), ("5", "4", "3", "2"))
        self.assertEqual(viewer.original.get("1.0", "end-1c"), "Line 4")
        self.assertEqual(viewer.delete_button.cget("text"), "Delete 4 selected…")
        with patch.object(viewer, "show_alert") as show:
            viewer.speak_selected_tip()
            show.assert_called_once_with(4)
        with patch("tkinter.messagebox.askyesno", return_value=False) as confirm:
            viewer.delete_button.invoke()
            confirm.assert_called_once()
            self.assertIn("4 selected", confirm.call_args.args[1])
            self.assertEqual(confirm.call_args.kwargs["default"], "no")
        viewer.refresh()
        self.assertEqual(tree.selection(), ("5", "4", "3", "2"))
        self.assertEqual(len(tree.get_children()), 5)
        viewer._select_all(None)
        self.assertEqual(tree.selection(), tree.get_children())

    def test_batch_deletion_keeps_new_reviews_and_unselected_alerts(self):
        viewer = self.viewer
        self._seed_history()
        viewer.listing.selection_set("5", "3", "1")

        def confirm(*args, **kwargs):
            store.save(dict(original_text="New", feedback="New", mode="API", result_file="new.md"))
            viewer.poll()
            self.assertEqual(viewer.listing.selection(), ("5", "3", "1"))
            return True

        with patch.object(viewer, "stack_alerts"), patch("tkinter.messagebox.askyesno", side_effect=confirm):
            for item in (5, 4, 3, 1):
                viewer.show_alert(item)
            viewer.delete_selected()
            self.assertEqual(set(viewer.alerts.values()), {4, 6})
            self.assertEqual([row for a, row in viewer.alerts.items() if not a.visible], [4, 6])
        self.assertEqual(viewer.listing.get_children(), ("6", "4", "2"))
        self.assertFalse(viewer.listing.selection())
        self.assertTrue(viewer.delete_button.instate(["disabled"]))
        self.assertTrue(viewer.speak_button.instate(["disabled"]))

    def test_history_displays_stable_ids_and_copies_recovered_quote_context(self):
        self._seed_history()
        viewer = self.viewer
        tree = viewer.listing
        self.assertEqual(tree.set("3", "id"), "#3")
        store.delete_feedback(2)
        text = 'review "It look right" again'
        row_id = store.save(dict(original_text=text, feedback="Stored", mode="CLI", result_file="example.md"),
                            parsed=("It looks right.", "Careful. Use looks, Summoner."))
        viewer.refresh(select_latest=True)
        self.assertEqual(tree.set("3", "id"), "#3")
        self.assertEqual(tree.set(str(row_id), "id"), f"#{row_id}")
        self.assertEqual(viewer.original.get("1.0", "end-1c"), text)
        with patch.object(viewer, "copy_text") as copy:
            viewer.copy_suggestion_button.invoke()
            copy.assert_called_once_with('review "It looks right." again', "Suggested wording")

    def test_delete_is_separate_from_playback_and_defaults_to_no(self):
        viewer = self.viewer
        self.assertIs(viewer.delete_button.master, viewer.original.master)
        self.assertEqual(viewer.delete_button.pack_info()["side"], "bottom")
        self.assertTrue(viewer.delete_button.instate(["disabled"]))
        row_id = store.save(dict(original_text=self.original, feedback=self.suggestion,
                                 mode="CLI", result_file="test.md"))
        viewer.refresh(select_latest=True)
        with patch("tkinter.messagebox.askyesno", return_value=False) as confirm:
            viewer.delete_button.invoke()
            confirm.assert_called_once()
            self.assertEqual(confirm.call_args.kwargs["default"], "no")
        self.assertEqual(viewer.latest_id(), row_id)

    def test_cue_button_queues_an_animated_preview_without_saving_a_row(self):
        viewer = self.viewer
        with patch.object(viewer, "stack_alerts"):
            viewer.cue_button.invoke()
            viewer.cue_button.invoke()
            alert, waiting = viewer.alerts
            self.assertIsNone(viewer.alerts[alert])
            texts = [alert.canvas.itemcget(item, "text") for item in alert.canvas.find_all()
                     if alert.canvas.type(item) == "text"]
            self.assertIn("TEST CUE", texts)
            self.assertIn(voice.PHRASE, texts)
            buttons = {w.cget("text"): w for w in waiting.winfo_children() if isinstance(w, tk.Button)}
            self.assertEqual(set(buttons), {"×", "DISMISS"})
            buttons["DISMISS"].invoke()
            self.assertEqual(list(viewer.alerts), [alert])

        # Exercise the worker and animation callback while keeping the popup hidden.
        def sample(result_id, motion, *, session, cancel):
            motion(voice.SpeechMotion(bytes([0, 2, 0])))
            return 0

        alert.attributes("-alpha", 0)
        with patch.object(voice, "play_feedback", side_effect=sample) as play:
            viewer.stack_alerts()
            viewer.speech_thread.join(timeout=2)
            play.assert_called_once()
            self.assertIsNone(play.call_args.args[0])
            self.assertFalse(alert.visible)
            self.assertEqual(alert.state(), "withdrawn")
            self.assertIsNone(alert.timer)
            viewer.check_voice_result(alert)
            self.assertTrue(alert.visible)
            self.assertEqual(alert.canvas.itemcget(alert.mode, "text"), "PLAY")
            self.assertEqual(alert.motion.frames, bytes([0, 2, 0]))
            alert.show_level(2)
            self.assertEqual(alert.bill.frame, 2)
            self.assertTrue(any(alert.canvas.itemcget(bar, "fill") == alert.accent for bar in alert.meter))
            viewer.check_voice_result(alert)
            self.assertEqual(alert.bill.frame, 0)
            self.assertFalse(any(alert.canvas.itemcget(bar, "fill") == alert.accent for bar in alert.meter))
        self.assertEqual(viewer.latest_id(), 0)

    def test_preview_waits_for_first_audio_then_speaks_in_place_on_its_own_clock(self):
        viewer = self.viewer
        self._seed_history()

        def speak(row_id, ready, *, session, cancel):
            ready(voice.SpeechMotion(bytes([1, 2, 0])))
            return 0

        with patch.object(voice, "play_feedback", side_effect=speak) as player:
            viewer.show_alert(2)
            viewer.show_alert(4)
            first, second = viewer.alerts
            for alert in (first, second):
                alert.attributes("-alpha", 0)
                self.assertEqual(alert.state(), "withdrawn")
                self.assertIsNone(alert.started)
            viewer.speech_thread.join(timeout=2)
            viewer.stack_alerts()
            player.assert_called_once()
            viewer.check_voice_result(first)
            self.assertTrue(first.visible and second.visible)
            self.assertEqual(second.canvas.itemcget(second.mode, "text"), "NEXT")
            self.assertIsNone(second.started)
            self.assertIsNone(second.motion)
            self.assertEqual(second.bill.frame, 0)
            self.assertEqual(second.canvas.itemcget(second.counter, "text"), "00:00:00")
            viewer.root.update_idletasks()
            self.assertLess(second.winfo_y() + second.height, first.winfo_y())
            viewer.stack_alerts()
            player.assert_called_once()
            viewer.check_voice_result(first)
            viewer.speech_thread.join(timeout=2)
            self.assertEqual([c.args[0] for c in player.call_args_list], [2, 4])
            self.assertIsNone(second.started)
            with patch.object(second, "deiconify") as reveal:
                viewer.check_voice_result(second)
                reveal.assert_not_called()
            self.assertEqual(second.started, second.motion.started)
            self.assertEqual(second.canvas.itemcget(second.mode, "text"), "PLAY")
            self.assertIsNone(first.motion)
            viewer.check_voice_result(second)
            self.assertIsNone(viewer.speech_thread)

    def test_arrival_during_speech_previews_only_the_next_tip_and_dismissal_skips_it(self):
        viewer = self.viewer
        self._seed_history()

        def speak(row_id, ready, *, session, cancel):
            ready(voice.SpeechMotion(bytes([1, 2, 0])))
            return 0

        with patch.object(voice, "play_feedback", side_effect=speak) as player:
            viewer.show_alert(1)
            first = next(iter(viewer.alerts))
            first.attributes("-alpha", 0)
            viewer.speech_thread.join(timeout=2)
            viewer.check_voice_result(first)
            with patch.object(viewer, "stack_alerts"):
                viewer.show_alert(2)
                viewer.show_alert(3)
            first, second, third = viewer.alerts
            for alert in (second, third):
                alert.attributes("-alpha", 0)
            viewer.stack_alerts()
            self.assertTrue(second.visible)
            self.assertFalse(third.visible)
            second.destroy()
            viewer.root.update_idletasks()
            self.assertTrue(third.visible)
            self.assertIsNone(third.started)
            player.assert_called_once()
            viewer.check_voice_result(first)
            viewer.speech_thread.join(timeout=2)
            self.assertEqual([call.args[0] for call in player.call_args_list], [1, 3])
            viewer.check_voice_result(third)
            viewer.check_voice_result(third)
            self.assertIsNone(viewer.voice_alert)

    def test_full_screen_delays_both_preview_and_playback(self):
        viewer = self.viewer
        self._seed_history()

        def speak(row_id, ready, *, session, cancel):
            ready(voice.SpeechMotion(bytes([1, 2, 0])))
            return 0

        with patch.object(voice, "play_feedback", side_effect=speak) as player:
            viewer.show_alert(2)
            viewer.show_alert(4)
            first, second = viewer.alerts
            first.attributes("-alpha", 0)
            second.attributes("-alpha", 0)
            viewer.speech_thread.join(timeout=2)
            with patch.object(second, "winfo_screenheight", return_value=first.height + first.bottom_margin):
                viewer.check_voice_result(first)
                self.assertTrue(first.visible)
                self.assertFalse(second.visible)
                viewer.check_voice_result(first)
                self.assertIsNone(viewer.speech_thread)
                player.assert_called_once()
                self.assertEqual(second.state(), "withdrawn")
            viewer.stack_alerts()
            viewer.speech_thread.join(timeout=2)
            self.assertEqual([c.args[0] for c in player.call_args_list], [2, 4])
            self.assertFalse(second.visible)
            viewer.check_voice_result(second)
            self.assertTrue(first.visible and second.visible)
            viewer.check_voice_result(second)
            self.assertIsNone(viewer.speech_thread)

    def test_cold_start_recovers_all_fresh_pending_reviews_once_and_keeps_older_selection(self):
        viewer = self.viewer
        self._seed_history()
        store.mark_delivery(1, "completed")
        store.mark_delivery(2, "dismissed")
        viewer.recover_on_start = True
        with patch.object(viewer, "queue_alert") as queue:
            viewer.read_new_reviews()
            viewer.read_new_reviews(recover=True)
            viewer.poll()
            self.assertEqual([call.args[0]["id"] for call in queue.call_args_list], [3, 4, 5])
            viewer.listing.selection_set("3")
            viewer.listing.focus("3")
            store.save(dict(original_text="Line 6", feedback="Bravo! Good.", mode="CLI", result_file="six.md"))
            viewer.read_new_reviews()
            self.assertEqual(viewer.listing.selection(), ("3",))
            self.assertEqual(queue.call_args.args[0]["id"], 6)

    def test_close_active_popup_cancels_one_voice_and_continues_queue(self):
        viewer = self.viewer
        self._seed_history()
        started, stopped = Event(), Event()

        def play(row_id, ready, *, session, cancel):
            ready(voice.SpeechMotion(bytes([0, 1, 2])))
            started.set()
            if row_id == 1 and cancel.wait(3):
                stopped.set()
            return 0

        with patch.object(voice, "play_feedback", side_effect=play) as player:
            viewer.show_alert(1)
            viewer.show_alert(2)
            first, second = viewer.alerts
            second.attributes("-alpha", 0)
            self.assertTrue(started.wait(1))
            first.destroy()
            self.assertTrue(stopped.wait(1))
            viewer.speech_thread.join(1)
            viewer.check_voice_result(first)
            viewer.check_voice_result(first)
            self.assertIs(viewer.voice_alert, second)
            self.assertFalse(viewer.voice_cancel.is_set())
            viewer.speech_thread.join(1)
            viewer.check_voice_result(second)
            viewer.check_voice_result(second)
            self.assertEqual([call.args[0] for call in player.call_args_list], [1, 2])

    def test_mute_displays_popup_and_leaves_manual_replay_available(self):
        viewer = self.viewer
        row_id = store.save(dict(original_text="Fine.", feedback="Bravo! Good.", mode="CLI", result_file="x.md"))
        with patch.object(voice, "play_feedback", return_value=0) as play, \
                patch.object(tk.Toplevel, "deiconify"):
            viewer.mute_button.invoke()
            viewer.read_new_reviews()
            alert = next(iter(viewer.alerts))
            self.assertTrue(alert.visible)
            self.assertEqual(alert.canvas.itemcget(alert.mode, "text"), "MUTE")
            play.assert_not_called()
            with closing(store.connect()) as db:
                self.assertEqual(db.execute("SELECT state FROM review_jobs").fetchone()[0], "muted")
            alert.destroy()
            viewer.show_alert(row_id)
            viewer.speech_thread.join(1)
            self.assertEqual(play.call_args.args[0], row_id)
            viewer.check_voice_result(viewer.voice_alert)

    def test_review_signal_reads_once_without_raising_the_window_or_replaying_on_poll(self):
        viewer = self.viewer
        viewer.review_event = 10
        viewer.kernel32 = Mock()
        viewer.kernel32.WaitForSingleObject.side_effect = [258, 0]
        row_id = store.save(dict(original_text="One.", feedback="Bravo! Clear.", mode="CLI",
                                 result_file="sample.md"))
        with patch.object(viewer, "queue_alert") as queue, patch.object(viewer.root, "deiconify") as show:
            viewer.check_review_event()
            queue.assert_not_called()
            viewer.check_review_event()
            queue.assert_called_once()
            self.assertEqual(queue.call_args.args[0]["id"], row_id)
            viewer.poll()
            queue.assert_called_once()
            show.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows speech worker")
    def test_viewer_warms_once_without_blocking_tk_then_closes_the_session(self):
        viewer = self.viewer
        warming, release = Event(), Event()
        session = voice.WindowsVoice()

        def warm():
            warming.set()
            release.wait(timeout=3)

        def loop():
            self.assertTrue(warming.wait(timeout=2))
            viewer.queue_alert()
            player.assert_not_called()
            release.set()
            viewer.speech_thread.join(timeout=2)
            player.assert_called_once_with(None, viewer.speech_events.put, session=session, cancel=viewer.voice_cancel)

        with patch.object(voice, "WindowsVoice", return_value=session), \
             patch.object(session, "warm_up", side_effect=warm) as prepare, \
             patch.object(session, "close") as close, patch.object(viewer.root, "mainloop", side_effect=loop), \
             patch.object(voice, "play_feedback", return_value=0) as player:
            viewer.run()
            prepare.assert_called_once()
            self.assertTrue(session.output.stopping.is_set())
            close.assert_called_once()

    def test_skipped_review_does_not_flash_and_failure_still_shows_text(self):
        viewer = self.viewer
        self._seed_history()
        with patch.object(voice, "play_feedback", side_effect=[0, 1]):
            viewer.show_alert(2)
            viewer.show_alert(4)
            skipped, failed = viewer.alerts
            for alert in (skipped, failed):
                alert.attributes("-alpha", 0)
            viewer.speech_thread.join(timeout=2)
            viewer.check_voice_result(skipped)
            self.assertNotIn(skipped, viewer.alerts)
            self.assertFalse(skipped.visible)
            viewer.speech_thread.join(timeout=2)
            self.assertFalse(failed.visible)
            viewer.check_voice_result(failed)
            self.assertTrue(failed.visible)
            self.assertEqual(failed.canvas.itemcget(failed.mode, "text"), "MUTE")
            self.assertIsNone(viewer.speech_thread)

    def test_beak_and_meter_follow_playback_even_after_a_delayed_ui_tick(self):
        viewer = self.viewer
        with patch.object(viewer, "stack_alerts"):
            viewer.queue_alert()
        alert = next(iter(viewer.alerts))
        alert.attributes("-alpha", 0)
        alert.stack(0)
        self.assertIsNone(alert.started)
        track = voice.SpeechMotion(bytes([3, 2, 1, 3, 0]), tracked=True)
        track.started -= 0.5
        alert.sync_speech(track)
        self.assertEqual(alert.bill.frame, 0)
        self.assertEqual(alert.started, track.started)
        for elapsed, level in [(0.005, 3), (0.025, 2), (0.065, 3), (0.085, 0)]:
            track.position = elapsed
            alert.after_cancel(alert.timer)
            alert.tick()
            self.assertEqual(alert.bill.frame, level)
            self.assertEqual(sum(alert.canvas.itemcget(bar, "fill") == alert.accent for bar in alert.meter),
                             5 * level)
        alert.finish_playback(failed=False)
        self.assertIsNone(alert.motion)
        self.assertEqual(alert.bill.frame, 0)

    def test_failed_synthesis_releases_the_waiting_popup(self):
        viewer = self.viewer
        with patch.object(viewer, "stack_alerts"):
            viewer.queue_alert()
        alert = next(iter(viewer.alerts))
        alert.attributes("-alpha", 0)
        alert.stack(0)
        alert.finish_playback(failed=True)
        self.assertTrue(alert.visible)
        self.assertIsNotNone(alert.started)
        self.assertEqual(alert.canvas.itemcget(alert.mode, "text"), "MUTE")

    def test_feedback_popups_show_a_meter_and_dismiss_on_click_without_buttons(self):
        viewer = self.viewer
        cases = [
            ("PRAISE", "Hello.", "Hello.", "Bravo! Clear and direct."),
            ("CORRECTION", self.original, self.suggestion, "Careful. Use flies here."),
            ("NO TIP", self.original, "", ""),
        ]
        with patch.object(viewer, "stack_alerts"):
            for i, (_, original, suggestion, tip) in enumerate(cases):
                viewer.queue_alert(dict(id=i, original_text=original, suggestion=suggestion, tip=tip))
            self.assertEqual(len({alert.accent for alert in viewer.alerts}), len(cases))
            for alert, (label, _, _, _) in zip(list(viewer.alerts), cases):
                # Tk delivers pointer events only after the canvas has been mapped.
                alert.attributes("-alpha", 0)
                alert.stack(0)
                self.assertFalse(alert.visible)
                alert.sync_speech(voice.SpeechMotion(bytes([0, 2, 0])))
                viewer.root.update()
                self.assertIn(label, [alert.canvas.itemcget(item, "text") for item in alert.canvas.find_all()
                                      if alert.canvas.type(item) == "text"])
                self.assertEqual(alert.winfo_children(), [alert.canvas])
                alert.show_level(2)
                self.assertTrue(any(alert.canvas.itemcget(bar, "fill") == alert.accent for bar in alert.meter))
                alert.canvas.event_generate("<Button-1>", x=40, y=40)
                self.assertNotIn(alert, viewer.alerts)

    def test_no_tip_popup_shows_the_filler_without_exposing_the_original(self):
        viewer = self.viewer
        with patch.object(viewer, "stack_alerts"):
            viewer.queue_alert(dict(id=1, original_text=self.original, suggestion="", tip=""))
            canvas = next(iter(viewer.alerts)).canvas
            texts = [canvas.itemcget(item, "text") for item in canvas.find_all() if canvas.type(item) == "text"]
            self.assertIn(store.NO_TIP_MESSAGE, texts)
            self.assertNotIn("A crane fly.", " ".join(texts))
