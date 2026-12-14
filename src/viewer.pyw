"""Naberius history viewer and desktop feedback alert."""

from __future__ import annotations

import ctypes
import difflib
import re
import sqlite3
import sys
import tkinter as tk
from contextlib import closing
from datetime import datetime
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
from tkinter import font as tkfont, messagebox, ttk
from typing import TYPE_CHECKING

from naberius_alert import BADGES, BONE, CRANE, INK, BroadcastAlert, draw_badge, portrait, station_id
from naberius_store import connect, delete_feedback_batch, display_suggestion, feedback_message

if TYPE_CHECKING:
    from voice import SpeechMotion, WindowsVoice

if sys.platform == "win32":
    import naberius_settings as settings


BACKGROUND = "#141518"
PAPER = "#1d1f23"
HEADER = "#25272c"
CONTROL = "#32353b"
TEXT = "#efebe3"
SECONDARY = "#bcbec7"
SELECTION = "#3b4558"
CORAL = "#ff806d"
BASE_SIZE = 17


def pixel_icon(root: tk.Tk, rows: tuple[str, ...], color: str, scale: int) -> tk.PhotoImage:
    """Use the broadcast's pixel symbols on the quieter viewer controls."""
    image = tk.PhotoImage(master=root, width=len(rows[0]), height=len(rows))
    for y, row in enumerate(rows):
        for run in re.finditer("#+", row):
            image.put(color, to=(run.start(), y, run.end(), y + 1))
    return image.zoom(scale)


class NaberiusViewer:
    def __init__(self, notify_on_start: bool, activation_event: int | None, kernel32: object,
                 review_event: int | None = None) -> None:
        self.root = tk.Tk()
        self.root.title("Naberius")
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
        self.voice_session: WindowsVoice | None = None
        self.voice_startup: Thread | None = None
        self.speech_thread: Thread | None = None
        self.voice_alert: BroadcastAlert | None = None
        self.speech_events: SimpleQueue[SpeechMotion | int] = SimpleQueue()

        self.reading_size = BASE_SIZE
        self.settings_page: SettingsPage | None = None
        self._theme()
        self._masthead()
        self.status = tk.StringVar(master=self.root)
        page = self.page = tk.Frame(self.root, bg=BACKGROUND)
        page.pack(fill="both", expand=True, padx=px(20), pady=(px(14), px(10)))
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)
        self._history(page)
        self._feedback(page)
        self._comparison(page)
        self.compact = False
        page.bind("<Configure>", self._fit_history)
        self.tip_card.bind("<Configure>", self._fit_history)
        self.root.bind("<Configure>", self._resize)
        self._text_size(0)

        self.last_seen_id = self.latest_id()
        self.refresh(select_latest=True)
        if notify_on_start and self.last_seen_id:
            self.root.after_idle(self.show_alert, self.last_seen_id)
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
        style.configure("TButton", padding=(px(12), px(7)), width=0, anchor="center",
                        background=CONTROL, foreground=TEXT, borderwidth=0, relief="flat",
                        focusthickness=1, focuscolor=CORAL)
        style.map("TButton", background=[("disabled", HEADER), ("pressed", "#464952"),
                                        ("active", "#41444c")],
                  foreground=[("disabled", "#90939d"), ("active", BONE)])
        style.configure("Copy.TButton", padding=(px(10), px(5)), foreground=TEXT)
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
        self._set_icon()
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
        ttk.Button(header, text="Refresh", command=self.refresh).pack(side="right")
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

    def open_settings(self, _event: tk.Event | None = None) -> None:
        if self.settings_page is not None:
            return
        self.settings_page = SettingsPage(self)
        self.page.pack_forget()
        self.history_controls.pack_forget()
        self.brand.itemconfigure(self.section, text="SETTINGS")
        self.back_button.pack(side="right")
        self.settings_page.pack(fill="both", expand=True)
        self.settings_page.key_entry.focus_set()

    def close_settings(self, _event: tk.Event | None = None) -> None:
        if self.settings_page is None:
            return
        self.settings_page.destroy()
        self.settings_page = None
        self.back_button.pack_forget()
        self.brand.itemconfigure(self.section, text="WRITING HISTORY")
        self.history_controls.pack(side="right")
        self.page.pack(fill="both", expand=True, padx=self.px(20), pady=(self.px(14), self.px(10)))
        self.settings_button.focus_set()

    def _set_icon(self) -> None:
        # The Windows icon includes hand-drawn variants for the smallest sizes.
        try:
            if sys.platform == "win32":
                self.root.iconbitmap(str(Path(__file__).with_name("naberius.ico")))
            else:
                icon = tk.PhotoImage(master=self.root, file=str(Path(__file__).with_name("naberius.png")))
                self.root.iconphoto(True, icon, self.emblem)
        except tk.TclError:
            self.root.iconphoto(True, self.emblem)

    def _resize(self, event: tk.Event) -> None:
        if event.widget is not self.root:
            return
        px = self.px
        compact = event.height < px(550)
        if compact != self.compact:
            self.compact = compact
            self.header.configure(pady=px(3 if compact else 10))
            self.tip_card.grid_configure(pady=(0, px(7 if compact else 14)))
            self.tip_body.grid_configure(pady=px(6 if compact else 14))
            self.speak_button.grid_configure(pady=px(6 if compact else 14))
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
            area, columns=("time", "mode", "preview", "id"), displaycolumns=("id", "preview", "time", "mode"),
            show="tree headings", selectmode="extended", height=1
        )
        for name, title in (("#0", "FEEDBACK"), ("id", "ID"), ("preview", "ORIGINAL TEXT"),
                            ("time", "TIME (UTC)"), ("mode", "MODE")):
            self.listing.heading(name, text=title, anchor="w")
            self.listing.column(name, width=px(100), minwidth=px(100), anchor="w", stretch=name == "preview")
        self._scrollbar(area, self.listing)
        self.listing.pack(fill="both", expand=True)
        self.listing.bind("<<TreeviewSelect>>", self.show_selected)
        self.listing.bind("<ButtonPress-1>", lambda _: self.listing.focus_set())
        self.listing.bind("<Control-a>", self._select_all)
        self.listing.bind("<Delete>", self.delete_selected)
        self.previews: dict[str, str] = {}
        self.preview_width = 0
        self.preview_timer: str | None = None
        self.keep_selection_visible = False
        self.listing.bind("<Configure>", self._schedule_previews)
        self.listing.bind("<ButtonRelease-1>", self._schedule_previews)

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
                    + self.px(7 if self.compact else 14) + self.px(160))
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
        for name, minimum, sample in (("#0", 146, "  Correction"), ("time", 172, "28 May 2026  20:58"),
                                      ("mode", 108, "CLI fallback")):
            padding = px(26) + self.icons["CORRECTION"].width() if name == "#0" else px(30)
            needed = max(px(minimum), self.list_font.measure(sample) + padding)
            column = self.listing.column(name)
            width = column["width"] if column["width"] > column["minwidth"] else needed
            self.listing.column(name, minwidth=needed, width=max(needed, width))
        self.preview_width = 0
        if self.listing.winfo_ismapped():
            self._schedule_previews()
        self._size_id_column()

    def _size_id_column(self) -> None:
        # Size for the highest stored ID, even when old rows have been removed.
        digits = max(3, len(next(iter(self.previews), "")))
        minimum = self.list_font.measure("#" + "8" * digits) + self.px(28)
        column = self.listing.column("id")
        width = column["width"] if column["width"] > column["minwidth"] else minimum
        self.listing.column("id", minwidth=minimum, width=max(minimum, width))

    def _schedule_previews(self, _event: tk.Event | None = None) -> None:
        # Tk updates the stretch column after delivering the resize event.
        if self.preview_timer:
            self.root.after_cancel(self.preview_timer)
        self.preview_timer = self.root.after(100, self._fit_previews)

    def _fit_previews(self) -> None:
        self.preview_timer = None
        # Treeview can only scroll to the selected row once the resize is complete.
        if self.keep_selection_visible:
            self.keep_selection_visible = False
            active = self._active_item()
            if active:
                self.listing.see(active)
        width = self.listing.column("preview", "width")
        if self.preview_width == width:
            return
        self.preview_width = width
        self.listing.heading("preview", text="PREVIEW" if width < self.px(120) else "ORIGINAL TEXT")
        limit = width - self.px(30)
        for item, line in self.previews.items():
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
        status = tk.Label(right, textvariable=self.status, font=self.ui_font,
                          bg=BACKGROUND, fg=SECONDARY, anchor="e", width=1)
        status.pack(side="bottom", fill="x", pady=(px(8), 0),
                    ipady=max(0, (self.delete_button.winfo_reqheight() - status.winfo_reqheight()) // 2))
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
    def _scrollbar(parent: tk.Frame, widget: tk.Text | ttk.Treeview) -> None:
        bar = ttk.Scrollbar(parent, orient="vertical", command=widget.yview)

        def update(first: str, last: str) -> None:
            if float(first) <= 0 and float(last) >= 1:
                bar.pack_forget()
            elif not bar.winfo_manager():
                bar.pack(side="right", fill="y", before=widget)
            bar.set(first, last)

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
        # Exclude Tk's final sentinel newline, preserving the writer's own whitespace.
        button = ttk.Button(header, text=" " + action, state="disabled", image=self.copy_icon,
                            compound="left", style="Copy.TButton",
                            command=lambda: self.copy_text(text.get("1.0", "end-1c"), title))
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
        self._fit_tip()

    def show_diff(self, original: str, suggestion: str) -> None:
        old_tokens = re.findall(r"\s+|[^\s]+", original)
        new_tokens = re.findall(r"\s+|[^\s]+", suggestion)
        self.original.configure(state="normal")
        self.suggestion.configure(state="normal")
        self.original.delete("1.0", "end")
        self.suggestion.delete("1.0", "end")
        for kind, old_start, old_end, new_start, new_end in difflib.SequenceMatcher(
            None, old_tokens, new_tokens, autojunk=False
        ).get_opcodes():
            old_part = "".join(old_tokens[old_start:old_end])
            new_part = "".join(new_tokens[new_start:new_end])
            if old_part:
                if kind == "equal" or not suggestion.strip():
                    self.original.insert("end", old_part)
                else:
                    self.original.insert("end", old_part, "removed")
            if new_part:
                if kind == "equal":
                    self.suggestion.insert("end", new_part)
                else:
                    self.suggestion.insert("end", new_part, "added")
        self.original.configure(state="disabled")
        self.suggestion.configure(state="disabled")
        self.original.yview_moveto(0)
        self.suggestion.yview_moveto(0)
        self.copy_original_button.configure(state="normal" if original else "disabled")
        self.copy_suggestion_button.configure(state="normal" if suggestion else "disabled")

    def latest_id(self) -> int:
        with closing(connect()) as connection:
            row = connection.execute("SELECT COALESCE(MAX(id), 0) FROM feedback").fetchone()
            return int(row[0])

    def refresh(self, select_latest: bool = False) -> None:
        selected = () if select_latest else self.listing.selection()
        anchor = self.listing.focus()
        try:
            with closing(connect()) as connection:
                rows = connection.execute(
                    "SELECT id, created_utc, mode, original_text, suggestion, tip "
                    "FROM feedback ORDER BY id DESC LIMIT 500"
                ).fetchall()
            self.listing.delete(*self.listing.get_children())
            self.previews.clear()
            for row in rows:
                preview = " ".join(row["original_text"].split())
                if len(preview) > 180:
                    preview = preview[:179].rstrip() + "…"
                self.previews[str(row["id"])] = preview
                label, _ = feedback_message(row)
                try:
                    stamp = datetime.fromisoformat(row["created_utc"]).strftime("%d %b %Y  %H:%M")
                except ValueError:
                    stamp = row["created_utc"]
                mode = "CLI fallback" if row["mode"].startswith("CLI fallback") else row["mode"]
                self.listing.insert(
                    "", "end", iid=str(row["id"]), text="  " + label.capitalize(),
                    image=self.icons[label], values=(stamp, mode, preview, f"#{row['id']}"),
                )
            self._size_id_column()
            self.preview_width = 0
            if self.listing.winfo_ismapped():
                self._fit_previews()
            remaining = [item for item in selected if self.listing.exists(item)]
            if not selected and rows:
                remaining = [str(rows[0]["id"])]
            if remaining:
                target = anchor if anchor in remaining else remaining[0]
                self.listing.selection_set(*remaining)
                self.listing.focus(target)
                self.listing.see(target)
            self.show_selected()
            self.status.set("1 recent result" if len(rows) == 1 else f"{len(rows)} recent results")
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
        text = f"Delete {count} selected…" if count > 1 else "Delete selected…"
        self.delete_button.configure(text=text, state="normal" if count else "disabled")
        active = self._active_item()
        if not active:
            self.show_diff("", "")
            self.set_feedback_card("FEEDBACK", "Select a result to read it." if self.previews else "No feedback saved.")
            return
        with closing(connect()) as connection:
            row = connection.execute(
                "SELECT original_text, suggestion, tip FROM feedback WHERE id = ?",
                (int(active),),
            ).fetchone()
        if row:
            original = row["original_text"]
            self.show_diff(original, display_suggestion(original, row["suggestion"] or ""))
            self.set_feedback_card(*feedback_message(row))

    def set_feedback_card(self, label: str, text: str) -> None:
        bg = {"PRAISE": "#1c3029", "CORRECTION": "#332a20", "NO TIP": "#212c3c"}.get(label, HEADER)
        self.tip_card.configure(bg=bg)
        self.badge.delete("all")
        self.badge.configure(bg=bg)
        if label in BADGES:
            draw_badge(self.badge, label, lambda value: self.px(value * 5 / 6))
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
            self.read_new_reviews()
        self.root.after(60, self.check_review_event)

    def poll(self) -> None:
        if self.activation_event and self.kernel32.WaitForSingleObject(self.activation_event, 0) == 0:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        self.read_new_reviews()
        self.root.after(1200, self.poll)

    def read_new_reviews(self) -> None:
        try:
            with closing(connect()) as connection:
                unseen = connection.execute(
                    "SELECT id, original_text, tip, suggestion FROM feedback WHERE id > ? ORDER BY id",
                    (self.last_seen_id,),
                ).fetchall()
            if unseen:
                self.refresh(select_latest=len(self.listing.selection()) <= 1)
                for row in unseen:
                    self.queue_alert(row)
                    self.last_seen_id = row["id"]
        except sqlite3.Error as error:
            self.status.set(f"Database error: {error}")

    def show_alert(self, result_id: int) -> None:
        with closing(connect()) as connection:
            row = connection.execute(
                "SELECT id, original_text, suggestion, tip FROM feedback WHERE id = ?", (result_id,)
            ).fetchone()
        if row:
            self.queue_alert(row)

    def queue_alert(self, row: sqlite3.Row | None = None) -> None:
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
        self.alerts[alert] = result_id
        alert.bind("<Destroy>", self.on_alert_closed)
        self.stack_alerts()

    def on_alert_closed(self, event: tk.Event) -> None:
        if event.widget in self.alerts:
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
            if self.voice_alert is not None:
                # Keep the first popup hidden until its own audio is ready.
                if alert is not self.voice_alert:
                    alert.show_next()
                return
            self.start_voice(alert)
            if self.voice_alert is not None:
                return
            alert.finish_playback(failed=True)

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

        def play() -> None:
            # Only the main thread may update the Tk widgets.
            result = 1
            try:
                if startup is not None:
                    startup.join()
                if session is None:
                    result = play_feedback(tip_id, self.speech_events.put)
                elif not session.output.stopping.is_set():
                    result = play_feedback(tip_id, self.speech_events.put, session=session)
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
            if alert in self.alerts:
                alert.sync_speech(event)
                self.status.set("Naberius voice is playing.")
                # Another tip may have arrived while this one was being prepared.
                self.stack_alerts()
            self.root.after(12, self.check_voice_result, alert)
            return
        self.speech_thread = None
        self.voice_alert = None
        code = event
        if alert in self.alerts:
            if not code and alert.started is None:
                # A deleted review can finish without ever supplying audio.
                alert.destroy()
            else:
                alert.finish_playback(failed=bool(code))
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
            if self.voice_session is not None:
                self.voice_session.output.stopping.set()
                for worker in (self.voice_startup, self.speech_thread):
                    if worker is not None:
                        worker.join()
                self.voice_session.close()


class SettingsPage(tk.Frame):
    """Edit the Windows tutor without loading a saved secret into Tk."""

    def __init__(self, viewer: NaberiusViewer) -> None:
        super().__init__(viewer.root, bg=BACKGROUND)
        self.px = px = viewer.px
        self.font = viewer.ui_font
        self.mono = viewer.small_caps
        self.env_name = settings.environment_source()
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
        saved = settings.has_key()
        for value, option in self.options.items():
            prefix = "✓  " if value == self.mode.get() else ""
            option.configure(text=prefix + settings.MODES[value])
        self.key_state.configure(text="KEY SAVED" if saved else "NO SAVED KEY",
                                 fg="#85dfb6" if saved else SECONDARY)
        self.remove_button.configure(state="normal" if saved else "disabled")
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
