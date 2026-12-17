"""Naberius history viewer and desktop feedback alert."""

from __future__ import annotations

import ctypes
import re
import sqlite3
import sys
import tkinter as tk
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread
from tkinter import font as tkfont, messagebox, ttk
from typing import TYPE_CHECKING

from naberius_alert import BADGES, BONE, CRANE, INK, BroadcastAlert, draw_badge, portrait, station_id
from naberius_history import HistoryFilter, diff_parts, history_page, layout_breaks
from naberius_panels import (BACKGROUND, CONTROL, CORAL, HEADER, PAPER, SECONDARY, SELECTION, TEXT,
                             ActivityWindow, HistoryTools, ProgressPage, StatisticsPage, set_window_icon)
from naberius_store import (CATEGORIES, connect, delete_feedback_batch, display_suggestion,
                            feedback_message, mark_delivery, pending_reviews, recent_activity)

if TYPE_CHECKING:
    from voice import SpeechMotion, WindowsVoice

if sys.platform == "win32":
    import naberius_settings as settings


BASE_SIZE = 17
HISTORY_COLUMNS = ("id", "category", "preview", "time", "mode")


def pixel_icon(root: tk.Tk, rows: tuple[str, ...], color: str, scale: int) -> tk.PhotoImage:
    """Use the broadcast's pixel symbols on the quieter viewer controls."""
    image = tk.PhotoImage(master=root, width=len(rows[0]), height=len(rows))
    for y, row in enumerate(rows):
        for run in re.finditer("#+", row):
            image.put(color, to=(run.start(), y, run.end(), y + 1))
    return image.zoom(scale)


class NaberiusViewer:
    def __init__(self, notify_on_start: bool, activation_event: int | None, kernel32: object,
                 review_event: int | None = None, *, demo: bool = False) -> None:
        self.demo = demo
        self.root = tk.Tk()
        self.root.title("Naberius | Local demo" if demo else "Naberius")
        self.root.configure(bg=BACKGROUND)
        self.scale = min(self.root.winfo_fpixels("1i") / 96,
                         (self.root.winfo_screenwidth() - 24) / 720,
                         (self.root.winfo_screenheight() - 80) / 420)
        px = self.px
        width = min(px(1120), self.root.winfo_screenwidth() - px(48))
        height = min(px(760), self.root.winfo_screenheight() - px(90))
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(px(720), px(420))
        self.last_seen_id = 0
        self.activation_event = activation_event
        self.review_event = review_event
        self.kernel32 = kernel32
        # Insertion order is both the stacking order and the speech queue.
        self.alerts: dict[BroadcastAlert, int | None] = {}
        self.automatic_alerts: set[BroadcastAlert] = set()
        self.queued_through = 0
        self.jobs: list[sqlite3.Row] = []
        self.activity: ActivityWindow | None = None
        self.muted = False
        self.voice_cancel = Event()
        self.voice_session: WindowsVoice | None = None
        self.voice_startup: Thread | None = None
        self.speech_thread: Thread | None = None
        self.voice_alert: BroadcastAlert | None = None
        self.speech_events: SimpleQueue[SpeechMotion | int] = SimpleQueue()

        self.reading_size = BASE_SIZE
        self.filters = HistoryFilter()
        self.page_number = 0
        self.displayed_id: str | None = None
        self.displayed_row: sqlite3.Row | None = None
        self.settings_page: SettingsPage | None = None
        self._theme()
        self._masthead()
        self.status = tk.StringVar(master=self.root)
        self.tabs = ttk.Notebook(self.root, style="Viewer.TNotebook")
        self._show_tabs()
        page = self.page = tk.Frame(self.tabs, bg=BACKGROUND)
        self.stats = StatisticsPage(self)
        self.progress = ProgressPage(self)
        for child, title in ((page, "History"), (self.stats, "Statistics"), (self.progress, "Progress")):
            self.tabs.add(child, text=title, padding=(0, px(9), 0, 0))
        self.tabs.enable_traversal()
        self.tabs.bind("<<NotebookTabChanged>>", self._tab_changed)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)
        self._history(page)
        self._feedback(page)
        self._comparison(page)
        self.history_tools = HistoryTools(self)
        self.compact = False
        page.bind("<Configure>", self._fit_history)
        self.tip_card.bind("<Configure>", self._fit_history)
        self.root.bind("<Configure>", self._resize)
        self._text_size(0)

        self.last_seen_id = self.latest_id()
        self.recover_on_start = notify_on_start
        self.refresh(select_latest=True)
        if notify_on_start:
            self.root.after_idle(self.read_new_reviews)
        if self.review_event:
            self.root.after(60, self.check_review_event)
        self.root.after(1200, self.poll)

    def px(self, value: float) -> int:
        return round(value * self.scale)

    def _theme(self) -> None:
        px = self.px
        self.family = {"win32": "Segoe UI", "darwin": "Helvetica Neue"}.get(sys.platform, "DejaVu Sans")
        self.mono = "Consolas" if sys.platform == "win32" else "Courier"
        self.reading_font = tkfont.Font(root=self.root, family=self.family, size=-px(BASE_SIZE))
        self.list_font = tkfont.Font(root=self.root, family=self.family, size=-px(15))
        self.ui_font = (self.family, -px(14))
        self.small_caps = (self.mono, -px(13), "bold")
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=self.ui_font, background=BACKGROUND, foreground=TEXT,
                        bordercolor=BACKGROUND, darkcolor=BACKGROUND, lightcolor=BACKGROUND)
        style.configure("Viewer.TNotebook", background=BACKGROUND, borderwidth=0, tabmargins=0)
        style.layout("Viewer.TNotebook.Tab", style.layout("TButton"))
        style.configure("Viewer.TNotebook.Tab", background=BACKGROUND, foreground=SECONDARY,
                        font=(self.family, -px(15), "bold"), padding=(px(18), px(5)),
                        focuscolor=CORAL, borderwidth=0, relief="flat")
        style.map("Viewer.TNotebook.Tab", background=[("selected", CONTROL), ("active", HEADER)],
                  padding=[("selected", (px(18), px(5)))], expand=[("selected", (0, 0, 0, 0))],
                  foreground=[("selected", CORAL), ("active", TEXT)])
        style.configure("Metric.Toolbutton", padding=(px(11), px(6)), background=HEADER,
                        foreground=SECONDARY, borderwidth=0, focuscolor=CORAL)
        style.map("Metric.Toolbutton", background=[("selected", SELECTION), ("active", CONTROL)],
                  foreground=[("selected", TEXT), ("active", TEXT)])
        style.configure("TButton", padding=(px(12), px(7)), width=0, anchor="center",
                        background=CONTROL, foreground=TEXT, borderwidth=0, relief="flat",
                        focusthickness=1, focuscolor=CORAL)
        style.map("TButton", background=[("disabled", HEADER), ("pressed", "#464952"),
                                        ("active", "#41444c")],
                  foreground=[("disabled", "#90939d"), ("active", BONE)])
        style.configure("Copy.TButton", padding=(px(10), px(5)), foreground=TEXT)
        style.configure("Strip.TButton", padding=(px(9), px(5)), background=HEADER)
        for name in ("Strip.TMenubutton", "Picker.TMenubutton"):
            style.configure(name, foreground=TEXT, background=CONTROL, arrowcolor=CORAL,
                            padding=(px(10), px(5)), borderwidth=0, relief="flat")
            style.map(name, background=[("active", SELECTION)], foreground=[("disabled", "#90939d")])
        style.configure("Delete.TButton", padding=(px(9), px(5)), foreground="#e7aba6",
                        background=BACKGROUND)
        style.map("Delete.TButton", background=[("disabled", BACKGROUND), ("active", "#542d33")],
                  foreground=[("disabled", "#888990"), ("active", "#ffd7d1")])
        self.row_height = px(34)
        style.configure("Treeview", background=PAPER, fieldbackground=PAPER, foreground=TEXT,
                        borderwidth=0, rowheight=self.row_height, font=self.list_font,
                        lightcolor=PAPER, darkcolor=PAPER, bordercolor=PAPER)
        style.map("Treeview", background=[("selected", SELECTION)], foreground=[("selected", "#fff8e9")])
        style.configure("Treeview.Heading", background=HEADER, foreground=SECONDARY,
                        font=self.small_caps, padding=(px(10), px(7)), relief="flat",
                        bordercolor=HEADER, lightcolor=HEADER, darkcolor=HEADER)
        style.map("Treeview.Heading", background=[("active", HEADER)])
        # Flat list with room for an icon but no empty tree expander.
        style.layout("Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
            ("Treeitem.image", {"side": "left", "sticky": "w"}),
            ("Treeitem.text", {"side": "left", "sticky": "w"})
        ]})])
        style.configure("Treeview.Item", padding=(px(12), 0))
        style.configure("Treeview.Cell", padding=(px(10), 0))
        style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {
            "sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"expand": True, "sticky": "nswe"})]
        })])
        style.configure("Vertical.TScrollbar", width=px(10), background="#565b66", troughcolor=PAPER,
                        bordercolor=PAPER, darkcolor=PAPER, lightcolor=PAPER, gripcount=0)
        style.map("Vertical.TScrollbar", background=[("active", "#828894")])
        unit = max(1, round(self.scale))
        self.icons = {key: pixel_icon(self.root, rows, color, unit)
                      for key, (color, rows) in BADGES.items()}
        self.copy_icon = pixel_icon(self.root, (
            "########....", "#......#....", "#......#....", "#..########.",
            "#..#......#.", "#..#......#.", "#..#......#.", "#..#......#.",
            "####......#.", "...#......#.", "...#......#.", "...########.",
        ), SECONDARY, unit)

    def _masthead(self) -> None:
        px = self.px
        header = self.header = tk.Frame(self.root, bg=INK, padx=px(20), pady=px(10))
        header.pack(fill="x")
        pixel = max(1, px(2) / 2)
        side = int(len(CRANE) * pixel)
        logo = self.logo = tk.Canvas(header, width=side, height=side, bg=INK, highlightthickness=0)
        logo.pack(side="left")
        self.emblem = portrait(logo, 0, 0, pixel)
        set_window_icon(self.root, self.emblem)
        brand = self.brand = tk.Canvas(header, width=px(260), height=px(56), bg=INK, highlightthickness=0)
        brand.pack(side="left", padx=(px(15), 0))
        station_id(brand, px(2), px(4), max(2, px(3)), px(255), CORAL)
        brand.create_text(px(2), px(44), text="CH 24", font=self.small_caps, fill=CORAL, anchor="w")
        brand.create_line(px(53), px(38), px(53), px(50), fill="#56555a")
        self.section = brand.create_text(px(66), px(44), text="WRITING HISTORY", font=self.small_caps,
                                         fill=SECONDARY, anchor="w")
        header = self.history_controls = tk.Frame(self.header, bg=INK)
        header.pack(side="right")
        if sys.platform == "win32":
            self.gear = pixel_icon(self.root, (
                ".....###.....", ".##..###..##.", ".###########.", "..#########..",
                "..###...###..", "####.....####", "####.....####", "####.....####",
                "..###...###..", "..#########..", ".###########.", ".##..###..##.",
                ".....###.....",
            ), CORAL, max(1, round(self.scale)))
            self.settings_button = ttk.Button(header, text=" Settings", image=self.gear, compound="left",
                                              command=self.open_settings)
            self.settings_button.pack(side="right", padx=(px(8), 0))
            self.back_button = ttk.Button(self.header, text="Back to history", command=self.close_settings)
            self.root.bind("<Control-comma>", self.open_settings)
            self.root.bind("<Escape>", self.close_settings)
        self.mute_button = ttk.Button(header, text="Mute", command=self.toggle_mute)
        self.mute_button.pack(side="right")
        self.root.bind("<Control-m>", self.toggle_mute)
        self.root.bind("<F5>", lambda _: self.refresh(force=True))
        self.cue_button = ttk.Button(header, text=" Test cue", image=self.icons["TEST CUE"],
                                     compound="left", command=self.queue_alert)
        self.cue_button.pack(side="right", padx=(px(18), px(8)))
        self.increase = ttk.Button(header, text="A+", command=lambda: self._text_size(1))
        self.decrease = ttk.Button(header, text="A−", command=lambda: self._text_size(-1))
        self.increase.pack(side="right")
        self.decrease.pack(side="right", padx=(px(8), px(3)))
        self.size_label = tk.Label(header, text="Text size", font=self.ui_font, bg=INK, fg=SECONDARY)
        self.size_label.pack(side="right")
        for key, change in (("plus", 1), ("equal", 1), ("minus", -1), ("0", 0)):
            self.root.bind(f"<Control-{key}>", lambda _, n=change: self._text_size(n))

    def _show_tabs(self) -> None:
        self.tabs.pack(fill="both", expand=True, padx=self.px(20), pady=(self.px(6), self.px(10)))

    def _tab_changed(self, _event: tk.Event | None = None) -> None:
        if self.settings_page is not None:
            return
        selected = self.tabs.select()
        title = "WRITING HISTORY" if selected == str(self.page) else self.tabs.tab(selected, "text").upper()
        self.brand.itemconfigure(self.section, text=title)
        if selected == str(self.page):
            self.history_tools.place(relx=1, y=self.px(1), anchor="ne")
        else:
            self.history_tools.place_forget()
        if selected == str(self.stats):
            self.stats.reload()
        elif selected == str(self.progress):
            self.progress.reload()

    def open_settings(self, _event: tk.Event | None = None) -> None:
        if self.settings_page is not None:
            return
        self.settings_page = SettingsPage(self)
        self.tabs.pack_forget()
        self.history_controls.pack_forget()
        self.brand.itemconfigure(self.section, text="SETTINGS")
        self.back_button.configure(text="Back to " + self.tabs.tab(self.tabs.select(), "text").lower())
        self.back_button.pack(side="right")
        self.settings_page.pack(fill="both", expand=True)
        entry = self.settings_page.model_entry if self.demo else self.settings_page.key_entry
        entry.focus_set()

    def close_settings(self, _event: tk.Event | None = None) -> None:
        if self.settings_page is None:
            return
        self.settings_page.destroy()
        self.settings_page = None
        self.back_button.pack_forget()
        self.history_controls.pack(side="right")
        self._show_tabs()
        self._tab_changed()
        self.settings_button.focus_set()

    def _resize(self, event: tk.Event) -> None:
        if event.widget is not self.root:
            return
        px = self.px
        compact = event.height < px(550)
        if compact != self.compact:
            self.compact = compact
            self.header.configure(pady=px(3 if compact else 10))
            self.stats.compact(compact)
            self.progress.compact(compact)
            self.tip_card.grid_configure(pady=(0, px(4 if compact else 14)))
            self.tip_body.grid_configure(pady=px(6 if compact else 14))
            self.speak_button.grid_configure(pady=px(6 if compact else 14))
            for body, button in ((self.original, self.copy_original_button),
                                 (self.suggestion, self.copy_suggestion_button)):
                body.configure(pady=px(2 if compact else 14))
                button.master.configure(pady=px(3 if compact else 9))
            self.history_grip.configure(height=px(12 if compact else 16))
            for foot in (self.delete_button, self.activity_button.master):
                foot.pack_configure(pady=(px(2 if compact else 8), 0))
            self._fit_tip()
        if compact or event.width < px(825):
            self.logo.pack_forget()
            self.brand.pack_configure(padx=0)
        elif not self.logo.winfo_manager():
            self.logo.pack(side="left", before=self.brand)
            self.brand.pack_configure(padx=(px(15), 0))
        if event.width < px(920):
            self.size_label.pack_forget()
        elif not self.size_label.winfo_manager():
            self.size_label.pack(side="right")

    def _history(self, page: tk.Frame) -> None:
        px = self.px
        area = tk.Frame(page, bg=PAPER)
        area.grid(row=0, column=0, sticky="nsew")
        self.history_rows: int | None = None
        self.drag_origin: tuple[int, int] | None = None
        grip = self.history_grip = tk.Canvas(area, height=px(16), width=1, bg=BACKGROUND,
                                             highlightthickness=0, cursor="sb_v_double_arrow", takefocus=True)
        grip.pack(side="bottom", fill="x")
        grip.bind("<Configure>", self._draw_grip)
        for event in ("<Enter>", "<FocusIn>"):
            grip.bind(event, lambda _: grip.itemconfigure("handle", fill=CORAL))
        for event in ("<Leave>", "<FocusOut>"):
            grip.bind(event, lambda _: grip.itemconfigure("handle", fill="#858b97"))
        grip.bind("<ButtonPress-1>", self._start_drag)
        grip.bind("<B1-Motion>", self._drag_history)
        grip.bind("<ButtonRelease-1>", self._end_drag)
        for event in ("<Double-Button-1>", "<Return>"):
            grip.bind(event, lambda _: self._set_history_rows(None))
        grip.bind("<Up>", lambda _: self._set_history_rows(self.listing.cget("height") - 1))
        grip.bind("<Down>", lambda _: self._set_history_rows(self.listing.cget("height") + 1))
        self.listing = ttk.Treeview(
            area, columns=("time", "mode", "preview", "id", "category"), displaycolumns=HISTORY_COLUMNS,
            show="tree headings", selectmode="extended", height=1
        )
        for name, title in (("#0", "FEEDBACK"), ("id", "ID"), ("category", "CATEGORY"),
                            ("preview", "ORIGINAL TEXT"), ("time", "LOCAL TIME"), ("mode", "MODE")):
            self.listing.heading(name, text=title, anchor="w")
            self.listing.column(name, width=px(100), minwidth=px(100), anchor="w", stretch=name == "preview")
        self._scrollbar(area, self.listing, self._schedule_previews)
        self.listing.pack(fill="both", expand=True)
        self.listing.bind("<<TreeviewSelect>>", self.show_selected)
        self.listing.bind("<ButtonPress-1>", lambda _: self.listing.focus_set())
        self.listing.bind("<Control-a>", self._select_all)
        self.listing.bind("<Delete>", self.delete_selected)
        self.previews: dict[str, str] = {}
        self.preview_width = 0
        self.preview_range = (0, 0)
        self.preview_timer: str | None = None
        self.keep_selection_visible = False
        self.listing.bind("<Configure>", self._layout_history_columns)
        self.listing.bind("<ButtonRelease-1>", self._layout_history_columns)

    def _draw_grip(self, event: tk.Event) -> None:
        x, y = event.width // 2, event.height // 2
        self.history_grip.delete("handle")
        for left, right in ((-24, -20), (-17, 17), (20, 24)):
            self.history_grip.create_line(x + self.px(left), y, x + self.px(right), y,
                                          width=self.px(3), fill="#858b97", tags="handle")

    def _start_drag(self, event: tk.Event) -> None:
        self.drag_origin = event.y_root, self.listing.cget("height")

    def _drag_history(self, event: tk.Event) -> None:
        if self.drag_origin:
            start_y, rows = self.drag_origin
            self._set_history_rows(rows + round((event.y_root - start_y) / self.row_height))

    def _end_drag(self, _event: tk.Event) -> None:
        self.drag_origin = None

    def _set_history_rows(self, rows: int | None) -> None:
        self.history_rows = rows
        self._fit_history()
        if rows is not None:
            self.history_rows = self.listing.cget("height")

    def _fit_history(self, _event: tk.Event | None = None) -> None:
        # Reserve space for the full tip and at least one readable line in both panes.
        current = self.listing.cget("height")
        heading = self.listing.winfo_reqheight() - current * self.row_height
        reserved = (self.tip_card.winfo_reqheight() + self.history_grip.winfo_reqheight()
                    + self.px(4 if self.compact else 14) + self.px(160))
        limit = (self.page.winfo_height() - reserved - heading) // self.row_height
        rows = self.history_rows
        if rows is None:
            rows = round((self.root.winfo_height() / self.scale - 340) / 100)
        rows = max(1, min(rows, limit))
        if rows != current:
            active = self._active_item()
            if rows < current and active and self.listing.bbox(active):
                self.keep_selection_visible = True
            self.listing.configure(height=rows)

    def _size_list_text(self) -> None:
        px = self.px
        size = max(13, round(self.reading_size * 15 / BASE_SIZE))
        self.list_font.configure(size=-px(size))
        self.row_height = px(34 + size - 15)
        ttk.Style(self.root).configure("Treeview", rowheight=self.row_height)
        # Keep labels readable at large sizes and respect manually widened columns.
        longest = max((*CATEGORIES.values(), "Uncategorized"), key=self.list_font.measure)
        for name, minimum, sample in (("#0", 146, "  Correction"), ("category", 110, longest),
                                      ("time", 172, "28 May 2026  20:58"),
                                      ("mode", 108, "CLI fallback")):
            padding = px(26) + self.icons["CORRECTION"].width() if name == "#0" else px(30)
            needed = max(px(minimum), self.list_font.measure(sample) + padding)
            column = self.listing.column(name)
            width = column["width"] if column["width"] > column["minwidth"] else needed
            self.listing.column(name, minwidth=needed, width=max(needed, width))
        self.preview_width = 0
        self._size_id_column()

    def _size_id_column(self) -> None:
        # Size for the highest stored ID, even when old rows have been removed.
        digits = max(3, len(next(iter(self.previews), "")))
        minimum = self.list_font.measure("#" + "8" * digits) + self.px(28)
        column = self.listing.column("id")
        width = column["width"] if column["width"] > column["minwidth"] else minimum
        self.listing.column("id", minwidth=minimum, width=max(minimum, width))
        if self.listing.winfo_ismapped():
            self._layout_history_columns()

    def _layout_history_columns(self, _event: tk.Event | None = None) -> None:
        # Preserve a readable preview. At narrow widths the selected row's
        # date and review mode move to the footer instead of clipping the text.
        fixed = sum(self.listing.column(key, "width") for key in ("#0", "id", "category", "time", "mode"))
        wide = self.listing.winfo_width() >= fixed + self.px(190)
        columns = HISTORY_COLUMNS if wide else HISTORY_COLUMNS[:3]
        if tuple(self.listing["displaycolumns"]) != columns:
            self.listing.configure(displaycolumns=columns)
            self._show_row_metadata()
        self._schedule_previews()

    def _show_row_metadata(self) -> None:
        selected = self.listing.selection()
        if len(selected) != 1 or "time" in self.listing["displaycolumns"]:
            self.row_metadata.place_forget()
            return
        stamp = self.listing.set(selected[0], "time")
        mode = self.listing.set(selected[0], "mode")
        self.row_metadata.configure(text=f"{stamp}  ·  {mode}")
        self.row_metadata.place(in_=self.delete_button, relx=1, rely=0.5, anchor="w", x=self.px(6))

    def _schedule_previews(self, _event: tk.Event | None = None) -> None:
        # Tk updates the stretch column after delivering the resize event.
        if self.preview_timer:
            self.root.after_cancel(self.preview_timer)
        self.preview_timer = self.root.after(50, self._fit_previews)

    def _fit_previews(self) -> None:
        self.preview_timer = None
        # Treeview can only scroll to the selected row once the resize is complete.
        if self.keep_selection_visible:
            self.keep_selection_visible = False
            active = self._active_item()
            if active:
                self.listing.see(active)
        width = self.listing.column("preview", "width")
        first, last = self.listing.yview()
        size = len(self.previews)
        start, end = max(0, round(first * size) - 3), min(size, round(last * size) + 3)
        if self.preview_width == width and self.preview_range == (start, end):
            return
        self.preview_width = width
        self.preview_range = start, end
        self.listing.heading("preview", text="PREVIEW" if width < self.px(120) else "ORIGINAL TEXT")
        limit = width - self.px(30)
        # Tk font metrics require native calls. Measure only the viewport
        # and a few adjacent rows, even when a page contains 500 prompts.
        for item in list(self.previews)[start:end]:
            line = self.previews[item]
            if self.list_font.measure(line) > limit:
                low, high = 0, len(line)
                while low + 1 < high:
                    mid = (low + high) // 2
                    if self.list_font.measure(line[:mid] + "…") <= limit:
                        low = mid
                    else:
                        high = mid
                # Use a nearby word boundary when the text has spaces.
                space = line.rfind(" ", max(0, low - 12), low + 1)
                line = line[:space if space > 0 else low].rstrip(" .,…") + "…"
            self.listing.set(item, "preview", line)

    def _feedback(self, page: tk.Frame) -> None:
        px = self.px
        self.tip_card = tk.Frame(page, bg=HEADER)
        self.tip_card.grid(row=1, column=0, sticky="ew", pady=(0, px(14)))
        self.tip_card.columnconfigure(1, weight=1)
        self.badge = tk.Canvas(self.tip_card, highlightthickness=0, width=px(157), height=px(30))
        self.badge.grid(row=0, column=0, sticky="w")
        self.tip_body = tk.Text(self.tip_card, fg=TEXT, font=self.reading_font, wrap="word",
                                width=1, height=2, borderwidth=0, highlightthickness=0,
                                spacing2=px(3), spacing3=px(3), padx=0, pady=0, state="disabled", exportselection=False,
                                selectbackground="#485979", selectforeground="#ffffff")
        self.tip_body.grid(row=0, column=1, sticky="ew", padx=px(16), pady=px(14))
        self.tip_scroll = ttk.Scrollbar(self.tip_card, orient="vertical", command=self.tip_body.yview)
        self.tip_scroll.grid(row=0, column=2, sticky="ns", padx=(0, px(12)), pady=px(8))
        self.tip_body.configure(yscrollcommand=self.tip_scroll.set)
        self.speak_button = ttk.Button(self.tip_card, command=self.speak_selected_tip)
        self.speak_button.grid(row=0, column=3, padx=(0, px(14)), pady=px(14))
        self.tip_body.bind("<Configure>", self._fit_tip)

    def _fit_tip(self, _event: tk.Event | None = None) -> None:
        # Bound the tip height to leave room for reading even in a small window.
        if self.tip_body.winfo_width() <= 1:
            return
        lines = self.tip_body.count("1.0", "end", "displaylines")
        count = lines[0] if lines else 1
        rows = min(count, 2 if self.compact else 4)
        if rows != self.tip_body.cget("height"):
            self.tip_body.configure(height=rows)
        if count > rows:
            self.tip_scroll.grid()
        else:
            self.tip_scroll.grid_remove()

    def _comparison(self, page: tk.Frame) -> None:
        px = self.px
        panes = tk.PanedWindow(page, orient="horizontal", bg=BACKGROUND, borderwidth=0,
                               sashwidth=px(14), sashrelief="flat", opaqueresize=True)
        panes.grid(row=2, column=0, sticky="nsew")
        left, right = tk.Frame(panes, bg=BACKGROUND), tk.Frame(panes, bg=BACKGROUND)
        self.delete_button = ttk.Button(left, text="Delete selected…", command=self.delete_selected,
                                        style="Delete.TButton", state="disabled")
        self.delete_button.pack(side="bottom", anchor="w", pady=(px(8), 0))
        self.row_metadata = tk.Label(left, bg=BACKGROUND, fg=SECONDARY, font=(self.family, -px(12)))
        foot = tk.Frame(right, bg=BACKGROUND)
        foot.pack(side="bottom", fill="x", pady=(px(8), 0))
        self.activity_button = ttk.Button(foot, text="Activity", style="Strip.TButton", command=self.show_activity)
        self.activity_button.pack(side="right", padx=(px(6), 0))
        status = tk.Label(foot, textvariable=self.status, font=self.ui_font,
                          bg=BACKGROUND, fg=SECONDARY, anchor="e", width=1)
        status.pack(side="left", fill="x", expand=True)
        self.original, self.copy_original_button = self.make_text_panel(
            left, "Original text", "Copy original"
        )
        self.suggestion, self.copy_suggestion_button = self.make_text_panel(
            right, "Suggested wording", "Copy suggestion"
        )
        for section in (left, right):
            panes.add(section, minsize=px(310), stretch="always", width=px(350))
        self.original.tag_configure("removed", background="#573038", foreground="#ffc1bc")
        self.suggestion.tag_configure("added", background="#204535", foreground="#a7f1c6", underline=True)

    @staticmethod
    def _scrollbar(parent: tk.Frame, widget: tk.Text | ttk.Treeview, on_scroll=None) -> None:
        bar = ttk.Scrollbar(parent, orient="vertical", command=widget.yview)

        def update(first: str, last: str) -> None:
            if float(first) <= 0 and float(last) >= 1:
                bar.pack_forget()
            elif not bar.winfo_manager():
                bar.pack(side="right", fill="y", before=widget)
            bar.set(first, last)
            if on_scroll:
                on_scroll()

        widget.configure(yscrollcommand=update)

    def make_text_panel(self, section: tk.Frame, title: str, action: str) -> tuple[tk.Text, ttk.Button]:
        px = self.px
        header = tk.Frame(section, bg=HEADER, padx=px(14), pady=px(9))
        header.pack(fill="x")
        tk.Label(header, text=title, font=(self.family, -px(16), "bold"),
                 bg=HEADER, fg=BONE).pack(side="left")
        text = tk.Text(section, wrap="word", font=self.reading_font, bg=PAPER, fg=TEXT,
                       selectbackground="#485979", selectforeground="#ffffff", highlightthickness=0,
                       relief="flat", borderwidth=0, padx=px(18), pady=px(14), height=1, width=1,
                       state="disabled", exportselection=False)
        self._scrollbar(section, text)
        text.pack(fill="both", expand=True)
        text.bind("<<Copy>>", self._copy_selection)
        button = ttk.Button(header, text=" " + action, state="disabled", image=self.copy_icon,
                            compound="left", style="Copy.TButton",
                            command=lambda: self.copy_text(self.panel_values[text], title))
        button.pack(side="right")
        return text, button

    def _text_size(self, step: int) -> None:
        if self.settings_page is not None:
            return
        self.reading_size = max(14, min(24, self.reading_size + step)) if step else BASE_SIZE
        self.reading_font.configure(size=-self.px(self.reading_size))
        self._size_list_text()
        for panel in (self.original, self.suggestion):
            panel.configure(spacing2=self.px(self.reading_size // 3),
                            spacing3=self.px(self.reading_size // 3))
        self.decrease.configure(state="disabled" if self.reading_size == 14 else "normal")
        self.increase.configure(state="disabled" if self.reading_size == 24 else "normal")
        if self.tabs.select() == str(self.stats):
            self.stats.draw()
        self._fit_tip()

    @staticmethod
    def _render_panel(panel: tk.Text, text: str, parts: list[tuple[str, bool]], tag: str) -> None:
        # Tk wraps a single very long logical line quadratically on Windows.
        # Split its display at nearby spaces, tagging *only* the layout breaks.
        breaks = iter(layout_breaks(text))
        stop = next(breaks, None)
        panel.configure(state="normal")
        panel.delete("1.0", "end")
        offset = 0
        chunks = []
        for value, changed in parts:
            tags = tag if changed else ()
            end = offset + len(value)
            while stop is not None and stop <= end:
                chunks.extend((value[:stop - offset], tags, "\n", "layout"))
                value, offset = value[stop - offset:], stop
                stop = next(breaks, None)
            if value:
                chunks.extend((value, tags))
            offset = end
        if chunks:
            panel.insert("end", *chunks)
        panel.configure(state="disabled")
        panel.yview_moveto(0)

    def _copy_selection(self, event: tk.Event) -> str | None:
        panel = event.widget
        selection = panel.tag_ranges("sel")
        if not selection or not panel.tag_ranges("layout"):
            return None
        start, end = selection
        spans = []
        while gap := panel.tag_nextrange("layout", start, end):
            spans.append(panel.get(start, gap[0]))
            start = gap[1]
        spans.append(panel.get(start, end))
        self.copy_text("".join(spans), "Selection")
        return "break"

    def show_diff(self, original: str, suggestion: str) -> None:
        self.panel_values = {self.original: original, self.suggestion: suggestion}
        parts = list(diff_parts(original, suggestion))
        self._render_panel(self.original, original, [(a, changed) for a, _, changed in parts], "removed")
        self._render_panel(self.suggestion, suggestion, [(b, changed) for _, b, changed in parts], "added")
        self.copy_original_button.configure(state="normal" if original else "disabled")
        self.copy_suggestion_button.configure(state="normal" if suggestion else "disabled")

    def latest_id(self) -> int:
        with closing(connect()) as connection:
            row = connection.execute("SELECT COALESCE(MAX(id), 0) FROM feedback").fetchone()
            return int(row[0])

    def open_history(self, filters: HistoryFilter) -> None:
        self.filters = filters
        self.page_number = 0
        self.tabs.select(self.page)
        self.refresh(select_latest=True)
        self.listing.focus_set()

    def refresh(self, select_latest: bool = False, *, force: bool = False) -> None:
        if force:
            self.displayed_id = None
        selected = () if select_latest else self.listing.selection()
        anchor = self.listing.focus()
        try:
            with closing(connect()) as connection:
                connection.execute("BEGIN")
                rows, count, self.page_number = history_page(connection, self.filters, self.page_number)
            self.listing.delete(*self.listing.get_children())
            self.previews.clear()
            for row in rows:
                preview = " ".join(row["original_text"].split())
                if len(preview) > 180:
                    preview = preview[:179].rstrip() + "…"
                self.previews[str(row["id"])] = preview
                label = row["verdict"]
                try:
                    stamp = datetime.fromisoformat(row["created_utc"].replace("Z", "+00:00"))
                    stamp = stamp.astimezone().strftime("%d %b %Y  %H:%M")
                except (ValueError, OverflowError, OSError):
                    stamp = row["created_utc"]
                mode = "CLI fallback" if row["mode"].startswith("CLI fallback") else row["mode"]
                name = "Disputed" if row["rating"] == "disputed" else label.capitalize()
                category = CATEGORIES.get(row["category"], "Uncategorized") if label == "CORRECTION" else ""
                self.listing.insert(
                    "", "end", iid=str(row["id"]), text="  " + name,
                    image=self.icons[label], values=(stamp, mode, preview, f"#{row['id']}", category),
                )
            self._size_id_column()
            self.history_tools.update_page(count)
            self.preview_width = 0
            if self.listing.winfo_ismapped():
                self._fit_previews()
            remaining = [item for item in selected if self.listing.exists(item)]
            if not remaining and rows and (not selected or self.filters != HistoryFilter()):
                remaining = [str(rows[0]["id"])]
            if remaining:
                target = anchor if anchor in remaining else remaining[0]
                self.listing.selection_set(*remaining)
                self.listing.focus(target)
                self.listing.see(target)
            self.show_selected()
            status = "1 result" if count == 1 else f"{count:,} results"
            if summary := self.filters.describe():
                status += "  ·  " + summary
            self.status.set(status)
            if self.tabs.select() == str(self.stats):
                self.stats.reload()
            elif self.tabs.select() == str(self.progress):
                self.progress.reload()
        except sqlite3.Error as error:
            self.status.set(f"Database error: {error}")

    def _select_all(self, _event: tk.Event) -> str:
        self.listing.selection_set(*self.listing.get_children())
        return "break"

    def _active_item(self) -> str | None:
        """Keep the preview and speech on the same selected row."""
        selected = self.listing.selection()
        anchor = self.listing.focus()
        return anchor if anchor in selected else (selected[0] if selected else None)

    def delete_selected(self, _event: object = None) -> None:
        # Snapshot IDs before the modal dialog, which can process incoming reviews.
        selected = self.listing.selection()
        if not selected:
            return
        count = len(selected)
        if count == 1:
            title = f"Delete suggestion #{selected[0]}"
            prompt = f"Delete this suggestion and its original text?\n\n{self.previews[selected[0]]}\n\n"
            prompt += "Naberius will also remove its saved result file."
        else:
            title = f"Delete {count} suggestions"
            lines = [f"#{item}  {self.previews[item]}" for item in selected[:3]]
            preview = "\n".join("• " + (line[:77] + "…" if len(line) > 80 else line) for line in lines)
            if count > len(lines):
                preview += f"\n… and {count - len(lines)} more"
            prompt = f"Delete {count} selected suggestions, their original texts and saved files?\n\n{preview}"
        approved = messagebox.askyesno(
            title, prompt + "\n\nThis cannot be undone.",
            icon="warning",
            default=messagebox.NO,
            parent=self.root,
        )
        if not approved:
            return
        try:
            deleted = delete_feedback_batch(int(item) for item in selected)
            self.refresh(select_latest=count == 1)
            for alert, result_id in list(self.alerts.items()):
                if result_id in deleted:
                    alert.destroy()
            noun = "suggestion" if len(deleted) == 1 else "suggestions"
            self.status.set(f"Deleted {len(deleted)} {noun} from Naberius history.")
        except (OSError, sqlite3.Error, ValueError) as error:
            messagebox.showerror("Delete failed", str(error), parent=self.root)

    def show_selected(self, _event: object = None) -> None:
        count = len(self.listing.selection())
        self._show_row_metadata()
        text = f"Delete {count} selected…" if count > 1 else "Delete selected…"
        self.delete_button.configure(text=text, state="normal" if count else "disabled")
        active = self._active_item()
        if not active:
            self.displayed_id = None
            self.displayed_row = None
            self.history_tools.selection(0, None)
            self.show_diff("", "")
            empty = "No matching reviews." if self.filters != HistoryFilter() else "No feedback saved."
            self.set_feedback_card("FEEDBACK", "Select a result to read it." if self.previews else empty)
            return
        if self.displayed_id == active:
            self.history_tools.selection(count, self.displayed_row)
            return
        if count == 1:
            self.listing.see(active)
            self.keep_selection_visible = True
        with closing(connect()) as connection:
            row = connection.execute(
                "SELECT original_text, suggestion, tip, category, category_override, rating, verdict "
                "FROM feedback WHERE id = ?",
                (int(active),),
            ).fetchone()
        if row:
            self.displayed_id = active
            self.displayed_row = row
            self.history_tools.selection(count, row)
            original = row["original_text"]
            self.show_diff(original, display_suggestion(original, row["suggestion"] or ""))
            self.set_feedback_card(*feedback_message(row), category=row["category_override"] or row["category"])

    def set_feedback_card(self, label: str, text: str, category: str | None = None) -> None:
        bg = {"PRAISE": "#1c3029", "CORRECTION": "#332a20", "NO TIP": "#212c3c"}.get(label, HEADER)
        self.tip_card.configure(bg=bg)
        self.badge.delete("all")
        caption = CATEGORIES.get(category) if label == "CORRECTION" else None
        self.badge.configure(bg=bg, height=self.px(30))
        if label in BADGES:
            draw_badge(self.badge, label, lambda value: self.px(value * 5 / 6))
            if caption:
                item = self.badge.create_text(self.px(12), self.px(33), text=caption, width=self.px(140),
                                              fill=TEXT, anchor="nw", font=(self.family, -self.px(13)))
                self.badge.configure(height=self.badge.bbox(item)[3] + self.px(3))
        else:
            self.badge.create_text(self.px(18), self.px(15), text=label, font=self.small_caps,
                                   anchor="w", fill=SECONDARY)
        self.tip_body.configure(state="normal", bg=bg)
        self.tip_body.delete("1.0", "end")
        self.tip_body.insert("1.0", text)
        self.tip_body.configure(state="disabled")
        self.tip_body.yview_moveto(0)
        self._fit_tip()
        action = "Speak message" if label == "NO TIP" else f"Speak {label.lower()}"
        self.speak_button.configure(text=action, state="normal" if label in BADGES else "disabled")

    def copy_text(self, value: str, title: str) -> None:
        if not value:
            self.status.set("Select a result first.")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        self.root.update_idletasks()
        self.status.set(f"{title} copied to the clipboard.")

    def check_review_event(self) -> None:
        # A second --notify launch signals this viewer without stealing focus.
        # Only open SQLite on a signal or the regular fallback poll.
        if self.kernel32.WaitForSingleObject(self.review_event, 0) == 0:
            self.read_new_reviews(recover=True)
        self.root.after(60, self.check_review_event)

    def show_activity(self) -> None:
        self.read_new_reviews()
        if self.activity and self.activity.winfo_exists():
            self.activity.lift()
        else:
            self.activity = ActivityWindow(self)

    def _activity_changed(self, jobs: list[sqlite3.Row]) -> None:
        if self.jobs == jobs:
            return
        self.jobs = jobs
        label = "Activity"
        if jobs:
            if jobs[0]["status"] == "reviewing":
                label = "Reviewing…"
            elif not jobs[0]["feedback_id"] or jobs[0]["status"] in ("missed", "interrupted", "audio_failed"):
                label = "Activity (!)"
        self.activity_button.configure(text=label)
        if self.activity and self.activity.winfo_exists():
            self.activity.refresh(jobs)

    def poll(self) -> None:
        if self.activation_event and self.kernel32.WaitForSingleObject(self.activation_event, 0) == 0:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        self.read_new_reviews()
        for page in (self.stats, self.progress):
            if page.winfo_ismapped() and page.today != date.today():
                page.reload()
        self.root.after(1200, self.poll)

    def read_new_reviews(self, *, recover: bool = False) -> None:
        try:
            with closing(connect(timeout=0.05)) as connection:
                connection.execute("BEGIN")
                latest = connection.execute("SELECT COALESCE(MAX(id), 0) FROM feedback").fetchone()[0]
                jobs = recent_activity(connection)
                # A second hook may have committed before this viewer even
                # opened its database. On a signal, include all fresh jobs.
                after = self.queued_through if recover or self.recover_on_start else self.last_seen_id
                rows = pending_reviews(connection, after=max(after, self.queued_through))
            self._activity_changed(jobs)
            for row in rows:
                self.queue_alert(row, automatic=True)
                self.queued_through = row["id"]
            self.recover_on_start = False
            if latest > self.last_seen_id:
                following = (not self.page_number and self.filters == HistoryFilter()
                             and self.listing.selection() in ((), (str(self.last_seen_id),)))
                self.last_seen_id = latest
                self.refresh(select_latest=following)
        except sqlite3.Error as error:
            self.status.set(f"Database error: {error}")

    def _delivery(self, alert: BroadcastAlert, state: str) -> None:
        if alert not in self.automatic_alerts:
            return
        if state != "speaking":
            self.automatic_alerts.discard(alert)
        self._save_delivery(self.alerts[alert], state)

    def _save_delivery(self, row_id: int, state: str, retries: int = 3) -> None:
        try:
            mark_delivery(row_id, state)
        except sqlite3.Error:
            if retries:
                self.root.after(250, self._save_delivery, row_id, state, retries - 1)
            else:
                self.status.set("Playback status could not be saved.")

    def toggle_mute(self, _event: tk.Event | None = None) -> None:
        self.muted = not self.muted
        self.mute_button.configure(text="Unmute" if self.muted else "Mute")
        if self.muted and self.voice_alert in self.automatic_alerts:
            self.voice_cancel.set()
        self.stack_alerts()
        self.status.set("Automatic voice muted. Manual playback is available." if self.muted
                        else "Automatic voice on.")

    def show_alert(self, result_id: int) -> None:
        with closing(connect()) as connection:
            row = connection.execute(
                "SELECT id, original_text, suggestion, tip FROM feedback WHERE id = ?", (result_id,)
            ).fetchone()
        if row:
            self.queue_alert(row)

    def queue_alert(self, row: sqlite3.Row | None = None, *, automatic: bool = False) -> None:
        if row is None:
            # The cue has a real popup but no associated writing or history row.
            try:
                from voice import PHRASE
            except ImportError:
                self.status.set("Voice cue is not installed.")
                return
            result_id = None
            label, tip = "TEST CUE", PHRASE
        else:
            result_id = row["id"]
            label, tip = feedback_message(row)

        alert = BroadcastAlert(self.root, tip, label=label)
        set_window_icon(alert)
        self.alerts[alert] = result_id
        if automatic:
            self.automatic_alerts.add(alert)
        alert.bind("<Destroy>", self.on_alert_closed)
        self.stack_alerts()

    def on_alert_closed(self, event: tk.Event) -> None:
        if event.widget in self.alerts:
            if event.widget is self.voice_alert:
                self.voice_cancel.set()
            self._delivery(event.widget, "dismissed")
            del self.alerts[event.widget]
            self.root.after_idle(self.stack_alerts)

    def stack_alerts(self) -> None:
        """Show one upcoming tip above the speaker, keeping voices in order."""
        offset = 0
        for alert in self.alerts:
            next_offset = alert.stack(offset)
            if next_offset == offset:
                return
            offset = next_offset
            if alert.started is not None:
                continue
            if self.muted and alert in self.automatic_alerts and alert is not self.voice_alert:
                alert.finish_playback(failed=True)
                self._delivery(alert, "muted")
                continue
            if self.voice_alert is not None:
                # Keep the first popup hidden until its own audio is ready.
                if alert is not self.voice_alert:
                    alert.show_next()
                return
            self.start_voice(alert)
            if self.voice_alert is not None:
                return
            alert.finish_playback(failed=True)
            self._delivery(alert, "audio_failed")

    def speak_selected_tip(self) -> None:
        active = self._active_item()
        if not active:
            self.status.set("Select a result first.")
            return
        self.show_alert(int(active))

    def start_voice(self, alert: BroadcastAlert) -> None:
        try:
            from voice import play_feedback
        except ImportError:
            self.status.set("Voice cue is not installed.")
            return
        tip_id = self.alerts[alert]
        session = self.voice_session
        startup = self.voice_startup
        cancel = self.voice_cancel = Event()

        def play() -> None:
            # Only the main thread may update the Tk widgets.
            result = 1
            try:
                if startup is not None:
                    startup.join()
                if not cancel.is_set() and (session is None or not session.output.stopping.is_set()):
                    result = play_feedback(tip_id, self.speech_events.put, session=session, cancel=cancel)
            finally:
                self.speech_events.put(result)

        worker = Thread(target=play, name="Naberius voice", daemon=True)
        try:
            worker.start()
        except RuntimeError as error:
            self.status.set(f"Voice playback failed: {error}")
            return
        self.speech_thread = worker
        self.voice_alert = alert
        self.status.set("Preparing Naberius voice…")
        self.root.after(12, self.check_voice_result, alert)

    def check_voice_result(self, alert: BroadcastAlert) -> None:
        try:
            event = self.speech_events.get_nowait()
        except Empty:
            self.root.after(12, self.check_voice_result, alert)
            return
        if not isinstance(event, int):
            if alert in self.alerts and not self.voice_cancel.is_set():
                if alert.started is None:
                    self._delivery(alert, "speaking")
                alert.sync_speech(event)
                self.status.set("Naberius voice is playing.")
                # Another tip may have arrived while this one was being prepared.
                self.stack_alerts()
            self.root.after(12, self.check_voice_result, alert)
            return
        self.speech_thread = None
        self.voice_alert = None
        code = event
        if self.voice_cancel.is_set():
            if alert in self.alerts:
                alert.finish_playback(failed=True)
                self._delivery(alert, "muted")
            self.status.set("Automatic voice muted." if self.muted else "Playback stopped.")
            self.stack_alerts()
            return
        if alert in self.alerts:
            if not code and alert.started is None:
                # A deleted review can finish without ever supplying audio.
                alert.destroy()
            else:
                alert.finish_playback(failed=bool(code))
                self._delivery(alert, "audio_failed" if code else "completed")
        if code:
            error_file = Path(__file__).with_name("sound_error.txt")
            try:
                message = error_file.read_text(encoding="utf-8")
            except OSError:
                message = "Unknown error"
            self.status.set(f"Voice playback failed: {message}")
        else:
            self.status.set("Naberius voice played.")
        self.stack_alerts()

    def run(self) -> None:
        if sys.platform == "win32":
            try:
                from voice import WindowsVoice
                session = WindowsVoice()
                startup = Thread(target=session.warm_up, name="Naberius voice startup", daemon=True)
                startup.start()
                self.voice_session, self.voice_startup = session, startup
            except (ImportError, RuntimeError):
                pass  # The regular per-tip player remains available.
        try:
            self.root.mainloop()
        finally:
            self.voice_cancel.set()
            if self.voice_session is not None:
                self.voice_session.output.stopping.set()
            for worker in (self.voice_startup, self.speech_thread):
                if worker is not None:
                    worker.join()
            if self.voice_session is not None:
                self.voice_session.close()


class SettingsPage(tk.Frame):
    """Edit the Windows tutor without loading a saved secret into Tk."""

    def __init__(self, viewer: NaberiusViewer) -> None:
        super().__init__(viewer.root, bg=BACKGROUND)
        self.px = px = viewer.px
        self.font = viewer.ui_font
        self.mono = viewer.small_caps
        self.demo = viewer.demo
        self.env_name = None if self.demo else settings.environment_source()
        try:
            mode, model, diagnostics = settings.preferences()
            notice = ""
        except (ValueError, OSError):
            mode, model, diagnostics = "cli", settings.DEFAULT_MODEL, False
            notice = "Could not read preferences. Save to repair them."

        self.mode = tk.StringVar(self, value=mode)
        self.panel = tk.Frame(self, bg=BACKGROUND)
        self.panel.columnconfigure(0, weight=1)
        self.title = tk.Label(self.panel, text="Tutor settings", bg=BACKGROUND, fg=BONE,
                              font=(viewer.family, -px(25), "bold"), anchor="w")
        self.title.grid(row=0, column=0, sticky="ew")

        self.routes = routes = tk.Frame(self.panel, bg=PAPER, padx=px(18))
        routes.grid(row=1, column=0, sticky="ew")
        routes.columnconfigure(0, weight=1)
        self._label(routes, "REVIEW MODE").grid(row=0, column=0, sticky="w")
        choices = tk.Frame(routes, bg=PAPER)
        choices.grid(row=1, column=0, sticky="ew", pady=px(5))
        self.options = {}
        for i, (value, label) in enumerate(settings.MODES.items()):
            choices.columnconfigure(i, weight=1, uniform="modes")
            option = tk.Radiobutton(choices, text=label, value=value, variable=self.mode,
                                    command=self._edited, font=self.font, indicatoron=False,
                                    bg=CONTROL, fg=TEXT, selectcolor="#624036", relief="flat",
                                    activebackground="#484b54", activeforeground=BONE, bd=0,
                                    highlightthickness=1, highlightcolor=CORAL, highlightbackground=PAPER,
                                    pady=px(6), cursor="hand2")
            option.grid(row=0, column=i, sticky="ew", padx=(px(4) if i else 0, 0))
            self.options[value] = option
        self.description = self._label(routes, "", hint=True)
        self.description.grid(row=2, column=0, sticky="w")

        self.api = api = tk.Frame(self.panel, bg=PAPER, padx=px(18))
        api.grid(row=2, column=0, sticky="ew")
        api.columnconfigure(0, weight=1)
        self._label(api, "OPENAI API KEY").grid(row=0, column=0, sticky="w")
        self.key_state = self._label(api, "")
        self.key_state.grid(row=0, column=1, sticky="e")
        self.key_entry = self._entry(api, row=1, secret=True)
        if self.demo:
            self.key_entry.configure(state="disabled", disabledbackground=HEADER, takefocus=False)
        self.remove_button = ttk.Button(api, text="Remove key…", command=self.remove, style="Delete.TButton")
        self.remove_button.grid(row=1, column=1, sticky="nsew", padx=(px(10), 0), pady=px(5))
        self.key_hint = self._label(api, "", hint=True)
        self.key_hint.grid(row=2, column=0, columnspan=2, sticky="w")
        self.model_label = self._label(api, "API MODEL")
        self.model_label.grid(row=3, column=0, sticky="w")
        self.model_entry = self._entry(api, row=4)
        self.model_entry.insert(0, model)
        ttk.Button(api, text="Use default", command=self.reset_model).grid(
            row=4, column=1, sticky="nsew", padx=(px(10), 0), pady=px(5)
        )
        self.diagnostics = tk.BooleanVar(self, value=diagnostics)
        self.report_toggle = tk.Checkbutton(
            api, text="Keep latest diagnostic report for 24 h (may quote your writing)",
            variable=self.diagnostics, command=self._mark_pending, font=self.font, cursor="hand2",
            bg=PAPER, fg=TEXT, activebackground=PAPER, activeforeground=BONE, selectcolor=INK,
            highlightbackground=PAPER, highlightcolor=CORAL, padx=0, anchor="w",
        )
        self.report_toggle.grid(row=5, column=0, sticky="w")
        self.report_button = ttk.Button(api, text="View report", command=self.show_report,
                                        state="normal" if diagnostics else "disabled")
        self.report_button.grid(row=5, column=1, sticky="ew", padx=(px(10), 0))
        actions = tk.Frame(self.panel, bg=BACKGROUND)
        actions.grid(row=3, column=0, sticky="ew")
        ttk.Style(self).configure("Save.TButton", background=CORAL, foreground=INK,
                                  font=(viewer.family, -px(14), "bold"))
        ttk.Style(self).map("Save.TButton", background=[("pressed", "#e46c5c"), ("active", "#ff9986")],
                            foreground=[("active", INK)], focuscolor=[("focus", INK)])
        self.save_button = ttk.Button(actions, text="Save changes", style="Save.TButton", command=self.save)
        self.save_button.pack(side="right")
        self.notice = tk.Label(actions, text=notice or "Changes apply to the next prompt.", font=self.font,
                               anchor="w", fg=CORAL if notice else SECONDARY, bg=BACKGROUND)
        self.notice.pack(side="left", fill="x", expand=True)
        self._describe()
        self.bind("<Configure>", self._layout)

    def _label(self, parent: tk.Frame, text: str, *, hint: bool = False) -> tk.Label:
        return tk.Label(parent, text=text, bg=PAPER, fg=SECONDARY if hint else BONE,
                        font=self.font if hint else self.mono, anchor="w", padx=0, pady=0)

    def _entry(self, parent: tk.Frame, row: int, *, secret: bool = False) -> tk.Entry:
        px = self.px
        field = tk.Entry(parent, width=1, font=self.font, fg=TEXT, bg=INK, insertbackground=TEXT,
                         highlightthickness=1, highlightcolor=CORAL, highlightbackground="#545860",
                         relief="flat", show="●" if secret else "", exportselection=False,
                         selectbackground=SELECTION, selectforeground=BONE)
        field.grid(row=row, column=0, sticky="nsew", ipady=px(5), pady=px(5))
        field.bind("<Return>", lambda _: self.save())
        field.bind("<KeyPress>", self._mark_pending)
        field.bind("<<Paste>>", self._mark_pending)
        if secret:
            for event in ("<<Copy>>", "<<Cut>>"):
                field.bind(event, lambda _: "break")
        return field

    def _layout(self, event: tk.Event) -> None:
        px = self.px
        compact = event.height < px(530)
        if compact:
            self.title.grid_remove()
        else:
            self.title.grid()
        gap = px(7 if compact else 16)
        self.routes.grid_configure(pady=(gap, gap))
        self.routes.configure(pady=px(5 if compact else 16))
        self.api.grid_configure(pady=(0, gap))
        self.api.configure(pady=px(5 if compact else 16))
        self.model_label.grid_configure(pady=(px(5 if compact else 16), 0))
        width = min(event.width - px(40), px(690))
        self.panel.place(x=(event.width - width) // 2, y=px(0 if compact else 16), width=width)

    def _mark_pending(self, event: tk.Event | None = None) -> None:
        if event and event.type == tk.EventType.KeyPress:
            if event.keysym not in ("BackSpace", "Delete") and not event.char.isprintable():
                return
        self.notice.configure(text="Select Save changes to apply your settings.", fg=SECONDARY)

    def _edited(self) -> None:
        self._mark_pending()
        self._describe()

    def _describe(self) -> None:
        saved = not self.demo and settings.has_key()
        for value, option in self.options.items():
            prefix = "✓  " if value == self.mode.get() else ""
            option.configure(text=prefix + settings.MODES[value])
        self.key_state.configure(text="KEY SAVED" if saved else "NO SAVED KEY",
                                 fg="#85dfb6" if saved else SECONDARY)
        self.remove_button.configure(state="normal" if saved else "disabled")
        if self.demo:
            self.key_hint.configure(text="API key entry is disabled in the demo.")
            self.description.configure(text="Every mode uses fictional replies in this demo.")
            return
        hint = "Leave blank to keep the saved key." if saved else "Paste your OpenAI key here."
        self.key_hint.configure(text=hint + " Windows encrypts it for your account.")
        if self.mode.get() == "cli":
            text = "Use Codex CLI for every review. Naberius skips direct API requests."
        elif self.mode.get() == "saved":
            text = ("Use the saved key, ignoring environment keys. Codex CLI is the fallback." if saved
                    else "Environment keys are ignored. Naberius uses Codex CLI until you save a key.")
        elif self.env_name:
            text = f"{self.env_name} takes priority over your saved key. Codex CLI is the fallback."
        elif saved:
            text = "Using your saved key first. Codex CLI is the fallback."
        else:
            text = "No API key detected. Naberius uses Codex CLI until you add a key."
        self.description.configure(text=text)

    def reset_model(self) -> None:
        self.model_entry.delete(0, "end")
        self.model_entry.insert(0, settings.DEFAULT_MODEL)
        self._mark_pending()

    def show_report(self) -> None:
        try:
            report = settings.read_report()
        except (OSError, ValueError):
            self.notice.configure(text="Could not read the diagnostic report.", fg=CORAL)
            return
        if not report:
            self.notice.configure(text="No report yet. Send a prompt to start a review.", fg=SECONDARY)
            return
        window = tk.Toplevel(self)
        window.title("Naberius | Latest diagnostic report")
        window.transient(self.winfo_toplevel())
        set_window_icon(window)
        window.bind("<Escape>", lambda _: window.destroy())
        body = tk.Text(window, wrap="word", width=70, height=20, font=self.mono, relief="flat",
                       padx=self.px(16), pady=self.px(12), bg=PAPER, fg=TEXT, selectbackground=SELECTION)
        NaberiusViewer._scrollbar(window, body)
        body.pack(fill="both", expand=True)
        body.insert("1.0", report)
        body.configure(state="disabled")
        body.focus_set()

    def save(self) -> None:
        model = self.model_entry.get().strip()
        if not settings.MODEL_ID.fullmatch(model):
            self.notice.configure(text="Enter an API model ID or select Use default.", fg=CORAL)
            self.model_entry.focus_set()
            return
        new_key = bool(self.key_entry.index("end"))
        if new_key:
            try:
                settings.save_key(self.key_entry.get())
            except ValueError:
                self.notice.configure(text="Enter one OpenAI key starting with sk- and no spaces.", fg=CORAL)
                return
            except OSError:
                self.notice.configure(text="Windows could not save the key. Check folder access.", fg=CORAL)
                return
            self.key_entry.delete(0, "end")
        self._describe()
        try:
            settings.save_preferences(self.mode.get(), model, self.diagnostics.get())
        except (ValueError, OSError):
            prefix = "Key saved. " if new_key else ""
            self.notice.configure(text=prefix + "Could not save preferences. Check folder access.", fg=CORAL)
            return
        self.report_button.configure(state="normal" if self.diagnostics.get() else "disabled")
        self.notice.configure(text="Saved. Changes apply to the next prompt.", fg="#85dfb6")

    def remove(self) -> None:
        if not messagebox.askyesno(
            "Remove saved key?",
            "Remove the key saved by Naberius on this PC?\n\n"
            "This leaves environment keys and your OpenAI account unchanged.",
            icon="warning", default=messagebox.NO, parent=self,
        ):
            return
        try:
            settings.remove_key()
        except OSError:
            self.notice.configure(text="Could not remove the saved key. Check folder access.", fg=CORAL)
            return
        self.key_entry.delete(0, "end")
        self._describe()
        self.notice.configure(text="Saved key removed from this PC.", fg=SECONDARY)


def main() -> None:
    if sys.platform != "win32":
        NaberiusViewer("--notify" in sys.argv, None, None).run()
        return
    try:
        settings.expire_report()
    except OSError:
        pass
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateEventW.argtypes = (ctypes.c_void_p, ctypes.c_bool, ctypes.c_bool, ctypes.c_wchar_p)
    kernel32.CreateEventW.restype = ctypes.c_void_p
    kernel32.SetEvent.argtypes = (ctypes.c_void_p,)
    kernel32.SetEvent.restype = ctypes.c_bool
    kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    kernel32.WaitForSingleObject.restype = ctypes.c_uint32
    kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
    kernel32.CloseHandle.restype = ctypes.c_bool
    activation_event = kernel32.CreateEventW(None, False, False, "Local\\NaberiusViewerActivate")
    review_event = kernel32.CreateEventW(None, False, False, "Local\\NaberiusViewerReview")
    mutex = kernel32.CreateMutexW(None, False, "Local\\NaberiusViewer")
    try:
        notify = "--notify" in sys.argv
        if mutex and ctypes.get_last_error() == 183:
            event = review_event if notify else activation_event
            if event:
                kernel32.SetEvent(event)
            return
        NaberiusViewer(notify, activation_event, kernel32, review_event).run()
    finally:
        for handle in (mutex, activation_event, review_event):
            if handle:
                kernel32.CloseHandle(handle)


if __name__ == "__main__":
    main()
