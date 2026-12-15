"""Local history queries and word differences. Nothing here requires Tk or a model."""

from __future__ import annotations

import difflib
import random
import re
import sqlite3
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta

from naberius_store import CATEGORIES, ReviewCounts, display_suggestion, feedback_message

PAGE_SIZE = 500
VERDICTS = {"PRAISE": "Praise", "CORRECTION": "Corrections", "NO TIP": "No tip",
            "HELPFUL": "Helpful", "DISPUTED": "Disputed"}
MAX_WORK = 350_000


def layout_breaks(text: str) -> Iterator[int]:
    """Find inexpensive display-only line breaks on unusually long lines."""
    if len(text) <= 2048:
        return
    start = 0
    for line in text.splitlines(keepends=True):
        end = start + len(line)
        while end - start > 2048:
            space = text.rfind(" ", start + 800, start + 1200)
            start = space + 1 if space >= 0 else start + 1200
            yield start
        start = end


def diff_parts(original: str, suggestion: str) -> Iterator[tuple[str, str, bool]]:
    """Yield exact, reconstructible word runs with a bounded cost on repetitive text."""
    if original == suggestion or not suggestion.strip():
        yield original, suggestion, False
        return
    before = re.findall(r"\s+|\S+", original)
    after = re.findall(r"\s+|\S+", suggestion)
    start, i, j = 0, len(before), len(after)
    while start < min(i, j) and before[start] == after[start]:
        start += 1
    while i > start and j > start and before[i-1] == after[j-1]:
        i -= 1
        j -= 1
    if start:
        common = "".join(before[:start])
        yield common, common, False
    left, right = before[start:i], after[start:j]
    # Spaces and repeated words otherwise create millions of candidate
    # matches. Keep exact runs at the edges, even for a huge pasted log.
    large = len(left) * len(right) > MAX_WORK
    coarse = max(len(left), len(right)) > 12_000
    if large and not coarse:
        frequency = Counter(right)
        limit = len(right) // 100 + 1 if len(right) >= 200 else len(right)
        coarse = sum(frequency[w] for w in left if frequency[w] <= limit) > MAX_WORK
    if coarse:
        yield "".join(left), "".join(right), True
    else:
        matcher = difflib.SequenceMatcher(None, left, right, autojunk=large)
        for kind, a, b, c, d in matcher.get_opcodes():
            yield "".join(left[a:b]), "".join(right[c:d]), kind != "equal"
    if i < len(before):
        common = "".join(before[i:])
        yield common, common, False


@dataclass(frozen=True)
class HistoryFilter:
    query: str = ""
    verdict: str = ""
    category: str = ""
    start: date | None = None
    end: date | None = None
    matches: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if self.verdict and self.verdict not in VERDICTS:
            raise ValueError("Choose a feedback type from the list.")
        if self.category and self.category not in CATEGORIES:
            raise ValueError("Choose a correction category from the list.")
        if self.start and self.end and self.start > self.end:
            raise ValueError("The start date must be on or before the end date.")

    def describe(self) -> str:
        parts = [self.query, VERDICTS.get(self.verdict), CATEGORIES.get(self.category)]
        if self.matches:
            parts.append("Matching changes")
        if self.start == self.end and self.start:
            parts.append(self.start.isoformat())
        else:
            if self.start:
                parts.append("From " + self.start.isoformat())
            if self.end:
                parts.append("Through " + self.end.isoformat())
        return " · ".join(part for part in parts if part)

    def sql(self) -> tuple[str, list]:
        clauses, values = [], []
        if self.matches:
            placeholders = ",".join("?" for _ in self.matches)
            clauses.append(f"id IN ({placeholders}) AND rating IS NOT 'disputed'")
            values.extend(self.matches)
        if re.fullmatch(r"#[0-9]{1,19}", self.query):
            clauses.append("id = ?")
            row_id = int(self.query[1:])
            values.append(row_id if row_id < 2**63 else -1)
        elif self.query:
            clauses.append("(instr(lower(original_text), lower(?)) OR instr(lower(suggestion), lower(?)) "
                           "OR instr(lower(tip), lower(?)))")
            values.extend([self.query] * 3)
        if self.verdict in ("HELPFUL", "DISPUTED"):
            clauses.append("rating = ?")
            values.append(self.verdict.lower())
        elif self.verdict:
            clauses.append("verdict = ? AND rating IS NOT 'disputed'")
            values.append(self.verdict)
        if self.category:
            clauses.append("verdict = 'CORRECTION' AND COALESCE(category_override, category) = ?")
            values.append(self.category)
            if self.verdict != "DISPUTED":
                clauses.append("rating IS NOT 'disputed'")
        if self.start:
            clauses.append("date(created_utc, 'localtime') >= ?")
            values.append(self.start.isoformat())
        if self.end:
            clauses.append("date(created_utc, 'localtime') <= ?")
            values.append(self.end.isoformat())
        return (" WHERE " + " AND ".join(clauses) if clauses else ""), values


def history_page(db: sqlite3.Connection, filters: HistoryFilter, page: int = 0) -> tuple[list, int, int]:
    """Return one page plus the total size and the page number after deletions."""
    where, values = filters.sql()
    # Only the fixed SQL fragments above enter the query. Search terms including
    # percent, quotes and underscores are bound literal text.
    count = db.execute("SELECT COUNT(*) FROM feedback" + where, values).fetchone()[0]
    page = max(0, min(page, (count - 1) // PAGE_SIZE))
    rows = db.execute(
        """SELECT id, created_utc, mode, substr(original_text, 1, 512) AS original_text, verdict, rating,
                  COALESCE(category_override, category) AS category
           FROM feedback""" + where + " ORDER BY id DESC LIMIT ? OFFSET ?",
        [*values, PAGE_SIZE, page * PAGE_SIZE],
    ).fetchall()
    return rows, count, page


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    counts: ReviewCounts
    active_days: int


def periods(daily: dict[date, ReviewCounts], end: date, days: int) -> tuple[Period, Period]:
    """Two equal local calendar windows. Sum graded prompts, never daily percentages."""
    if days not in (7, 30):
        raise ValueError("Select a 7 or 30 day window.")

    def window(last: date) -> Period:
        start = last - timedelta(days=days - 1)
        total, active = ReviewCounts(), 0
        for i in range(days):
            entry = daily.get(start + timedelta(days=i))
            if entry is not None:
                total.praise += entry.praise
                total.corrections += entry.corrections
                total.no_tip += entry.no_tip
                total.disputed += entry.disputed
                total.categories.update(entry.categories)
                active += int(entry.prompts > 0)
        return Period(start, last, total, active)

    return window(end), window(end - timedelta(days=days))


@dataclass(frozen=True)
class Change:
    before: str
    after: str
    ids: tuple[int, ...]


def short_corrections(db: sqlite3.Connection, period: Period) -> list[sqlite3.Row]:
    """A bounded local sample. Skip ambiguous, disputed and very long practice items."""
    return db.execute(
        """SELECT id, original_text, suggestion, tip, COALESCE(category_override, category) AS category
           FROM feedback
           WHERE verdict = 'CORRECTION' AND rating IS NOT 'disputed'
             AND length(original_text) BETWEEN 1 AND 220 AND length(suggestion) BETWEEN 1 AND 220
             AND date(created_utc, 'localtime') BETWEEN ? AND ?
           ORDER BY id DESC LIMIT 200""",
        (period.start.isoformat(), period.end.isoformat()),
    ).fetchall()


def changes(rows: list[sqlite3.Row]) -> list[Change]:
    """Group short, single replacements. Keep spelling and case, ignore spacing alone."""
    groups: dict[tuple[str, str], list[int]] = {}
    for row in rows:
        source = row["original_text"]
        suggestion = display_suggestion(source, row["suggestion"])
        edits = [(a.strip(), b.strip()) for a, b, edited in diff_parts(source, suggestion) if edited]
        if len(edits) != 1:
            continue
        old, new = edits[0]
        while old and new and old[-1] == new[-1] and old[-1] in ".!?,":
            old, new = old[:-1], new[:-1]
        if (not old or not new or old == new or max(len(old), len(new)) > 24
                or not all(re.fullmatch(r"[A-Za-z '\u2019,.!?-]+", text)
                           and re.search("[A-Za-z]", text) for text in (old, new))):
            continue
        groups.setdefault((old, new), []).append(row["id"])
    return sorted((Change(a, b, tuple(ids)) for (a, b), ids in groups.items()),
                  key=lambda change: (-len(change.ids), -change.ids[0]))


def practice_cards(rows: list[sqlite3.Row], *, rng=random) -> list[tuple[int, str, str, int, str]]:
    """Sample distinct saved examples. The answer is the saved suggestion, not an external grade."""
    choices = {}
    for row in rows:
        source = row["original_text"]
        suggestion = display_suggestion(source, row["suggestion"])
        a, b = " ".join(source.split()), " ".join(suggestion.split())
        if (not a or not b or a == b or max(len(a), len(b)) > 150 or
                any(len(word) > 35 for word in (a + " " + b).split())):
            continue
        choices.setdefault(a, (row["id"], a, b, feedback_message(row)[1]))
    cards = []
    for row_id, a, b, tip in rng.sample(list(choices.values()), min(5, len(choices))):
        correct = rng.randrange(2)
        cards.append((row_id, a if correct else b, b if correct else a, correct, tip))
    return cards
