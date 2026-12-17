"""Run the real viewer with fictional reviews. No hook, installation or model is needed."""

from __future__ import annotations

import json
import random
import runpy
import shutil
import sys
import tempfile
import tkinter as tk
from collections import Counter
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, time, timedelta, timezone
from itertools import cycle
from pathlib import Path
from tkinter import ttk
from typing import NamedTuple
from unittest.mock import patch
from uuid import uuid4

import naberius_settings as settings
import naberius_store as store
import voice

SRC = Path(__file__).resolve().parent


class Sample(NamedTuple):
    text: str
    lesson: str
    category: str | None = None
    before: str = ""
    after: str = ""

    def reply(self) -> str:
        edits = [{"original": self.before, "replacement": self.after}] if self.before else []
        return json.dumps({"edits": edits, "category": self.category, "tip": self.lesson})


CRANE = Sample("The crane carry a warning.",
               "One crane carries a warning, Master. Nineteen legions carry the paperwork.",
               "grammar", "carry", "carries")
MIC = Sample("Please check teh microphone.",
             "Spell it “the,” Master. My microphone just repeated both versions.",
             "spelling", "teh", "the")
BOOK = Sample("Bring the book hear.",
              "Use “here” for a place, Master. I can hear the pages turning.",
              "word_choice", "hear", "here")
CLOCK = Sample("the clock struck twice.",
               "Start with a capital T, Master. I heard both strikes.",
               "punctuation", "the", "The")
SIGNAL = Sample("The signal came back at midnight.",
                "Midnight puts a clock on the silence, Master. I was counting the seconds.")
BELL = Sample("The bell do not work.", "One bell does, Master. Two bells do. I hear a third.",
              "grammar", "do", "does")
FEATHER = Sample("One feather carry a secret.", "A single feather carries it, Master. Two might tell.",
                 "grammar", "carry", "carries")
RADIO = Sample("The radio have a pulse.", "One radio has a pulse, Master. Mine just skipped a beat.",
               "grammar", "have", "has")
DARK = Sample("The screen went dark.\nI kept typing.", "That second sentence moves through the dark, Master.")
PRAISE = (
    SIGNAL, DARK,
    Sample("Leave a light on for the last crane.", "“The last crane” gives me a place to land, Master."),
    Sample("The bell rang underwater.", "You gave the bell a sound I can almost feel, Master."),
    Sample("Only the echo knew my name.", "Giving the echo a memory was a fine touch, Master."),
)
FIXES = (
    CRANE, MIC, BOOK, CLOCK, BELL, FEATHER, RADIO,
    Sample("Check the adress on the envelope.", "Two d’s in “address,” Master. The letter came back twice.",
           "spelling", "adress", "address"),
    Sample("Who rang the bell", "Close a direct question with a question mark, Master. I know who rang it.",
           "punctuation", "bell", "bell?"),
    Sample("The room was very quite.", "“Quiet” means silent, Master. “Quite” tells you how much.",
           "word_choice", "quite", "quiet"),
)
# Different contexts for the same recurring change in Progress.
MORE_SUBJECTS = (
    ("This wire", "my voice"), ("The wind", "a distant song"), ("One envelope", "two seals"),
    ("The river", "a name"), ("The last train", "a single passenger"), ("Her voice", "a warning"),
)
# Stable IDs make the README tour work on any date. Most recent first.
RECENT = (CRANE, MIC, SIGNAL, BOOK, CLOCK, Sample("The receiver clicked.", ""),
          BELL, DARK, FEATHER, RADIO)
PAIR = (
    Sample("One crane guard the gate.", "One crane guards, Master. Nineteen legions guard. I left the gate unlocked.",
           "grammar", "guard", "guards"),
    Sample("I knocked once. The door knocked twice.",
           "You gave the door the last word, Master. I was on the other side."),
)


@contextmanager
def demo_profile(now: datetime | None = None) -> Iterator[Path]:
    """Keep every writable path, including the speech worker's log, in one fresh directory."""
    with tempfile.TemporaryDirectory(prefix="naberius-demo-") as directory:
        root = Path(directory)
        if sys.platform == "win32":
            shutil.copyfile(SRC / "speak.ps1", root / "speak.ps1")
        with (patch.multiple(store, ROOT=root, DB_PATH=root / "history.sqlite3"),
              patch.object(settings, "ROOT", root),
              patch.multiple(voice, ROOT=root, CUE=root / "cue.wav", ERROR=root / "sound_error.txt")):
            _seed(now or datetime.now(timezone.utc))
            yield root


def sample_history(now: datetime) -> Iterator[tuple[datetime, Sample]]:
    """Spread 590 earlier reviews across local dates, leaving gaps on the calendar."""
    rng = random.Random(19)
    days = [day for day in range(1, 60) if day % 9 not in (2, 3)]
    counts = Counter(rng.choices(days, weights=[rng.randint(1, 9) for _ in days], k=590))
    today = now.astimezone().date()
    contexts = cycle(MORE_SUBJECTS)
    for day in sorted(counts, reverse=True):
        morning = datetime.combine(today - timedelta(days=day), time(9))
        for index in range(counts[day]):
            stamp = (morning + timedelta(minutes=index * 9)).astimezone(timezone.utc)
            examples = PRAISE if rng.random() < 0.66 - day / 130 else FIXES
            example = rng.choice(examples)
            if example.before == "carry":
                subject, what = next(contexts)
                example = Sample(f"{subject} carry {what}.",
                                 f"“{subject}” is singular, Master. Give it “carries.”",
                                 "grammar", "carry", "carries")
            yield stamp, example
    for index, example in reversed(list(enumerate(RECENT))):
        yield now - timedelta(minutes=2 * index), example


def _seed(now: datetime) -> None:
    rows = []
    for number, (stamp, item) in enumerate(sample_history(now), 1):
        suggestion = item.text.replace(item.before, item.after) if item.before else item.text
        tip = (("Careful. " if item.before else "Bravo! ") + item.lesson) if item.lesson else ""
        rating = "disputed" if number in (24, 183, 401) else "helpful" if number == 594 else None
        mode = "CLI" if number % 3 == 1 else "API"
        rows.append((stamp.isoformat(timespec="seconds"), mode, item.text, suggestion, tip, item.category, rating))
    # Leave verdicts to the same local classifier used when opening older histories.
    with closing(store.connect()) as db, db:
        db.executemany(
            """INSERT INTO feedback(created_utc, mode, original_text, suggestion, tip, category,
                                    rating, feedback, result_file) VALUES (?, ?, ?, ?, ?, ?, ?, '', '')""", rows)
        # An expired notification and a failed request are different cases in Activity.
        jobs = [(597, "pending", 360), (598, "muted", 240), (599, "dismissed", 120),
                (None, "request_failed", 60), (600, "completed", 0)]
        db.executemany(
            "INSERT INTO review_jobs(feedback_id, state, started_at, updated_at) VALUES (?, ?, ?, ?)",
            [(row, status, int(now.timestamp()) - age - 4, int(now.timestamp()) - age)
             for row, status, age in jobs])
    settings.save_preferences("auto", settings.DEFAULT_MODEL, diagnostics=True)
    settings.save_report({"mode": "API", "response": CRANE.reply()}, {"id": 600})


def send_samples(viewer) -> None:
    """Two different messages in one turn go through the real validator and notification queue."""
    turn = str(uuid4())
    for index, sample in enumerate(PAIR):
        message = dict(session_id="demo", turn_id=turn, original_text=sample.text)
        job = store.begin_review(message)
        record = dict(**message, **job, mode="Demo", review_format="edits-v2", response=sample.reply(),
                      result_file=str(store.ROOT / "results" / f"{turn}-{index}.md"), write_archive=True)
        result = store.save_review(record)
        settings.save_report(record, result)
    viewer.read_new_reviews()


def open_demo():
    # Skip the installed viewer's single-instance events and startup notification.
    viewer_class = runpy.run_path(str(SRC / "viewer.pyw"))["NaberiusViewer"]
    viewer = viewer_class(False, None, None, demo=True)
    px = viewer.px
    strip = tk.Frame(viewer.root, bg="#282135", padx=px(20), pady=px(4))
    strip.pack(after=viewer.header, fill="x")
    tk.Label(strip, text="LOCAL DEMO", bg=strip["bg"], fg="#dfbfff", font=viewer.small_caps).pack(side="left")
    tk.Label(strip, text="No model calls. Changes reset on close.", font=viewer.ui_font,
             bg=strip["bg"], fg="#efebe3").pack(side="left", padx=px(14))
    ttk.Button(strip, text="Send two samples", command=lambda: send_samples(viewer),
               style="Strip.TButton").pack(side="right")
    viewer.root.minsize(px(720), px(460))
    return viewer


def main() -> None:
    with demo_profile():
        open_demo().run()


if __name__ == "__main__":
    main()
