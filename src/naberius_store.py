"""Store Naberius feedback in a local SQLite database."""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from collections import Counter
from collections.abc import Iterable
from contextlib import ExitStack, closing
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "history.sqlite3"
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


def connect() -> sqlite3.Connection:
    ROOT.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 10000")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute(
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
            result_file TEXT NOT NULL
        )
        """
    )
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(feedback)")}
    if "suggestion" not in columns:
        connection.execute("ALTER TABLE feedback ADD COLUMN suggestion TEXT")
    if "tip" not in columns:
        connection.execute("ALTER TABLE feedback ADD COLUMN tip TEXT")
    # Older versions put the whole response in suggestion if the tip label was absent.
    for row in connection.execute(
        """SELECT id, original_text, feedback FROM feedback
           WHERE suggestion IS NULL OR tip IS NULL
              OR (tip = '' AND suggestion = feedback AND feedback LIKE 'Better wording:%')"""
    ):
        suggestion, tip = split_feedback(row["feedback"], row["original_text"])
        connection.execute(
            "UPDATE feedback SET suggestion = ?, tip = ? WHERE id = ?",
            (suggestion, tip, row["id"]),
        )
    connection.commit()
    return connection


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


def _edited_review(original: str, fields: object) -> tuple[str, str]:
    if not isinstance(fields, dict) or fields.keys() != {"edits", "tip"}:
        raise InvalidReview("Expected edits and a spoken tip.")
    suggestion = apply_edits(original, fields["edits"])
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
    return suggestion, f"{opener} {tip}"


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
            suggestion, tip = _edited_review(original, fields)
        else:
            suggestion, tip = _legacy_review(original, record, fields)
    except InvalidReview as error:
        if "review_format" in record:
            return {"retry": True, "reason": str(error)}
        return {"retry": True}

    # The human-readable archive is never parsed back into fields. A rewrite can
    # contain literal lines such as "Tip: ..." that belong to the writer.
    feedback = f"Better wording: {suggestion}\nTip: {tip}"
    row_id = save({**record, "feedback": feedback}, parsed=(suggestion, tip))
    return {"id": row_id, "feedback": feedback}


def save(record: dict[str, object], *, parsed: tuple[str, str] | None = None) -> int:
    original = record.get("original_text")
    feedback = record.get("feedback")
    mode = record.get("mode")
    result_file = record.get("result_file")
    if not all(isinstance(value, str) for value in (original, feedback, mode, result_file)):
        raise ValueError("Naberius storage input is incomplete")
    suggestion, tip = parsed if parsed is not None else split_feedback(feedback, original)

    connection = connect()
    try:
        cursor = connection.execute(
            """
            INSERT INTO feedback
                (created_utc, session_id, turn_id, mode, original_text, feedback, suggestion, tip, result_file)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                record.get("session_id"),
                record.get("turn_id"),
                mode,
                original,
                feedback,
                suggestion,
                tip,
                result_file,
            ),
        )
        connection.commit()
        return int(cursor.lastrowid)
    finally:
        connection.close()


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
    result = save_review(data)
    if data.get("diagnostics") is True:
        try:
            import naberius_settings

            naberius_settings.save_report(data, result)
        except (ImportError, OSError, ValueError, RecursionError):
            # Logging is optional. A successful insert must still reach the caller.
            pass
    print(json.dumps(result))
