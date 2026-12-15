"""Store Naberius feedback in a local SQLite database."""

from __future__ import annotations

import hashlib
import html
import json
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Iterable
from contextlib import ExitStack, closing
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile


ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "history.sqlite3"
SCHEMA_VERSION = 1
JOB_TIMEOUT = 150  # The hook itself is limited to 120 seconds.
RECOVERY_SECONDS = 300
CATEGORIES = {
    "grammar": "Grammar",
    "spelling": "Spelling",
    "punctuation": "Punctuation & Capitalization",
    "word_choice": "Word Choice",
}
NO_TIP_MESSAGE = "No tip came through, Master. I sent one knock down the line. Two came back."
# Keep the exact wording so old placeholder tips are still recognized on replay.
LEGACY_HINT = "Careful. Summoner, compare the highlighted words with the suggested wording before copying it."
PLACEHOLDER_TIPS = {LEGACY_HINT, LEGACY_HINT.replace("Summoner", "Master")}


def _quote_only_span(original: str, suggestion: str) -> tuple[int, int] | None:
    """Find a rewrite of just the quotation that dropped the surrounding message."""
    if original == suggestion:
        return None
    # First and last delimiters also handle nested quotes written with the same mark.
    source = original.translate(str.maketrans("“”‘’", "\"\"''"))
    for delimiter in ('"', "'", "`"):
        left, right = source.find(delimiter), source.rfind(delimiter)
        if left < 0 or left == right:
            continue
        if delimiter == "'" and ((left and source[left - 1].isalnum()) or
                                 (right + 1 < len(source) and source[right + 1].isalnum())):
            continue
        outside = source[:left] + " " + source[right + 1:]
        if not re.search(r"\w", outside):
            continue
        quoted = re.findall(r"\w+", source[left + 1:right].casefold())
        words = re.findall(r"\w+", suggestion.casefold())
        if not quoted or not words:
            continue
        if quoted == words:
            return left + 1, right
        if (2 <= len(quoted) == len(words) and len(outside.split()) >= 2
                and sum(a != b for a, b in zip(quoted, words)) == 1):
            return left + 1, right
        # Allow small edits inside a longer quotation. Require matching edges
        # so a complete response containing the same words still passes.
        if (len(quoted) >= 5 and quoted[0] == words[0] and quoted[-1] == words[-1]
                and len(words) <= len(quoted) + 1):
            common = sum((Counter(quoted) & Counter(words)).values())
            if common >= 0.8 * max(len(quoted), len(words)):
                return left + 1, right
    return None


def display_suggestion(original: str, suggestion: str) -> str:
    """Restore missing context for old quote-only results without modifying the archive."""
    span = _quote_only_span(original, suggestion)
    if not span:
        return suggestion
    start, end = span
    inner = suggestion.strip()
    if len(inner) > 1 and (inner[0], inner[-1]) in {('"', '"'), ("“", "”"), ("'", "'"), ("‘", "’"), ("`", "`")}:
        inner = inner[1:-1]
    return original[:start] + inner + original[end:]


def _edit_hint(original: str, suggestion: str) -> str:
    """Explain recognizable edits when the model gave no usable explanation."""
    old = re.findall(r"\w+", original.casefold())
    new = re.findall(r"\w+", suggestion.casefold())
    # A short noun pair replaces "X of the Y" with "Y X". Quote only the
    # two ordinary words already present in both versions, never the full input.
    if len(old) == len(new) + 2:
        for i in range(len(old) - 3):
            if old[i + 1:i + 3] != ["of", "the"] or new[i:i + 2] != [old[i + 3], old[i]]:
                continue
            first, second = old[i], old[i + 3]
            if (old[:i] + [second, first] + old[i + 4:] == new
                    and all(re.fullmatch("[a-z]{1,18}", word) for word in (first, second))):
                return (f"Careful. Use “{second} {first}” for a shorter phrase, Master. "
                        f"“{first.capitalize()} of the {second}” works too.")
    for index, (before, after) in enumerate(zip(old, new), 1):
        if before == after:
            continue
        if (index > 1 and old[index - 2] in {"he", "she", "it"} and
                after in {before + "s", before + "es"}):
            return "Careful. Use the verb ending that goes with the subject, Master. I go, but he goes."
        if (index > 1 and old[index - 2] in {"i", "you", "we", "they"} and
                before in {after + "s", after + "es"}):
            return "Careful. Use the plain verb after I, you, we or they, Master. She speaks, but they speak."
        if len(before) == len(after):
            changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
            if len(changed) == 2 and changed[1] == changed[0] + 1:
                i = changed[0]
                if before[i:i + 2] == after[i:i + 2][::-1]:
                    return f"Careful. Master, two letters traded places in word {index}. Swap them back."
        break
    if old == new:
        return "Careful. The words are the same, Master. Check the capitals, punctuation and spacing."
    return ""


def review_tip(original: str, suggestion: str, tip: str, *, new: bool = False) -> tuple[str, str]:
    """Use the actual edit to check the verdict, including on replay of older tips."""
    tip = tip.strip()
    if not tip or not suggestion.strip():
        return "SUGGESTED WORDING", ""
    # Some legacy rewrites lost outer whitespace when the tip was split off.
    unchanged = original == suggestion or (
        not tip.startswith("Careful.") and original.strip() == suggestion.strip()
    )
    if unchanged:
        if tip.startswith("Careful.") or (new and not tip.startswith("Bravo!")):
            return "SUGGESTED WORDING", ""
        if not tip.startswith("Bravo!"):
            tip = "Bravo! " + tip
        return "PRAISE", tip

    # Older releases had no explicit opener. Keep their useful lessons, but
    # replace contradictory compliments with a hint based on the actual edit.
    praise = re.search(
        r"\b(bravo|humbled|masterful|flawless|impeccable|perfectly timed|no mistakes?|"
        r"(?:is|was) (?:a )?(?:clear|precise|excellent|well[- ]written))\b",
        tip, re.I,
    )
    if tip in PLACEHOLDER_TIPS or (not tip.startswith("Careful.") and (praise or (new and not tip.startswith("Use ")))):
        tip = _edit_hint(original, suggestion)
    elif not tip.startswith("Careful."):
        tip = "Careful. " + tip
    return "CORRECTION", tip


def feedback_message(row: sqlite3.Row) -> tuple[str, str]:
    """Use the same words in history, the popup and speech. Keep filler out of saved tips."""
    label, tip = review_tip(row["original_text"], row["suggestion"] or "", row["tip"] or "")
    return (label, tip) if tip else ("NO TIP", NO_TIP_MESSAGE)


@dataclass
class ReviewCounts:
    praise: int = 0
    corrections: int = 0
    no_tip: int = 0
    disputed: int = 0
    categories: Counter[str] = field(default_factory=Counter)

    def add(self, label: str, category: str | None = None, amount: int = 1) -> None:
        if label == "PRAISE":
            self.praise += amount
        elif label == "CORRECTION":
            self.corrections += amount
            if category in CATEGORIES:
                self.categories[category] += amount
        elif label == "DISPUTED":
            self.disputed += amount
        else:
            self.no_tip += amount

    @property
    def prompts(self) -> int:
        return self.praise + self.corrections + self.no_tip + self.disputed

    @property
    def correct_rate(self) -> float | None:
        rated = self.praise + self.corrections
        return self.praise / rated if rated else None


def review_statistics(connection: sqlite3.Connection) -> tuple[ReviewCounts, dict[date, ReviewCounts]]:
    """Group by local day. Normal reads need no original text or suggestion."""
    total = ReviewCounts()
    daily = defaultdict(ReviewCounts)

    def add(local_day, label, category, amount):
        total.add(label, category, amount)
        if local_day:
            try:
                day = date.fromisoformat(local_day)
            except ValueError:
                return  # Invalid legacy dates still contribute to the overall counts.
            daily[day].add(label, category, amount)

    for row in connection.execute(
        """SELECT date(created_utc, 'localtime') AS local_day,
                  CASE WHEN rating = 'disputed' THEN 'DISPUTED' ELSE verdict END AS label,
                  COALESCE(category_override, category) AS effective_category, COUNT(*)
           FROM feedback WHERE verdict IS NOT NULL GROUP BY local_day, label, effective_category"""
    ):
        add(*row)
    # A pre-upgrade hook can finish between opening the database and reading it.
    for row in connection.execute(
        """SELECT date(created_utc, 'localtime') AS local_day, original_text, suggestion, tip, category
           FROM feedback WHERE verdict IS NULL"""
    ):
        add(row["local_day"], feedback_message(row)[0], row["category"], 1)
    return total, dict(daily)


def split_feedback(text: str, original: str = "") -> tuple[str, str]:
    plain = text.strip()
    header = re.match(r"(?:\*\*)?Better wording:(?:\*\*)?[ \t]*", plain, re.IGNORECASE)
    if not header:
        return plain, ""
    body = plain[header.end():]
    parts = re.split(r"\r?\n\s*(?:\*\*)?Tip:(?:\*\*)?\s*", body, maxsplit=1, flags=re.IGNORECASE)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()

    # Some two-line responses omit "Tip:". Never speak a line of the original as a tip.
    lines = body.splitlines()
    if len(lines) == 2 and "\n" not in original and "\r" not in original:
        second = lines[1].strip()
        if second.startswith(("Careful. ", "Bravo! ")) and re.search(r"\b(?:Master|Summoner)\b", second):
            return lines[0].strip(), second
    return body.strip(), ""


def _upgrade(db: sqlite3.Connection) -> None:
    """Hold a single writer lock while an old database is upgraded in place."""
    db.execute("BEGIN IMMEDIATE")
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise sqlite3.DatabaseError("This history needs a newer version of Naberius.")
    if version == SCHEMA_VERSION:
        return
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_utc TEXT NOT NULL,
            session_id TEXT,
            turn_id TEXT,
            mode TEXT NOT NULL,
            original_text TEXT NOT NULL,
            feedback TEXT NOT NULL,
            suggestion TEXT,
            tip TEXT,
            category TEXT,
            verdict TEXT,
            rating TEXT,
            category_override TEXT,
            result_file TEXT NOT NULL
        )
        """
    )
    columns = {row["name"] for row in db.execute("PRAGMA table_info(feedback)")}
    for column in ("suggestion", "tip", "category", "verdict", "rating", "category_override"):
        if column not in columns:
            db.execute(f"ALTER TABLE feedback ADD COLUMN {column} TEXT")
    db.execute("CREATE INDEX IF NOT EXISTS feedback_turn ON feedback(turn_id, session_id)")
    db.execute("CREATE INDEX IF NOT EXISTS needs_verdict ON feedback(id) WHERE verdict IS NULL")
    # Previous reviews have no queued work. An upgrade must never read history aloud.
    db.execute(
        """CREATE TABLE IF NOT EXISTS review_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            turn_key TEXT UNIQUE,
            started_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            state TEXT NOT NULL,
            feedback_id INTEGER UNIQUE REFERENCES feedback(id) ON DELETE CASCADE
        )"""
    )
    db.execute("CREATE INDEX IF NOT EXISTS delivery_state ON review_jobs(state, feedback_id)")
    db.execute("PRAGMA user_version = 1")


def _fill_verdicts(db: sqlite3.Connection) -> None:
    """Read only the partial index on current databases. Also handle old in-flight writers."""
    if not db.execute("SELECT 1 FROM feedback WHERE verdict IS NULL LIMIT 1").fetchone():
        return
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    for row in db.execute(
        "SELECT id, original_text, feedback, suggestion, tip FROM feedback WHERE verdict IS NULL"
    ):
        suggestion, tip = row["suggestion"], row["tip"]
        if (suggestion is None or tip is None or
                (not tip and suggestion == row["feedback"] and suggestion.lower().startswith("better wording:"))):
            suggestion, tip = split_feedback(row["feedback"], row["original_text"])
        label, _ = feedback_message(dict(original_text=row["original_text"], suggestion=suggestion, tip=tip))
        db.execute(
            "UPDATE feedback SET suggestion = ?, tip = ?, verdict = ? WHERE id = ?",
            (suggestion, tip, label, row["id"]),
        )


def connect(*, timeout: float = 8) -> sqlite3.Connection:
    ROOT.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=timeout)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise sqlite3.DatabaseError("This history needs a newer version of Naberius.")
        if version < SCHEMA_VERSION:
            # Concurrent first launches can get SQLITE_BUSY immediately when
            # switching journal modes, even with a connection busy timeout.
            for delay in (0.01, 0.025, 0.05, 0.1, 0.2, 0.4, None):
                try:
                    db.execute("PRAGMA journal_mode = WAL").fetchone()
                    break
                except sqlite3.OperationalError as exc:
                    if delay is None or "locked" not in str(exc).lower():
                        raise
                    time.sleep(delay)
            _upgrade(db)
        _fill_verdicts(db)
        db.commit()
        return db
    except Exception:
        db.close()
        raise


def _submission_key(record: dict, *, legacy: bool = False) -> str | None:
    """Codex can deliver several distinct messages during a single running turn."""
    turn = record.get("turn_id")
    if not isinstance(turn, str) or not turn.strip():
        return None
    identity = [record.get("session_id") or "", turn]
    if not legacy and "original_text" in record:
        identity.append(record["original_text"])
    return hashlib.sha256(json.dumps(identity, ensure_ascii=True).encode("ascii")).hexdigest()


def _existing_submission(db: sqlite3.Connection, record: dict) -> sqlite3.Row | None:
    # Match existing reviews directly, including rows saved before the key changed.
    return db.execute(
        """SELECT id, feedback FROM feedback
           WHERE turn_id = ? AND COALESCE(session_id, '') = ? AND original_text = ? LIMIT 1""",
        (record["turn_id"], record.get("session_id") or "", record.get("original_text")),
    ).fetchone()


def begin_review(record: dict) -> dict:
    """Reserve a message before contacting a model. Keep only its hash until it is reviewed."""
    key = _submission_key(record)
    now = int(time.time())
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM review_jobs WHERE feedback_id IS NULL AND updated_at < ?", (now - 86400,))
        if key is not None and _existing_submission(db, record):
            return {"duplicate": True}
        previous = db.execute("SELECT * FROM review_jobs WHERE turn_key = ?", (key,)).fetchone()
        if previous:
            if previous["feedback_id"] or (previous["state"] == "reviewing"
                                           and previous["updated_at"] > now - JOB_TIMEOUT):
                return {"duplicate": True}
            db.execute("DELETE FROM review_jobs WHERE id = ?", (previous["id"],))
        job = db.execute(
            "INSERT INTO review_jobs(turn_key, started_at, updated_at, state) VALUES (?, ?, ?, 'reviewing')",
            (key, now, now),
        )
        return {"job_id": job.lastrowid}


def fail_review(job_id: int, state: str = "failed") -> None:
    """Late errors, including a viewer launch failure, must never undo a successful insert."""
    if state not in ("failed", "request_failed", "invalid_reply", "storage_failed"):
        raise ValueError("Unknown failure state.")
    with closing(connect()) as db, db:
        db.execute(
            "UPDATE review_jobs SET state = ?, updated_at = ? WHERE id = ? AND state = 'reviewing'",
            (state, int(time.time()), job_id),
        )


def recent_activity(db: sqlite3.Connection) -> list[sqlite3.Row]:
    """Report progress with timestamps and IDs only. Leave timed-out jobs eligible for retry."""
    now = int(time.time())
    return db.execute(
        """SELECT id, started_at, feedback_id,
                  CASE WHEN state = 'reviewing' AND updated_at <= ? THEN 'timed_out'
                       WHEN state = 'pending' AND updated_at < ? THEN 'missed'
                       WHEN state = 'speaking' AND updated_at < ? THEN 'interrupted'
                       ELSE state END AS status
           FROM review_jobs WHERE updated_at >= ? ORDER BY id DESC LIMIT 20""",
        (now - JOB_TIMEOUT, now - RECOVERY_SECONDS, now - 120, now - 86400),
    ).fetchall()


def pending_reviews(db: sqlite3.Connection, after: int = 0) -> list[sqlite3.Row]:
    """Return the fresh unsent queue in save order, including simultaneous cold starts."""
    return db.execute(
        """SELECT f.id, f.original_text, f.suggestion, f.tip
           FROM review_jobs j JOIN feedback f ON f.id = j.feedback_id
           WHERE j.state = 'pending' AND j.feedback_id > ? AND j.updated_at >= ?
           ORDER BY j.feedback_id""",
        (after, int(time.time()) - RECOVERY_SECONDS),
    ).fetchall()


def mark_delivery(row_id: int, state: str) -> None:
    if state not in ("speaking", "completed", "dismissed", "muted", "audio_failed"):
        raise ValueError("Unknown notification state.")
    with closing(connect(timeout=0.04)) as db, db:
        db.execute(
            """UPDATE review_jobs SET state = ?, updated_at = ?
               WHERE feedback_id = ? AND state IN ('pending', 'speaking')""",
            (state, int(time.time()), row_id),
        )


class InvalidReview(ValueError):
    """A retryable model response error. Messages must never contain user text."""


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise InvalidReview("Duplicate JSON field.")
    return fields


def apply_edits(original: str, edits: object) -> str:
    """Resolve all matches against the same untouched string before applying any edit."""
    if not isinstance(edits, list):
        raise InvalidReview("Expected an array of edits.")
    if not edits:
        return original
    spans = []
    for edit in edits:
        if not isinstance(edit, dict) or edit.keys() != {"original", "replacement"}:
            raise InvalidReview("Expected an original and replacement in each edit.")
        before, after = edit["original"], edit["replacement"]
        if not isinstance(before, str) or not before or not isinstance(after, str) or before == after:
            raise InvalidReview("Empty match, invalid text or unchanged edit.")
        if re.search(r"[\r\n]", before + after):
            raise InvalidReview("Edits must stay on one line.")
        if re.search(r"[\x00\ud800-\udfff]", after) or after.count("\u2014") > before.count("\u2014"):
            raise InvalidReview("Unsupported character in a replacement.")
        start = original.find(before)
        if start == -1:
            raise InvalidReview("Match absent from the original.")
        if start != original.rfind(before):
            raise InvalidReview("Ambiguous match. Include more context.")
        spans.append((start, start + len(before), after))

    parts = []
    offset = 0
    for start, end, replacement in sorted(spans):
        if start < offset:
            raise InvalidReview("Overlapping edits.")
        parts.extend((original[offset:start], replacement))
        offset = end
    parts.append(original[offset:])
    suggestion = "".join(parts)
    if not suggestion.strip() or suggestion == original:
        raise InvalidReview("Edits produced empty or unchanged wording.")
    if _quote_only_span(original, suggestion):
        raise InvalidReview("Missing text around a quotation.")
    return suggestion


# These are conservative consistency checks on *new* replies. They do not
# try to grade arbitrary English or change a writer's words themselves.
_MARKS = {
    "comma": ",", "semicolon": ";", "colon": ":", "question mark": "?",
    "apostrophe": "'\u2019", "hyphen": "-", "period": ".", "full stop": ".",
    "exclamation mark": "!", "exclamation point": "!",
}
_OBVIOUS_AGREEMENT = re.compile(
    r"(?:(?:he|she|it) (?:are|were|have|do|go|fly|run|walk|eat|work|look|need|want|like|say|seem|speak)"
    r"|(?:we|they|you) (?:is|has|does|goes|flies|runs|walks|eats|works|looks|needs|wants|likes|says|seems|speaks)"
    r"|i (?:is|are|has|does|goes|flies|runs|walks|eats|works|looks|needs|wants|likes|says|seems|speaks))[.!]?",
    re.I,
)


def _check_lesson(original: str, suggestion: str, tip: str, category: str | None) -> None:
    if original == suggestion:
        # Only stand-alone declarations. Leave questions, code, quoted text,
        # longer clauses and constructions such as "Let it fly" to the tutor.
        if _OBVIOUS_AGREEMENT.fullmatch(original.strip()):
            raise InvalidReview("Check the subject and verb again before giving praise.")
        if re.match(r"(?:Master,\s+)?(?:change|replace|correct|capitalize|add a comma)\b", tip, re.I):
            raise InvalidReview("An unchanged message needs praise, not a correction.")
        return

    old = re.findall(r"\w+", original.casefold())
    new = re.findall(r"\w+", suggestion.casefold())
    lost = len(old) - len(new)
    if lost >= 2 and (
        len(new) * 2 <= len(old) or (lost >= 4 and lost * 4 >= len(old)) or
        len(re.findall(r"[.!?]+(?=\s|$)", original)) > len(re.findall(r"[.!?]+(?=\s|$)", suggestion))
    ):
        raise InvalidReview("Keep every sentence and condition. Use smaller edits.")
    negative = (r"\b(?:not|never|no|without|cannot|(?:do|does|did|is|are|was|were|have|has|had|"
                r"could|would|should|ca|wo|must|need)n['\u2019]?t)\b")
    if re.search(negative, original, re.I) and not re.search(negative, suggestion, re.I):
        raise InvalidReview("Preserve the writer's negation and intended meaning.")

    if category == "word_choice" and re.search(
        r"\b(?:both (?:are )?(?:fine|correct|work)|works? too|(?:is|sounds?|reads?) (?:a bit )?"
        r"(?:shorter|smoother|punchier|more concise)|just (?:a )?preference)\b", tip, re.I
    ):
        raise InvalidReview("Leave style preferences alone. Only correct an actual error.")

    for name, marks in _MARKS.items():
        action = re.search(
            rf"\b(add|insert|put|drop|delete|omit|remove)\s+(?:(?:a|an|the|one|another|that|extra)\s+)*{name}s?\b",
            tip, re.I,
        )
        if action:
            before = sum(original.count(c) for c in marks)
            after = sum(suggestion.count(c) for c in marks)
            adding = action[1].lower() in {"add", "insert", "put"}
            if (adding and not after) or (not adding and not before):
                raise InvalidReview("Teach a punctuation change that actually appears in the edits.")

    # Check explicit targets, not incidental quotes in jokes or examples.
    target = re.match(r'''(?:Master,\s+)?(?:use|write|spell it)\s+["\u201c]([^"\u201d]+)["\u201d]''', tip, re.I)
    if target:
        # The closing punctuation of a spoken quotation can sit inside
        # the quotes even when the corrected phrase is mid-sentence.
        words = re.findall(r"\w+", target[1].casefold())
        matches = (" " + " ".join(words) + " " in " " + " ".join(new) + " "
                   if words else target[1] in suggestion)
        if not matches:
            raise InvalidReview("Use the actual corrected wording in the lesson.")


def _edited_review(original: str, fields: object, *, categorized: bool) -> tuple[str, str, str | None]:
    if not isinstance(fields, dict):
        raise InvalidReview("Expected a review object.")
    # Accept the previous two-field schema for hooks already running during installation.
    legacy = not categorized and fields.keys() == {"edits", "tip"}
    if not legacy and fields.keys() != {"edits", "category", "tip"}:
        raise InvalidReview("Expected edits, a category and a spoken tip.")
    suggestion = apply_edits(original, fields["edits"])
    category = fields.get("category")
    if not legacy:
        if suggestion == original and category is not None:
            raise InvalidReview("Use a null category when there are no edits.")
        if suggestion != original and (not isinstance(category, str) or category not in CATEGORIES):
            raise InvalidReview("Choose one allowed category for the main correction.")
    opener = "Bravo!" if suggestion == original else "Careful."
    tip = fields["tip"]
    if not isinstance(tip, str):
        raise InvalidReview("Missing spoken tip.")
    # Tolerate an echoed opening only if it agrees with the verified edits.
    tip = tip.strip().removeprefix(opener).strip()
    if (not re.search(r"\w", tip) or tip == "Use" or len(tip.splitlines()) != 1
            or re.search(r"[\x00\u2014\ud800-\udfff]", tip) or len(tip) + len(opener) + 1 > 150
            or tip.startswith(("Careful.", "Bravo!")) or f"Careful. {tip}" in PLACEHOLDER_TIPS):
        raise InvalidReview("Missing, invalid or contradictory spoken tip.")
    if categorized:
        _check_lesson(original, suggestion, tip, category)
    return suggestion, f"{opener} {tip}", category


def _legacy_review(original: str, record: dict[str, object], fields: object) -> tuple[str, str]:
    """An older hook may still be finishing a submission during an upgrade."""
    if "response" in record:
        if not isinstance(fields, dict) or fields.keys() != {"suggestion", "tip"}:
            raise InvalidReview("Incomplete legacy review.")
        suggestion, tip = fields["suggestion"], fields["tip"]
    else:
        suggestion, tip = split_feedback(record.get("feedback", ""), original)

    if not isinstance(suggestion, str) or not suggestion.strip() or not isinstance(tip, str):
        raise InvalidReview("Incomplete legacy review.")
    if _quote_only_span(original, suggestion):
        raise InvalidReview("Missing text around a quotation.")
    tip = tip.strip()
    content = re.sub(r"^(?:Bravo!|Careful\.(?:\s+Use)?)\s*", "", tip)
    if not re.search(r"\w", content) or len(tip.splitlines()) != 1:
        raise InvalidReview("Incomplete legacy tip.")
    _, tip = review_tip(original, suggestion, tip, new=True)
    if not tip:
        raise InvalidReview("Missing legacy tip.")
    return suggestion, tip


def save_review(record: dict[str, object]) -> dict[str, object]:
    """Validate a hook response before opening SQLite or creating a result."""
    original = record.get("original_text")
    if not isinstance(original, str) or not original.strip():
        raise ValueError("Expected the original writing")
    try:
        fields = None
        if "response" in record:
            if not record["response"]:
                raise InvalidReview("No complete model reply.")
            try:
                fields = json.loads(record["response"], object_pairs_hook=_unique_fields)
            except InvalidReview:
                raise
            except (TypeError, ValueError, RecursionError):
                raise InvalidReview("Invalid JSON reply.") from None
        if "review_format" in record or (isinstance(fields, dict) and "edits" in fields):
            suggestion, tip, category = _edited_review(
                original, fields, categorized=record.get("review_format") == "edits-v2"
            )
        else:
            suggestion, tip = _legacy_review(original, record, fields)
            category = None
    except InvalidReview as error:
        if "review_format" in record:
            return {"retry": True, "reason": str(error)}
        return {"retry": True}

    # The human-readable archive is never parsed back into fields. A rewrite can
    # contain literal lines such as "Tip: ..." that belong to the writer.
    feedback = f"Better wording: {suggestion}\nTip: {tip}"
    return _store_record({**record, "feedback": feedback}, (suggestion, tip), category)


def _atomic_write(path: Path, data: bytes) -> None:
    file = NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(file.name)
    try:
        with file:
            file.write(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _archive(record: dict, stamp: datetime, undo: ExitStack) -> None:
    path = _saved_result_path(record["result_file"])
    latest = ROOT / "latest.md"
    if not path or path.exists() or latest.is_symlink():
        raise OSError("Unexpected archive path.")
    path.parent.mkdir(exist_ok=True)
    previous = latest.read_bytes() if latest.exists() else None
    markdown = (
        f"# Naberius\n\nTime: {stamp:%Y-%m-%d %H:%M:%S UTC}\nMode: {html.escape(record['mode'])}\n\n"
        f"## Original text\n\n<pre>{html.escape(record['original_text'])}</pre>\n\n"
        f"## Feedback\n\n<pre>{html.escape(record['feedback'])}</pre>\n"
    ).encode("utf-8")
    _atomic_write(path, markdown)
    undo.callback(path.unlink, missing_ok=True)
    _atomic_write(latest, markdown)
    if previous is None:
        undo.callback(latest.unlink, missing_ok=True)
    else:
        undo.callback(_atomic_write, latest, previous)


def _store_record(record: dict, parsed: tuple[str, str] | None, category: str | None) -> dict:
    original = record.get("original_text")
    feedback = record.get("feedback")
    mode = record.get("mode")
    result_file = record.get("result_file")
    if not all(isinstance(value, str) for value in (original, feedback, mode, result_file)):
        raise ValueError("Naberius storage input is incomplete")
    suggestion, tip = parsed if parsed is not None else split_feedback(feedback, original)
    label = feedback_message(dict(original_text=original, suggestion=suggestion, tip=tip))[0]
    key = _submission_key(record)
    with closing(connect()) as db, ExitStack() as undo:
        db.execute("BEGIN IMMEDIATE")
        existing = _existing_submission(db, record) if key is not None else None
        if existing:
            return {**existing, "duplicate": True}

        stamp = datetime.now(timezone.utc)
        now = int(stamp.timestamp())
        cursor = db.execute(
            """INSERT INTO feedback
               (created_utc, session_id, turn_id, mode, original_text, feedback, suggestion,
                tip, category, verdict, result_file) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (stamp.isoformat(timespec="seconds"), record.get("session_id"), record.get("turn_id"),
             mode, original, feedback, suggestion, tip, category, label, result_file),
        )
        row_id = cursor.lastrowid
        if "job_id" in record:
            # A hook that started before this upgrade reserved only the session
            # and turn. Allow that job to finish, then record its exact message key.
            changed = db.execute(
                """UPDATE review_jobs SET feedback_id = ?, updated_at = ?, state = 'pending', turn_key = ?
                   WHERE id = ? AND state = 'reviewing' AND (turn_key IS ? OR turn_key IS ?)""",
                (row_id, now, key, record["job_id"], key, _submission_key(record, legacy=True)),
            )
            if not changed.rowcount:
                raise ValueError("This review is no longer active.")
        else:
            # An older hook can still finish during an upgrade.
            db.execute(
                """INSERT INTO review_jobs(turn_key, started_at, updated_at, state, feedback_id)
                   VALUES (?, ?, ?, 'pending', ?)
                   ON CONFLICT(turn_key) DO UPDATE SET
                       updated_at = excluded.updated_at, state = 'pending', feedback_id = excluded.feedback_id
                   WHERE review_jobs.feedback_id IS NULL""",
                (key, now, now, row_id),
            )

        result = {"id": row_id, "feedback": feedback}
        if record.get("write_archive") is True:
            # Serialize latest.md with saves and deletes. A locked Markdown copy
            # must not lose a paid review or suppress its desktop notification.
            try:
                _archive(record, stamp, undo)
            except OSError:
                undo.close()
                db.execute("UPDATE feedback SET result_file = '' WHERE id = ?", (row_id,))
                result["archive_failed"] = True
        db.commit()
        undo.pop_all()
        return result


def save(record: dict[str, object], *, parsed: tuple[str, str] | None = None,
         category: str | None = None) -> int:
    return _store_record(record, parsed, category)["id"]


def _saved_result_path(value: str) -> Path | None:
    """Return a result file only when it is inside Naberius's results folder."""
    results_dir = ROOT / "results"
    if results_dir.is_symlink():
        return None
    resolved_dir = results_dir.resolve()
    if not resolved_dir.is_relative_to(ROOT.resolve()):
        return None
    if Path(value).is_symlink():
        return None
    candidate = Path(value).resolve()
    if candidate.parent != resolved_dir or candidate.suffix.lower() != ".md":
        return None
    return candidate


def set_rating(row_id: int, rating: str | None) -> bool:
    """A personal judgment leaves the original verdict and archive intact."""
    if rating not in (None, "helpful", "disputed"):
        raise ValueError("Unknown feedback rating.")
    with closing(connect()) as db, db:
        return bool(db.execute(
            "UPDATE feedback SET rating = ? WHERE id = ?", (rating, row_id),
        ).rowcount)


def set_category(row_id: int, category: str | None) -> bool:
    """Reset with None. Always retain the model's primary label."""
    if category is not None and category not in CATEGORIES:
        raise ValueError("Unknown correction category.")
    with closing(connect()) as db, db:
        return bool(db.execute(
            """UPDATE feedback SET category_override = NULLIF(?, category)
               WHERE id = ? AND verdict = 'CORRECTION'""", (category, row_id),
        ).rowcount)


def delete_feedback(row_id: int) -> bool:
    """Keep the single-result interface for callers outside the viewer."""
    return bool(delete_feedback_batch([row_id]))


def delete_feedback_batch(row_ids: Iterable[int]) -> set[int]:
    """Delete the confirmed IDs in one transaction and update latest.md once."""
    ids = set()
    for row_id in row_ids:
        if type(row_id) is not int or not 0 < row_id < 2**63:
            raise ValueError("A positive result ID is required")
        ids.add(row_id)
    if not ids:
        return set()

    with closing(connect()) as db, ExitStack() as restore:
        db.execute("BEGIN IMMEDIATE")
        placeholders = ",".join("?" for _ in ids)
        rows = db.execute(
            f"SELECT id, result_file FROM feedback WHERE id IN ({placeholders})", tuple(ids)
        ).fetchall()
        if not rows:
            return set()
        deleted = {row["id"] for row in rows}
        newest_id = db.execute("SELECT MAX(id) FROM feedback").fetchone()[0]
        db.executemany("DELETE FROM feedback WHERE id = ?", ((i,) for i in deleted))

        # An older installation may have more than one row pointing to a file.
        files = {row["result_file"] for row in rows}
        placeholders = ",".join("?" for _ in files)
        shared = db.execute(
            f"SELECT result_file FROM feedback WHERE result_file IN ({placeholders})", tuple(files)
        )
        files.difference_update(row["result_file"] for row in shared)
        archives = {path for name in files if (path := _saved_result_path(name)) and path.is_file()}
        latest = ROOT / "latest.md"
        previous = latest.read_bytes() if not latest.is_symlink() and latest.is_file() else None
        newest_removed = next((row for row in rows if row["id"] == newest_id), None)
        update_latest = newest_removed is not None and _saved_result_path(newest_removed["result_file"]) not in archives

        # Restore files if an unlink, the latest copy, or the SQLite commit fails.
        for path in archives:
            contents = path.read_bytes()
            update_latest |= previous == contents
            path.unlink()
            restore.callback(path.write_bytes, contents)

        report = ROOT / "diagnostics.json"
        if not report.is_symlink() and report.is_file():
            contents = report.read_bytes()
            try:
                metadata = json.loads(contents)
            except (ValueError, RecursionError):
                metadata = None
            review_id = metadata.get("review_id") if isinstance(metadata, dict) else None
            if type(review_id) is int and review_id in deleted:
                report.unlink()
                restore.callback(report.write_bytes, contents)

        if previous is not None and update_latest:
            newest = db.execute("SELECT result_file FROM feedback ORDER BY id DESC LIMIT 1").fetchone()
            replacement = _saved_result_path(newest["result_file"]) if newest else None
            restore.callback(latest.write_bytes, previous)
            if replacement and replacement.is_file():
                latest.write_bytes(replacement.read_bytes())
            else:
                latest.unlink(missing_ok=True)
        db.commit()
        restore.pop_all()
        return deleted


if __name__ == "__main__":
    data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    if data.get("action") == "begin":
        result = begin_review(data)
    elif data.get("action") == "failed":
        fail_review(data["job_id"], data.get("state", "failed"))
        result = {"job_id": data["job_id"]}
    else:
        result = save_review(data)
    if data.get("diagnostics") is True and not result.get("duplicate"):
        try:
            import naberius_settings

            naberius_settings.save_report(data, result)
        except (ImportError, OSError, ValueError, RecursionError):
            # Logging is optional. A successful insert must still reach the caller.
            pass
    print(json.dumps(result))
