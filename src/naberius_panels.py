"""Local viewer controls for finding, reviewing and practicing saved writing."""

from __future__ import annotations

import calendar
import sqlite3
import sys
import tkinter as tk
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from tkinter import ttk

from naberius_alert import BADGES, BONE
from naberius_history import (HistoryFilter, PAGE_SIZE, VERDICTS, changes, periods, practice_cards,
                              short_corrections)
from naberius_store import CATEGORIES, ReviewCounts, connect, review_statistics, set_category, set_rating

BACKGROUND = "#141518"
PAPER = "#1d1f23"
HEADER = "#25272c"
CONTROL = "#32353b"
TEXT = "#efebe3"
SECONDARY = "#bcbec7"
SELECTION = "#3b4558"
CORAL = "#ff806d"


def set_window_icon(window: tk.Tk | tk.Toplevel, emblem: tk.PhotoImage | None = None) -> None:
    """Install the default on the viewer and the small Windows icon on every popup."""
    if sys.platform == "win32":
        try:
            icon = str(Path(__file__).with_name("naberius.ico"))
            if emblem is not None:
                window.iconbitmap(default=icon)
            # Tk's class default can leave the old small title-bar icon in place.
            window.iconbitmap(icon)
            return
        except tk.TclError:
            pass
    if emblem is not None:
        try:
            icon = tk.PhotoImage(master=window, file=str(Path(__file__).with_name("naberius.png")))
            window.iconphoto(True, icon, emblem)
        except tk.TclError:
            window.iconphoto(True, emblem)


def field(parent, viewer, **kwargs) -> tk.Entry:
    return tk.Entry(parent, font=viewer.ui_font, bg=CONTROL, fg=TEXT, insertbackground=TEXT,
                    selectbackground=SELECTION, selectforeground=BONE, relief="flat", highlightthickness=1,
                    highlightbackground=CONTROL, highlightcolor=CORAL, **kwargs)


def menu(parent) -> tk.Menu:
    return tk.Menu(parent, tearoff=False, bg=HEADER, fg=TEXT, activebackground=SELECTION,
                   activeforeground=BONE, relief="flat", bd=1)


class FindHistory(tk.Toplevel):
    def __init__(self, viewer) -> None:
        super().__init__(viewer.root)
        self.withdraw()
        self.viewer = viewer
        px = viewer.px
        self.title("Find in history")
        self.configure(bg=PAPER, padx=px(20), pady=px(14))
        self.transient(viewer.root)
        self.resizable(False, False)
        filters = viewer.filters

        def label(row, caption):
            tk.Label(self, text=caption, bg=PAPER, fg=SECONDARY, font=viewer.ui_font,
                     anchor="w").grid(row=row, column=0, sticky="w", padx=(0, px(18)), pady=px(7))

        def options(row, choices, selected, all_text):
            labels = {"": all_text, **choices}
            value = tk.StringVar(self, labels[selected])
            chooser = ttk.Menubutton(self, textvariable=value, style="Picker.TMenubutton")
            items = menu(chooser)
            for caption in labels.values():
                items.add_radiobutton(label=caption, variable=value, value=caption)
            chooser.configure(menu=items)
            chooser.grid(row=row, column=1, sticky="ew", pady=px(4))
            return lambda: next(k for k, v in labels.items() if v == value.get())

        label(0, "Text or #ID")
        self.query = field(self, viewer, width=34)
        self.query.grid(row=0, column=1, sticky="ew", ipady=px(5))
        self.query.insert(0, filters.query)
        tk.Label(self, text="Search the original, suggestion and spoken tip.", bg=PAPER,
                 fg=SECONDARY, font=(viewer.family, -px(13))).grid(row=1, column=1, sticky="w", pady=(0, px(6)))
        label(2, "Feedback")
        self.verdict = options(2, VERDICTS, filters.verdict, "All feedback")
        label(3, "Category")
        self.category = options(3, CATEGORIES, filters.category, "All categories")
        label(4, "Local dates")
        dates = tk.Frame(self, bg=PAPER)
        dates.grid(row=4, column=1, sticky="ew")
        self.start, self.end = (field(dates, viewer, width=12) for _ in range(2))
        self.start.pack(side="left", fill="x", expand=True, ipady=px(5))
        tk.Label(dates, text=" to ", bg=PAPER, fg=SECONDARY, font=viewer.ui_font).pack(side="left")
        self.end.pack(side="left", fill="x", expand=True, ipady=px(5))
        for box, day in ((self.start, filters.start), (self.end, filters.end)):
            if day:
                box.insert(0, day.isoformat())
        self.hint = tk.Label(self, text="YYYY-MM-DD. Leave dates blank for all time.", bg=PAPER,
                             fg=SECONDARY, font=(viewer.family, -px(13)))
        self.hint.grid(row=5, column=0, columnspan=2, sticky="e", pady=(0, px(14)))
        buttons = tk.Frame(self, bg=PAPER)
        buttons.grid(row=6, column=0, columnspan=2, sticky="ew")
        ttk.Button(buttons, text="Clear all", command=lambda: self.apply(HistoryFilter())).pack(side="left")
        ttk.Button(buttons, text="Show results", command=self.search).pack(side="right")
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=px(7))
        self.bind("<Escape>", lambda _: self.destroy())
        self.bind("<Return>", lambda _: self.search())
        center(self, viewer.root)
        self.query.focus_set()
        self.query.select_range(0, "end")

    def search(self) -> None:
        def parse(box):
            raw = box.get().strip()
            if not raw:
                return None
            try:
                return date.fromisoformat(raw)
            except ValueError:
                box.focus_set()
                raise ValueError("Use a valid date in YYYY-MM-DD format.") from None

        try:
            filters = HistoryFilter(self.query.get().strip(), self.verdict(), self.category(),
                                    parse(self.start), parse(self.end))
        except ValueError as exc:
            self.hint.configure(text=str(exc), fg=CORAL)
            return
        self.apply(filters)

    def apply(self, filters: HistoryFilter) -> None:
        self.destroy()
        self.viewer.open_history(filters)


class HistoryTools(tk.Frame):
    """Compact actions on the right of the tab strip, separate from Delete."""
    def __init__(self, viewer) -> None:
        super().__init__(viewer.tabs, bg=BACKGROUND)
        self.viewer = viewer
        self.dialog = None
        self.pager = tk.Frame(self, bg=BACKGROUND)
        self.prev = ttk.Button(self.pager, text="‹", command=lambda: self.move(-1), style="Strip.TButton")
        self.prev.pack(side="left")
        self.page = tk.Label(self.pager, bg=BACKGROUND, fg=SECONDARY, font=viewer.ui_font)
        self.page.pack(side="left")
        self.next = ttk.Button(self.pager, text="›", command=lambda: self.move(1), style="Strip.TButton")
        self.next.pack(side="left")
        self.find_button = ttk.Button(self, text="Find…", command=self.find, style="Strip.TButton")
        self.clear = ttk.Button(self, text="Clear", command=lambda: viewer.open_history(HistoryFilter()),
                                style="Strip.TButton")
        self.review = ttk.Menubutton(self, text="Rate tip", style="Strip.TMenubutton", width=0)
        self.options = menu(self.review)
        self.menu_target = None
        self.options.configure(postcommand=self._capture_target)
        self.review.configure(menu=self.options)
        self.review.pack(side="right")
        self.find_button.pack(side="right", padx=viewer.px(5))
        self.rating = tk.StringVar(self)
        self.category = tk.StringVar(self)
        self.options.add_radiobutton(label="Helpful", value="helpful", variable=self.rating,
                                     command=lambda: self.rate("helpful"))
        self.options.add_radiobutton(label="Disputed (exclude from rates)", value="disputed",
                                     variable=self.rating, command=lambda: self.rate("disputed"))
        self.options.add_radiobutton(label="Unrated", value="", variable=self.rating,
                                     command=lambda: self.rate(None))
        self.options.add_separator()
        self.categories = menu(self.options)
        self.options.add_cascade(label="Change category", menu=self.categories)
        self.categories.add_radiobutton(label="Original category", value="", variable=self.category,
                                        command=lambda: self.categorize(None))
        for key, title in CATEGORIES.items():
            self.categories.add_radiobutton(label=title, value=key, variable=self.category,
                                            command=lambda k=key: self.categorize(k))
        viewer.root.bind("<Control-f>", self.find)
        viewer.listing.bind("<Button-3>", self.context)
        viewer.listing.bind("<Shift-F10>", self.context)

    def _capture_target(self) -> None:
        self.menu_target = self.viewer.listing.selection()

    def find(self, _event=None) -> None:
        if self.viewer.settings_page is not None:
            return
        if self.dialog and self.dialog.winfo_exists():
            self.dialog.lift()
            self.dialog.query.focus_set()
        else:
            self.dialog = FindHistory(self.viewer)

    def context(self, event) -> str:
        listing = self.viewer.listing
        if event.num == 3:
            item = listing.identify_row(event.y)
            if not item:
                return "break"
            listing.selection_set(item)
            listing.focus(item)
            x, y = event.x_root, event.y_root
        else:
            selected = listing.selection()
            if len(selected) != 1:
                return "break"
            listing.see(selected[0])
            bounds = listing.bbox(selected[0])
            if not bounds:
                return "break"
            x = listing.winfo_rootx() + 50
            y = listing.winfo_rooty() + bounds[1]
        self.viewer.show_selected()
        try:
            self.options.tk_popup(x, y)
        finally:
            self.options.grab_release()
        return "break"

    def update_page(self, total: int) -> None:
        number = self.viewer.page_number
        pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
        self.page.configure(text=f" {number + 1}/{pages} ")
        self.prev.configure(state="normal" if number else "disabled")
        self.next.configure(state="normal" if number < pages - 1 else "disabled")
        if pages > 1:
            self.pager.pack(side="left", padx=(0, self.viewer.px(6)))
        else:
            self.pager.pack_forget()
        if self.viewer.filters != HistoryFilter():
            self.find_button.configure(text="Filtered…")
            self.clear.pack(side="right")
        else:
            self.clear.pack_forget()
            self.find_button.configure(text="Find…")

    def move(self, step: int) -> None:
        self.viewer.page_number += step
        self.viewer.refresh(select_latest=True)

    def selection(self, count: int, row: sqlite3.Row | None) -> None:
        self.review.configure(state="normal" if count == 1 and row else "disabled")
        if count != 1 or not row:
            self.review.configure(text="Rate tip")
            return
        self.rating.set(row["rating"] or "")
        self.category.set(row["category_override"] or "")
        self.review.configure(text=self.rating.get().capitalize() or "Rate tip")
        is_correction = row["verdict"] == "CORRECTION"
        self.options.entryconfigure("Change category", state="normal" if is_correction else "disabled")
        source = CATEGORIES.get(row["category"], "Uncategorized")
        self.categories.entryconfigure(0, label="Original · " + source)

    def rate(self, rating: str | None) -> None:
        self._save(set_rating, rating)

    def categorize(self, category: str | None) -> None:
        self._save(set_category, category)

    def _save(self, action, value: str | None) -> None:
        viewer = self.viewer
        selected = viewer.listing.selection()
        target, self.menu_target = self.menu_target, None
        if len(selected) != 1 or (target is not None and selected != target):
            self.selection(len(selected), viewer.displayed_row)
            viewer.status.set("Selection changed. Reopen the rating menu.")
            return
        try:
            changed = action(int(selected[0]), value)
        except (sqlite3.Error, ValueError):
            self.selection(1, viewer.displayed_row)
            viewer.status.set("The change could not be saved.")
            return
        viewer.displayed_id = None
        viewer.refresh()
        viewer.status.set(f"Saved for #{selected[0]}." if changed else "This review is no longer available.")


def center(window: tk.Toplevel, root: tk.Tk) -> None:
    set_window_icon(window)
    window.update_idletasks()
    x = root.winfo_rootx() + (root.winfo_width() - window.winfo_reqwidth()) // 2
    y = root.winfo_rooty() + (root.winfo_height() - window.winfo_reqheight()) // 2
    window.geometry(f"{x:+}{y:+}")
    if root.attributes("-alpha") == 0:
        window.attributes("-alpha", 0)
    window.deiconify()


class PracticeWindow(tk.Toplevel):
    """A private, in-memory quiz. Only the writer chooses whether to open a review."""
    def __init__(self, viewer, cards) -> None:
        super().__init__(viewer.root)
        self.withdraw()
        self.viewer, self.cards = viewer, cards
        self.position = self.matched = 0
        px = viewer.px
        self.title("Naberius | Practice")
        self.transient(viewer.root)
        self.configure(bg=PAPER, padx=px(18), pady=px(12))
        self.resizable(False, False)
        self.heading = tk.Label(self, bg=PAPER, fg=CORAL, font=viewer.small_caps, anchor="w")
        self.heading.pack(fill="x")
        tk.Label(self, text="Which version matches the saved correction?", bg=PAPER, fg=BONE, anchor="w",
                 font=(viewer.family, -px(18), "bold")).pack(fill="x", pady=(px(4), px(10)))
        self.options = []
        for i in range(2):
            answer = tk.Button(self, font=(viewer.family, -px(16)), fg=TEXT, bg=CONTROL,
                               relief="flat", anchor="w", justify="left", wraplength=px(520),
                               activeforeground=BONE, activebackground=SELECTION, cursor="hand2",
                               padx=px(12), pady=px(8), highlightthickness=1, highlightcolor=CORAL,
                               highlightbackground=PAPER, command=lambda n=i: self.choose(n))
            answer.pack(fill="x", pady=px(3))
            self.options.append(answer)
            self.bind(str(i + 1), lambda _, n=i: self.choose(n))
        self.explanation = tk.Label(self, font=viewer.ui_font, bg=PAPER, fg=SECONDARY,
                                    justify="left", anchor="w", wraplength=px(545))
        self.explanation.pack(fill="x", pady=px(9))
        buttons = tk.Frame(self, bg=PAPER, width=px(558), height=px(38))
        buttons.pack_propagate(False)
        buttons.pack(fill="x")
        self.open = ttk.Button(buttons, command=self.review)
        self.open.pack(side="left")
        self.next = ttk.Button(buttons, text="Next", command=self.advance)
        self.next.pack(side="right")
        ttk.Button(buttons, text="Close", command=self.destroy).pack(side="right", padx=px(6))
        self.bind("<Escape>", lambda _: self.destroy())
        self.bind("<Return>", lambda _: self.advance())
        self.present()
        center(self, viewer.root)
        self.grab_set()
        self.focus_set()

    def present(self) -> None:
        self.answered = False
        row_id, first, second, _, _ = self.cards[self.position]
        self.heading.configure(text=f"PRACTICE   {self.position + 1} / {len(self.cards)}")
        for i, text in enumerate((first, second)):
            self.options[i].configure(text=f"{i + 1}    {text}", state="normal", fg=TEXT, bg=CONTROL)
        self.open.configure(text=f"Open #{row_id}")
        self.explanation.configure(text="Choose 1 or 2. Practice stays on this computer and does not affect your rate.")
        self.next.configure(state="disabled", text="Finish" if self.position + 1 == len(self.cards) else "Next")

    def choose(self, choice: int) -> None:
        if self.answered:
            return
        self.answered = True
        _, _, _, correct, lesson = self.cards[self.position]
        self.matched += int(choice == correct)
        for i, button in enumerate(self.options):
            button.configure(state="disabled", disabledforeground=BONE if i == correct else SECONDARY,
                             bg="#204535" if i == correct else HEADER)
        self.heading.configure(text=f"ANSWER {correct + 1}   ·   {self.matched} OF {self.position + 1} MATCHED")
        self.explanation.configure(text=lesson)
        self.next.configure(state="normal")
        self.next.focus_set()

    def advance(self) -> None:
        if self.answered:
            self.position += 1
            if self.position == len(self.cards):
                self.destroy()
            else:
                self.present()

    def review(self) -> None:
        row_id = self.cards[self.position][0]
        self.destroy()
        self.viewer.open_history(HistoryFilter(query=f"#{row_id}"))


class StatisticsPage(tk.Frame):
    """A local calendar of saved prompts. Only the counts survive a refresh."""

    # Empty cells use PAPER. Nonempty days are also labelled with their exact values.
    COUNTS = ("#273e49", "#22505e", "#1c6069", "#166f71", "#0c7d71")
    RATES = ("#77452f", "#73562e", "#595d47", "#2b6954", "#187b58")

    def __init__(self, viewer) -> None:
        super().__init__(viewer.tabs, bg=BACKGROUND)
        self.viewer = viewer
        px = viewer.px
        self.today = self.selected = date.today()
        self.total = ReviewCounts()
        self.daily: dict[date, ReviewCounts] = {}
        self.cells: dict[date, tuple[int, int, int, int]] = {}
        self.category_counts: dict[str, int] = {}
        self.category_focus: int | None = None
        self.metric = tk.StringVar(self, "prompts")
        self.all_time = False

        summary = tk.Frame(self, bg=BACKGROUND)
        summary.pack(fill="x")
        self.values = []
        for index, label in enumerate(("ALL PROMPTS", "CORRECT RATE", "PRAISE", "CORRECTION", "NO TIP", "DISPUTED")):
            summary.columnconfigure(index, weight=1, uniform="metric")
            panel = tk.Frame(summary, bg=PAPER, pady=px(5))
            panel.grid(row=0, column=index, sticky="ew", padx=(px(2) if index else 0, 0))
            color = BADGES[label][0] if label in BADGES else SECONDARY
            tk.Label(panel, text=label, font=viewer.small_caps, fg=color, bg=PAPER, bd=0).pack()
            value = tk.Label(panel, text="N/A", font=(viewer.family, -px(23), "bold"),
                             fg=TEXT, bg=PAPER, bd=0)
            value.pack()
            self.values.append(value)
            if label != "CORRECT RATE":
                verdict = "" if label == "ALL PROMPTS" else label
                for widget in (panel, *panel.winfo_children()):
                    widget.configure(cursor="hand2")
                    widget.bind("<Button-1>", lambda _, v=verdict: viewer.open_history(HistoryFilter(verdict=v)))

        bar = self.bar = tk.Frame(self, bg=BACKGROUND)
        bar.pack(fill="x", pady=px(8))
        self.previous = ttk.Button(bar, text="◀", width=2, command=lambda: self.change_month(-1))
        self.previous.pack(side="left")
        self.month = tk.Label(bar, width=16, bg=BACKGROUND, fg=BONE,
                              font=(viewer.family, -px(16), "bold"))
        self.month.pack(side="left")
        self.next = ttk.Button(bar, text="▶", width=2, command=lambda: self.change_month(1))
        self.next.pack(side="left")
        self.period = ttk.Button(bar, text="Today", command=self.change_period)
        self.period.pack(side="left", padx=px(8))
        for key, name in (("categories", "Categories"), ("rate", "Correct rate"), ("prompts", "Prompt count")):
            ttk.Radiobutton(bar, text=name, value=key, variable=self.metric, style="Metric.Toolbutton",
                            command=self.draw).pack(side="right", padx=(px(2), 0))

        footer = tk.Frame(self, bg=BACKGROUND)
        footer.pack(side="bottom", fill="x", pady=(px(6), 0))
        tk.Label(footer, text="Local dates   ·   Rate = praise ÷ (praise + corrections)", font=viewer.ui_font,
                 bg=BACKGROUND, fg=SECONDARY).pack(side="left")
        self.legend = tk.Frame(footer, bg=BACKGROUND)
        self.legend.pack(side="right")
        self.high = tk.Label(self.legend, font=viewer.ui_font, bg=BACKGROUND, fg=SECONDARY)
        self.high.pack(side="right")
        self.samples = []
        for _ in self.COUNTS:
            swatch = tk.Frame(self.legend, width=px(13), height=px(13))
            swatch.pack(side="right", padx=px(2))
            self.samples.insert(0, swatch)
        self.low = tk.Label(self.legend, font=viewer.ui_font, bg=BACKGROUND, fg=SECONDARY)
        self.low.pack(side="right")
        self.detail = tk.Label(self, bg=HEADER, fg=TEXT, font=viewer.ui_font, anchor="w",
                               padx=px(12), pady=px(6), width=1)
        self.detail.pack(side="bottom", fill="x", pady=(px(6), 0))
        self.grid_view = canvas = tk.Canvas(self, bg=BACKGROUND, width=1, height=1, takefocus=True,
                                            highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        canvas.bind("<Configure>", self.draw)
        canvas.bind("<Motion>", self.hover)
        canvas.bind("<Leave>", lambda _: self.describe(self.selected))
        canvas.bind("<Button-1>", self.click)
        canvas.bind("<Return>", lambda _: self.open_selected())
        for key, step in (("Left", -1), ("Right", 1), ("Up", -7), ("Down", 7)):
            canvas.bind(f"<{key}>", lambda _, n=step: self.move(n))
        canvas.bind("<Home>", lambda _: self.select(self.today))

    def compact(self, enabled: bool) -> None:
        px = self.viewer.px
        self.bar.pack_configure(pady=px(3 if enabled else 8))
        self.detail.configure(pady=px(2 if enabled else 6))
        for value in self.values:
            value.master.configure(pady=px(1 if enabled else 5))
            value.configure(font=(self.viewer.family, -px(17 if enabled else 23), "bold"))

    @staticmethod
    def rate(counts: ReviewCounts) -> str:
        value = counts.correct_rate
        return "N/A" if value is None else f"{value:.1%}"

    def reload(self) -> None:
        try:
            with closing(connect()) as connection:
                connection.execute("BEGIN")
                self.total, self.daily = review_statistics(connection)
        except sqlite3.Error:
            self.detail.configure(text="Could not load statistics. Press F5 to try again.")
            return
        now = date.today()
        if self.selected == self.today:
            self.selected = now
        self.today = now
        totals = self.total
        for widget, value in zip(self.values, (totals.prompts, self.rate(totals), totals.praise,
                                               totals.corrections, totals.no_tip, totals.disputed)):
            widget.configure(text=f"{value:,}" if isinstance(value, int) else value)
        self.draw()

    def select(self, day: date) -> None:
        self.selected = min(day, self.today)
        self.all_time = False
        self.draw()
        self.grid_view.focus_set()

    def change_period(self) -> None:
        if self.metric.get() == "categories":
            self.all_time = not self.all_time
            self.draw()
        else:
            self.select(self.today)

    def move(self, days: int) -> None:
        if self.metric.get() == "categories":
            if abs(days) == 7:
                index = self.category_focus if self.category_focus is not None else (-1 if days > 0 else 0)
                self.category_focus = (index + (1 if days > 0 else -1)) % len(CATEGORIES)
                self.draw()
            elif not self.all_time:
                self.change_month(days)
            return
        self.select(date.fromordinal(max(1, self.selected.toordinal() + days)))

    def change_month(self, step: int) -> None:
        first = self.selected.replace(day=1)
        target = (first + timedelta(days=32 if step > 0 else -1)).replace(day=1)
        self.select(self.today if target == self.today.replace(day=1) else target)

    def draw(self, _event: tk.Event | None = None) -> None:
        viewer, canvas = self.viewer, self.grid_view
        px = viewer.px
        first = self.selected.replace(day=1)
        categories = self.metric.get() == "categories"
        if not categories:
            self.all_time = False
            self.category_focus = None
        self.period.configure(text=("By month" if self.all_time else "All time") if categories else "Today")
        self.month.configure(text="All time" if self.all_time else first.strftime("%B %Y"))
        self.previous.configure(state="disabled" if self.all_time or first == date.min else "normal")
        self.next.configure(state="disabled" if self.all_time or first == self.today.replace(day=1) else "normal")
        offset, days = calendar.monthrange(first.year, first.month)
        dates = (first.replace(day=i) for i in range(1, days + 1))
        counts = {day: self.daily.get(day, ReviewCounts()) for day in dates}
        canvas.delete("all")
        self.cells.clear()
        if categories:
            self.legend.pack_forget()
            self.draw_categories([self.total] if self.all_time else list(counts.values()))
            return
        if not self.legend.winfo_manager():
            self.legend.pack(side="right")
        peak = max(item.prompts for item in counts.values())
        rate = self.metric.get() == "rate"
        colors = self.RATES if rate else self.COUNTS
        self.low.configure(text="0%" if rate else "Fewer")
        self.high.configure(text="100%" if rate else "More")
        for swatch, color in zip(self.samples, colors):
            swatch.configure(bg=color)

        self.describe(self.selected)
        width, height = canvas.winfo_width(), canvas.winfo_height()
        top = px(22)
        if width <= 1 or height <= top:
            return
        rows = (offset + days + 6) // 7
        row_height = (height - top) / rows
        gap = px(2 if row_height < px(32) else 4)
        pad = px(6 if width < px(850) else 10)
        size = min(px(viewer.reading_size), int(row_height - gap - px(4)), int(width / 49))
        number = (viewer.family, -max(px(11), size), "bold")
        for col, day in enumerate(("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")):
            canvas.create_text((col + .5) * width / 7, top // 2, text=day, fill=SECONDARY,
                               font=viewer.small_caps)
        for day, count in counts.items():
            row, col = divmod(offset + day.day - 1, 7)
            x = round(col * width / 7)
            y = top + round(row * row_height)
            right = round((col + 1) * width / 7) - gap
            bottom = top + round((row + 1) * row_height) - gap
            color, value = PAPER, ""
            if day <= self.today:
                self.cells[day] = (x, y, right, bottom)
                if count.prompts:
                    fraction = count.correct_rate if rate else count.prompts / peak
                    color = CONTROL if fraction is None else colors[round(fraction * (len(colors) - 1))]
                    value = self.rate(count) if rate else f"{count.prompts:,}"
            else:
                color = "#191a1d"
            current = day == self.selected
            canvas.create_rectangle(x + 1, y + 1, right, bottom, fill=color, width=px(2),
                                    outline=CORAL if current else "")
            mid = (y + bottom) // 2
            offset_y = max(0, (bottom - y - px(34)) // 4)
            label = TEXT if value else SECONDARY if day <= self.today else "#797c86"
            canvas.create_text(x + pad, mid - offset_y, text=day.day, font=viewer.small_caps,
                               anchor="w", fill=label)
            if value:
                canvas.create_text(right - pad, mid + offset_y, text=value, font=number, fill="#ffffff", anchor="e")

    def draw_categories(self, rows: list[ReviewCounts]) -> None:
        canvas, viewer = self.grid_view, self.viewer
        px = viewer.px
        canvas.configure(cursor="")
        corrections = sum(row.corrections for row in rows)
        counts = self.category_counts = {key: sum(row.categories[key] for row in rows) for key in CATEGORIES}
        tagged = sum(counts.values())
        if not corrections:
            note = "No corrections in this period."
        elif not tagged:
            note = "Earlier reviews have no labels. New corrections will appear here."
        else:
            note = f"{tagged:,} of {corrections:,} corrections categorized. Select a bar to review the writing."
        self.detail.configure(text=note)
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width <= 1 or height <= 1:
            return
        step = height / len(counts)
        font = (viewer.family, -px(14 if width < px(850) else min(viewer.reading_size, 19)))
        start = px(224 if width < px(850) else 285)
        end = width - px(155)
        half = max(1, min(px(10), int(step * .18)))
        for index, (key, label) in enumerate(CATEGORIES.items()):
            y = round((index + .5) * step)
            number = counts[key]
            share = number / tagged if tagged else 0
            canvas.create_rectangle(0, round(index * step), width, round((index + 1) * step) - px(3),
                                    fill=PAPER, outline=CORAL if index == self.category_focus else "")
            canvas.create_text(px(14), y, text=label, anchor="w", font=font, fill=TEXT)
            canvas.create_rectangle(start, y - half, end, y + half, fill=CONTROL, outline="")
            if number:
                canvas.create_rectangle(start, y - half, start + max(1, round((end - start) * share)),
                                        y + half, fill=BADGES["CORRECTION"][0], outline="")
            canvas.create_text(width - px(99), y, text=f"{number:,}", anchor="e", font=font, fill=TEXT)
            canvas.create_text(width - px(14), y, text=f"{share:.1%}" if tagged else "N/A",
                               anchor="e", font=font, fill=SECONDARY)

    def day_at(self, event: tk.Event) -> date | None:
        for day, (left, top, right, bottom) in self.cells.items():
            if left <= event.x <= right and top <= event.y <= bottom:
                return day
        return None

    def hover(self, event: tk.Event) -> None:
        if not self.cells:
            key = self.category_at(event)
            self.grid_view.configure(cursor="hand2" if self.category_counts.get(key) else "")
            return
        day = self.day_at(event)
        self.grid_view.configure(cursor="hand2" if day else "")
        self.describe(day or self.selected)

    def click(self, event: tk.Event) -> None:
        if self.metric.get() == "categories":
            key = self.category_at(event)
            if key:
                self.category_focus = list(CATEGORIES).index(key)
                self.grid_view.focus_set()
                self.draw()
                self.open_selected()
            return
        day = self.day_at(event)
        if day:
            self.select(day)
            self.open_selected()

    def category_at(self, event: tk.Event) -> str | None:
        index = event.y * len(CATEGORIES) // max(1, self.grid_view.winfo_height())
        return list(CATEGORIES)[index] if 0 <= index < len(CATEGORIES) else None

    def open_selected(self) -> None:
        if self.metric.get() == "categories":
            if self.category_focus is None:
                return
            category = list(CATEGORIES)[self.category_focus]
            if not self.category_counts.get(category):
                return
            first = last = None
            if not self.all_time:
                first = self.selected.replace(day=1)
                last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
            self.viewer.open_history(HistoryFilter(category=category, start=first, end=last))
        elif self.selected in self.daily:
            self.viewer.open_history(HistoryFilter(start=self.selected, end=self.selected))

    def describe(self, day: date) -> None:
        if self.metric.get() == "categories":
            return
        counts = self.daily.get(day, ReviewCounts())
        text = day.strftime("%a %d %b %Y")
        if counts.prompts:
            noun = "prompt" if counts.prompts == 1 else "prompts"
            text += (f"  ·  {counts.prompts:,} {noun}  ·  {counts.praise:,} praise"
                     f"  ·  {counts.corrections:,} corrected  ·  {counts.no_tip:,} no tip")
            if counts.disputed:
                text += f"  ·  {counts.disputed:,} disputed"
            text += f"  ·  Rate {self.rate(counts)}"
        elif self.total.prompts:
            text += "   ·   No saved prompts"
        else:
            text += "   ·   Send a prompt in Codex to see your first review here."
        self.detail.configure(text=text)


class ProgressPage(tk.Frame):
    def __init__(self, viewer) -> None:
        super().__init__(viewer.tabs, bg=BACKGROUND)
        self.viewer = viewer
        self.today = date.today()
        self.days = tk.IntVar(self, 7)
        self.period = None
        self.examples = []
        self.quiz = None
        px = viewer.px
        top = self.top = tk.Frame(self, bg=BACKGROUND)
        top.pack(fill="x", pady=(0, px(10)))
        for n in (7, 30):
            ttk.Radiobutton(top, text=f"{n} days", value=n, variable=self.days, style="Metric.Toolbutton",
                            command=self.reload).pack(side="left", padx=(0, px(2)))
        self.practice_button = ttk.Button(top, text="Practice", command=self.practice, state="disabled")
        self.practice_button.pack(side="right")
        self.range = tk.Label(top, font=viewer.ui_font, bg=BACKGROUND, fg=SECONDARY, width=1)
        self.range.pack(side="left", fill="x", expand=True)
        stats = tk.Frame(self, bg=BACKGROUND)
        stats.pack(fill="x")
        self.summary = []
        for i, title in enumerate(("CORRECT RATE", "PROMPTS", "ACTIVE DAYS")):
            stats.columnconfigure(i, weight=1, uniform="summary")
            card = tk.Frame(stats, bg=PAPER, pady=px(12))
            card.grid(row=0, column=i, sticky="ew", padx=(px(3) if i else 0, 0))
            tk.Label(card, text=title, fg=SECONDARY, bg=PAPER, font=viewer.small_caps).pack()
            value = tk.Label(card, fg=TEXT, bg=PAPER, font=(viewer.family, -px(26), "bold"))
            value.pack()
            note = tk.Label(card, fg=SECONDARY, bg=PAPER, font=viewer.ui_font)
            note.pack()
            self.summary.append((value, note))
        bar = self.bar = tk.Frame(self, bg=BACKGROUND)
        bar.pack(fill="x", pady=(px(16), px(8)))
        tk.Label(bar, text="Common changes", font=(viewer.family, -px(17), "bold"),
                 bg=BACKGROUND, fg=BONE).pack(side="left")
        self.review = ttk.Button(bar, text="View period", style="Strip.TButton", command=lambda: self.open())
        self.review.pack(side="right")
        self.focus_button = ttk.Button(bar, style="Strip.TButton", command=self.focus_category)
        self.focus_button.pack(side="right", padx=px(6))
        self.table = tk.Frame(self, bg=BACKGROUND)
        self.table.pack(fill="both", expand=True)
        self.table.columnconfigure(0, weight=1)
        self.lines = []
        for i in range(4):
            self.table.rowconfigure(i, weight=1, uniform="changes")
            line = tk.Frame(self.table, bg=PAPER, cursor="hand2", takefocus=True,
                            highlightthickness=1, highlightcolor=CORAL, highlightbackground=PAPER)
            line.grid(row=i, column=0, sticky="nsew", pady=(0, px(3)))
            line.columnconfigure(0, weight=1, uniform="word")
            line.columnconfigure(2, weight=1, uniform="word")
            line.rowconfigure(0, weight=1)
            labels = []
            for col, color in enumerate(("#ffc1bc", SECONDARY, "#a7f1c6", SECONDARY)):
                cell = tk.Label(line, width=1 if col % 2 == 0 else 3 if col == 1 else 13,
                                anchor="e" if col in (0, 3) else "w" if col == 2 else "center",
                                font=viewer.ui_font, bg=PAPER, fg=color)
                cell.grid(row=0, column=col, sticky="ew", padx=px(5))
                labels.append(cell)
            labels[1].configure(text="→")
            line.bind("<Return>", lambda _, idx=i: self.select_change(idx))
            for widget in (line, *labels):
                widget.bind("<Button-1>", lambda _, idx=i: self.select_change(idx))
            self.lines.append((line, labels))
        self.empty = tk.Label(self.table, fg=SECONDARY, font=viewer.ui_font, bg=PAPER)
        self.note = tk.Label(self, anchor="w", width=1, bg=BACKGROUND, fg=SECONDARY, font=viewer.ui_font)
        self.note.pack(fill="x", pady=(px(4), 0))

    def compact(self, enabled: bool) -> None:
        px = self.viewer.px
        self.top.pack_configure(pady=(0, px(4 if enabled else 10)))
        for _, labels in self.lines:
            for i in (0, 2):
                labels[i].configure(font=(self.viewer.family, -px(14 if enabled else 17)))
        self.bar.pack_configure(pady=(px(4 if enabled else 16), px(3 if enabled else 8)))
        for value, _ in self.summary:
            value.master.configure(pady=px(1 if enabled else 12))
            value.configure(font=(self.viewer.family, -px(17 if enabled else 26), "bold"))

    def reload(self) -> None:
        self.today = date.today()
        try:
            with closing(connect()) as db:
                db.execute("BEGIN")
                _, daily = review_statistics(db)
                current, previous = periods(daily, self.today, self.days.get())
                rows = short_corrections(db, current)
        except sqlite3.Error:
            self.note.configure(text="Could not open history. Press F5 to try again.")
            return
        self.period = current
        self.range.configure(text=f"{current.start:%d %b} to {current.end:%d %b}   vs   "
                                  f"{previous.start:%d %b} to {previous.end:%d %b}")
        rate, prior = current.counts.correct_rate, previous.counts.correct_rate
        if rate is None:
            comparison = "No graded prompts"
        elif prior is None:
            comparison = "No earlier grades"
        else:
            comparison = f"{(rate - prior) * 100:+.1f} pts from {prior:.1%}"
        values = (
            ("N/A" if rate is None else f"{rate:.1%}", comparison),
            (f"{current.counts.prompts:,}", f"{previous.counts.prompts:,} previously"),
            (f"{current.active_days} / {self.days.get()}", f"{previous.active_days} previously"),
        )
        for (value, note), (number, caption) in zip(self.summary, values):
            value.configure(text=number)
            note.configure(text=caption)
        self.review.configure(state="normal" if current.counts.prompts else "disabled")
        self.focus_button.pack_forget()
        if current.counts.categories:
            category, count = current.counts.categories.most_common(1)[0]
            self.focus_button.configure(text=f"Top category · {CATEGORIES[category]} ({count:,})")
            self.focus_button.pack(side="right", padx=self.viewer.px(6))
        self.examples = changes(rows)[:len(self.lines)]
        self.empty.grid_remove()
        for i, (line, labels) in enumerate(self.lines):
            if i >= len(self.examples):
                line.grid_remove()
                continue
            change = self.examples[i]
            line.grid()
            font = (self.viewer.family, -self.viewer.px(14 if self.viewer.compact else 17))
            labels[0].configure(text=change.before, font=font)
            labels[2].configure(text=change.after, font=font)
            count = len(change.ids)
            labels[3].configure(text=f"{count} review{'s' if count > 1 else ''}   ›")
        if not self.examples:
            self.empty.configure(text="No single word or phrase changes to show for this period.")
            self.empty.grid(row=0, column=0, rowspan=4, sticky="nsew")
        cards = practice_cards(rows)
        self.practice_button.configure(text=f"Practice ({len(cards)})" if cards else "Practice",
                                       state="normal" if cards else "disabled")
        self.note.configure(text="From up to 200 recent short corrections. Select a change to open its reviews."
                            if rows else "Short corrections from this period will appear here for local practice.")

    def open(self, category: str = "") -> None:
        if self.period:
            self.viewer.open_history(HistoryFilter(category=category, start=self.period.start, end=self.period.end))

    def focus_category(self) -> None:
        self.open(self.period.counts.categories.most_common(1)[0][0])

    def select_change(self, index: int) -> None:
        if index < len(self.examples):
            self.viewer.open_history(HistoryFilter(matches=self.examples[index].ids))

    def practice(self) -> None:
        if not self.period:
            return
        if self.quiz and self.quiz.winfo_exists():
            self.quiz.lift()
            return
        try:
            with closing(connect()) as db:
                cards = practice_cards(short_corrections(db, self.period))
        except sqlite3.Error:
            self.note.configure(text="Could not open practice. Press F5 to try again.")
            return
        if cards:
            self.quiz = PracticeWindow(self.viewer, cards)
        else:
            self.reload()


ACTIVITY = {
    "reviewing": "Waiting for review",
    "request_failed": "Model request failed",
    "invalid_reply": "No usable reply",
    "storage_failed": "Could not save review",
    "failed": "Review failed",
    "timed_out": "Review timed out",
    "pending": "Waiting for notification",
    "missed": "Saved, popup expired",
    "speaking": "Speaking",
    "completed": "Played",
    "dismissed": "Dismissed",
    "muted": "Shown silently",
    "audio_failed": "Speech failed",
    "interrupted": "Playback interrupted",
}


class ActivityWindow(tk.Toplevel):
    def __init__(self, viewer) -> None:
        super().__init__(viewer.root)
        self.withdraw()
        self.viewer = viewer
        self.title("Naberius | Recent activity")
        self.transient(viewer.root)
        self.configure(bg=PAPER)
        self.resizable(False, False)
        px = viewer.px
        body = tk.Frame(self, bg=PAPER, padx=px(16), pady=px(12))
        body.pack(fill="both", expand=True)
        tk.Label(body, text="Last 20 submissions in the past 24 hours", bg=PAPER, fg=BONE,
                 font=(viewer.family, -px(17), "bold")).pack(anchor="w", pady=(0, px(8)))
        holder = tk.Frame(body, bg=PAPER)
        holder.pack(fill="both", expand=True)
        self.list = ttk.Treeview(holder, columns=("time", "review", "status"), show="headings",
                                 height=5, selectmode="browse")
        for key, name, size in (("time", "LOCAL TIME", 130), ("review", "ID", 90), ("status", "STATUS", 245)):
            self.list.heading(key, text=name, anchor="w")
            self.list.column(key, width=px(size), stretch=True)
        viewer._scrollbar(holder, self.list)
        self.list.pack(fill="both", expand=True)
        self.list.bind("<<TreeviewSelect>>", self.select)
        self.list.bind("<Double-1>", self.open_review)
        self.list.bind("<Return>", self.open_review)
        controls = tk.Frame(body, bg=PAPER)
        controls.pack(fill="x", pady=(px(8), 0))
        self.info = tk.Label(controls, bg=PAPER, fg=SECONDARY, font=viewer.ui_font, anchor="w",
                             justify="left", wraplength=px(315))
        self.info.pack(side="left")
        self.open = ttk.Button(controls, text="Open review", command=self.open_review, state="disabled")
        self.open.pack(side="right")
        self.bind("<Escape>", lambda _: self.destroy())
        self.jobs = {}
        self.refresh(viewer.jobs)
        center(self, viewer.root)
        self.list.focus_set()

    def refresh(self, jobs: list[sqlite3.Row]) -> None:
        self.jobs = {str(job["id"]): job for job in jobs}
        selected = self.list.selection()
        self.list.delete(*self.list.get_children())
        for key, job in self.jobs.items():
            stamp = datetime.fromtimestamp(job["started_at"]).strftime("%H:%M:%S")
            review = f"#{job['feedback_id']}" if job["feedback_id"] else ""
            self.list.insert("", "end", iid=key, values=(stamp, review, ACTIVITY.get(job["status"], "Unknown")))
        if jobs:
            key = selected[0] if selected and selected[0] in self.jobs else next(iter(self.jobs))
            self.list.selection_set(key)
            self.list.focus(key)
            self.list.see(key)
        self.select()

    def select(self, _event=None) -> None:
        selection = self.list.selection()
        job = self.jobs.get(selection[0]) if selection else None
        self.open.configure(state="normal" if job and job["feedback_id"] else "disabled")
        if not job:
            text = "No recent activity."
        elif job["feedback_id"]:
            text = "Open the saved review to read or replay it."
        elif job["status"] == "reviewing":
            text = "Waiting for the tutor to finish."
        else:
            text = "No prompt was saved. Submit it again in Codex to retry."
        self.info.configure(text=text)

    def open_review(self, _event=None) -> None:
        selection = self.list.selection()
        if selection and (row_id := self.jobs[selection[0]]["feedback_id"]):
            self.destroy()
            self.viewer.open_history(HistoryFilter(query=f"#{row_id}"))
