#!/usr/bin/env python3
"""Import MacWhisper Markdown summaries and text transcripts into a Logseq file graph."""

from __future__ import annotations

import argparse
import fcntl
import json
import logging
import os
import re
import stat
import tempfile
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable


LOG = logging.getLogger("macwhisper-logseq-importer")
DEFAULT_EXPORT_DIR = Path.home() / "Documents" / "mac-whisper-transcripts"
DEFAULT_GRAPH_DIR = Path.home() / "Documents" / "logseq"
DEFAULT_STATE_DIR = Path.home() / "Library" / "Application Support" / "MacWhisperLogseqImporter"
DEFAULT_PAIR_WINDOW_MINUTES = 5
STABLE_SCANS_REQUIRED = 2

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "januar": 1, "februar": 2, "märz": 3, "maerz": 3, "april": 4, "mai": 5, "juni": 6,
    "juli": 7, "august": 8, "september": 9, "oktober": 10, "november": 11, "dezember": 12,
}
DATE_LINE_RE = re.compile(
    r"^\s*\*{0,2}Date:\*{0,2}\s*(\d{1,2})\.?\s+([\wäöüÄÖÜß]+)\s+(\d{4})\s+at\s+(\d{1,2}):(\d{2})\s*$",
    re.IGNORECASE | re.MULTILINE,
)
TITLE_LINE_RE = re.compile(r"^\s*#\s+(.+?)\s*#*\s*$", re.MULTILINE)
TITLE_BULLET_RE = re.compile(r"^[ \t]*[-+*]\s+\*{0,2}Title\*{0,2}\s*:\s*(.*?)\s*$", re.IGNORECASE | re.MULTILINE)
TRANSCRIPT_TIME_RE = re.compile(
    r"(?P<date>20\d{2}-\d{2}-\d{2})[ _](?P<hour>\d{2})_(?P<minute>\d{2})_(?P<second>\d{2})"
)
BULLET_RE = re.compile(r"^(?P<indent>[ \t]*)(?:[-+*])\s+(?P<text>.*)$")


class ImportErrorForMeeting(Exception):
    """A per-meeting error that should be logged without stopping other imports."""


@dataclass
class Bullet:
    text: str
    children: list["Bullet"] = field(default_factory=list)


@dataclass(frozen=True)
class SummaryExport:
    path: Path
    title: str
    meeting_datetime: datetime
    summary_text: str

    @property
    def meeting_id(self) -> str:
        return self.meeting_datetime.strftime("%Y-%m-%dT%H:%M")


@dataclass(frozen=True)
class ImportPair:
    summary: SummaryExport
    transcript_path: Path


def parse_meeting_datetime(markdown: str) -> datetime:
    match = DATE_LINE_RE.search(markdown)
    if not match:
        raise ValueError("Markdown export has no readable **Date:** line")
    day, month_name, year, hour, minute = match.groups()
    month = MONTHS.get(month_name.casefold())
    if month is None:
        raise ValueError(f"unsupported month name in Date line: {month_name}")
    return datetime(int(year), month, int(day), int(hour), int(minute))


def parse_title(markdown: str) -> str:
    title_match = TITLE_BULLET_RE.search(markdown)
    if title_match:
        explicit_title = clean_label(title_match.group(1))
        if explicit_title:
            return explicit_title

    heading_match = TITLE_LINE_RE.search(markdown)
    if not heading_match:
        raise ValueError("Markdown export has no top-level title")

    heading_title = clean_label(heading_match.group(1))
    after_heading = markdown[heading_match.end():]
    for line in after_heading.splitlines():
        candidate = line.strip()
        if not candidate:
            continue
        if re.fullmatch(r"-{3,}|\*{3,}|_{3,}", candidate):
            continue
        unbulleted = re.sub(r"^(?:[-+*])\s+", "", candidate)
        if re.match(r"^\*{0,2}(?:Date|Duration|Participants?|Title)\s*:", unbulleted, re.IGNORECASE):
            continue
        if re.match(
            r"^\*{0,2}(?:Summary|Key points|Decisions|Open questions|Action items)\*{0,2}\s*:",
            unbulleted,
            re.IGNORECASE,
        ):
            break
        candidate = re.sub(r"^(?:[-+*])\s+", "", candidate)
        candidate = clean_label(candidate)
        if candidate and candidate.casefold() != "meeting - teams":
            return candidate
    if heading_title and heading_title.casefold() != "meeting - teams":
        return heading_title
    raise ValueError("Markdown export has no usable meeting title; waiting for a re-export")


def clean_label(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^\*{1,2}(.*?)\*{1,2}$", r"\1", text).strip()
    text = text.strip("`*_ ").strip()
    return text[:-1].rstrip() if text.endswith(":") else text


def parse_bullet_tree(markdown: str) -> list[Bullet]:
    roots: list[Bullet] = []
    stack: list[tuple[int, list[Bullet]]] = [(-1, roots)]
    for line in markdown.splitlines():
        match = BULLET_RE.match(line)
        if not match:
            continue
        if re.match(r"^\*{0,2}Title\*{0,2}\s*:", match.group("text"), re.IGNORECASE):
            continue
        indent_text = match.group("indent").expandtabs(4)
        indent = len(indent_text)
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        node = Bullet(clean_label(match.group("text")))
        stack[-1][1].append(node)
        stack.append((indent, node.children))
    return roots


def neutralize_logseq_syntax(text: str, *, preserve_page_links: bool = False) -> str:
    """Neutralize Logseq markup, optionally retaining valid page references."""
    text = unicodedata.normalize("NFC", text)
    page_links: list[str] = []
    if preserve_page_links:
        def stash_page_link(match: re.Match[str]) -> str:
            page_links.append(match.group(0))
            return f"\ue000{len(page_links) - 1}\ue001"

        text = re.sub(r"\[\[[^\[\]\r\n]+\]\]", stash_page_link, text)
    text = text.replace("[[", "[［").replace("]]", "］]")
    text = text.replace("((", "(（").replace("))", "）)")
    text = text.replace("{{", "{ {").replace("}}", "} }")
    text = text.replace("::", "∷")
    text = text.replace("#", "＃")
    text = text.replace("<!--", "‹!--").replace("-->", "--›")
    for index, page_link in enumerate(page_links):
        text = text.replace(f"\ue000{index}\ue001", page_link)
    return text


def render_summary(markdown: str) -> str:
    roots = parse_bullet_tree(markdown)
    sections = [
        node for node in roots
        if not clean_label(node.text).casefold().startswith("participants:")
        and clean_label(node.text).casefold() != "participants"
    ]
    if not any(clean_label(node.text).casefold() == "summary" for node in sections):
        raise ValueError("Markdown export has no Summary section")

    output = ["- Summary"]

    def emit(node: Bullet, depth: int) -> None:
        label = neutralize_logseq_syntax(clean_label(node.text), preserve_page_links=True)
        if label:
            output.append("\t" * depth + "- " + label)
        for child in node.children:
            emit(child, depth + 1)

    for section in sections:
        name = clean_label(section.text)
        if name.casefold() == "summary":
            for child in section.children:
                emit(child, 1)
        else:
            emit(Bullet(name, section.children), 1)
    if len(output) == 1:
        raise ValueError("Markdown export's Summary section has no summary items")
    return "\n".join(output)


def parse_summary_export(path: Path) -> SummaryExport:
    markdown = path.read_text(encoding="utf-8-sig")
    return SummaryExport(
        path=path,
        title=parse_title(markdown),
        meeting_datetime=parse_meeting_datetime(markdown),
        summary_text=render_summary(markdown),
    )


def parse_transcript_datetime(path: Path) -> datetime | None:
    match = TRANSCRIPT_TIME_RE.search(path.stem)
    if not match:
        return None
    try:
        return datetime.strptime(
            f"{match.group('date')} {match.group('hour')}:{match.group('minute')}:{match.group('second')}",
            "%Y-%m-%d %H:%M:%S",
        )
    except ValueError:
        return None


def collect_files(export_dir: Path) -> list[Path]:
    return sorted(
        path for path in export_dir.rglob("*")
        if path.is_file() and path.suffix.casefold() in {".md", ".txt"}
    )


def file_signature(path: Path) -> str:
    info = path.stat()
    return f"{info.st_size}:{info.st_mtime_ns}"


def update_observations(paths: Iterable[Path], state: dict) -> set[str]:
    old = state.setdefault("observed", {})
    current: dict[str, dict[str, object]] = {}
    stable: set[str] = set()
    for path in paths:
        key = str(path.resolve())
        try:
            signature = file_signature(path)
        except OSError as error:
            LOG.warning("Cannot inspect export %s: %s", path.name, error)
            continue
        previous = old.get(key, {})
        scans = int(previous.get("stable_scans", 0)) + 1 if previous.get("signature") == signature else 1
        current[key] = {"signature": signature, "stable_scans": scans}
        if scans >= STABLE_SCANS_REQUIRED:
            stable.add(key)
    state["observed"] = current
    return stable


def find_pairs(
    export_files: list[Path],
    stable_paths: set[str] | None,
    pair_window_minutes: int = DEFAULT_PAIR_WINDOW_MINUTES,
) -> tuple[list[ImportPair], list[str]]:
    errors: list[str] = []
    summaries_by_id: dict[str, list[SummaryExport]] = {}
    transcripts: list[tuple[Path, datetime]] = []
    for path in export_files:
        if stable_paths is not None and str(path.resolve()) not in stable_paths:
            continue
        if path.suffix.casefold() == ".md":
            try:
                summary = parse_summary_export(path)
                summaries_by_id.setdefault(summary.meeting_id, []).append(summary)
            except (OSError, UnicodeError, ValueError) as error:
                errors.append(f"Cannot parse summary {path.name}: {error}")
        elif path.suffix.casefold() == ".txt":
            transcript_dt = parse_transcript_datetime(path)
            if transcript_dt is not None:
                transcripts.append((path, transcript_dt))
            else:
                errors.append(f"Cannot read date/time from transcript filename: {path.name}")

    candidate_pairs: list[ImportPair] = []
    claims: dict[Path, list[str]] = {}
    window = timedelta(minutes=pair_window_minutes)
    for meeting_id, versions in summaries_by_id.items():
        timed_versions: list[tuple[int, SummaryExport]] = []
        for version in versions:
            try:
                timed_versions.append((version.path.stat().st_mtime_ns, version))
            except OSError as error:
                errors.append(f"Cannot inspect summary {version.path.name}: {error}")
        if not timed_versions:
            continue
        newest_time = max(timestamp for timestamp, _ in timed_versions)
        newest = [version for timestamp, version in timed_versions if timestamp == newest_time]
        if len(newest) > 1:
            try:
                contents = {v.path.read_bytes() for v in newest}
            except OSError as error:
                errors.append(f"Cannot compare latest summary versions for {meeting_id}: {error}")
                continue
            if len(contents) > 1:
                errors.append(f"Ambiguous latest summary versions for {meeting_id}")
                continue
        summary = sorted(newest, key=lambda version: str(version.path))[0]
        same_day = [(path, stamp) for path, stamp in transcripts if stamp.date() == summary.meeting_datetime.date()]
        near = [(abs(stamp - summary.meeting_datetime), path) for path, stamp in same_day if abs(stamp - summary.meeting_datetime) <= window]
        if not near:
            errors.append(f"Waiting for a transcript within {pair_window_minutes} minutes of {meeting_id}")
            continue
        near.sort(key=lambda item: (item[0], str(item[1])))
        if len(near) > 1 and near[0][0] == near[1][0]:
            errors.append(f"Ambiguous transcript match for {meeting_id}: {near[0][1].name} and {near[1][1].name}")
            continue
        transcript_path = near[0][1]
        candidate_pairs.append(ImportPair(summary, transcript_path))
        claims.setdefault(transcript_path, []).append(meeting_id)

    conflicted = {path for path, ids in claims.items() if len(ids) > 1}
    result: list[ImportPair] = []
    for pair in candidate_pairs:
        if pair.transcript_path in conflicted:
            errors.append(f"Ambiguous pairing: {pair.transcript_path.name} matches multiple summary dates")
        else:
            result.append(pair)
    return result, errors


def render_transcript(text: str) -> str:
    blocks = [line.strip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    blocks = [neutralize_logseq_syntax(line) for line in blocks if line.strip()]
    if not blocks:
        raise ValueError("transcript is empty")
    lines = ["- Transcript", "  collapsed:: true"]
    lines.extend("\t- " + block for block in blocks)
    return "\n".join(lines)


def render_meeting_entry(pair: ImportPair) -> str:
    transcript = pair.transcript_path.read_text(encoding="utf-8-sig")
    title = neutralize_logseq_syntax(pair.summary.title).strip() or "Meeting"
    time_label = pair.summary.meeting_datetime.strftime("%H:%M")
    lines = [f"\t- {title} ({time_label})"]
    lines.extend("\t\t" + line for line in pair.summary.summary_text.splitlines())
    lines.extend("\t\t" + line for line in render_transcript(transcript).splitlines())
    return "\n".join(lines)


def atomic_write_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".state-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_name, 0o600)
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"version": 1, "observed": {}, "meetings": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1 or not isinstance(data.get("meetings"), dict):
        raise ValueError(f"unsupported or invalid state file: {path}")
    data.setdefault("observed", {})
    return data


def atomic_write_text(path: Path, content: str) -> None:
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
    fd, temp_name = tempfile.mkstemp(prefix=".macwhisper-import-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_name, mode)
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def journal_relative_path(meeting_date: date) -> str:
    return f"journals/{meeting_date:%Y_%m_%d}.md"


def ensure_journal_entry(journal_path: Path, entry_text: str) -> None:
    journal_path.parent.mkdir(parents=True, exist_ok=True)
    existing = journal_path.read_text(encoding="utf-8") if journal_path.exists() else ""
    lines = existing.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in existing else "\n"

    def heading(line: str) -> tuple[int, str] | None:
        # Logseq OG journals may serialize headings as list blocks, e.g. `- ### Notes`.
        match = re.match(r"^\s*(?:[-+*]\s+)?(#{1,6})\s+(.+?)\s*#*\s*$", line.rstrip("\r\n"))
        if not match:
            return None
        return len(match.group(1)), match.group(2).strip().casefold()

    def section_bounds(current: list[str]) -> tuple[int, int, int] | None:
        start = None
        level = 0
        for index, line in enumerate(current):
            current_heading = heading(line)
            if current_heading and current_heading[1] == "meetings":
                start, level = index, current_heading[0]
                break
        if start is None:
            return None
        end = len(current)
        for index in range(start + 1, len(current)):
            current_heading = heading(current[index])
            if current_heading and current_heading[0] <= level:
                end = index
                break
        return start, end, level

    bounds = section_bounds(lines)
    entry_normalized = entry_text.replace("\r\n", "\n").replace("\r", "\n")
    if bounds:
        start, end, _ = bounds
        section_text = "".join(lines[start + 1:end]).replace("\r\n", "\n").replace("\r", "\n")
        if entry_normalized in section_text:
            return

    entry_lines = [line + newline for line in entry_text.splitlines()]
    if bounds is None:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += newline
        if lines and lines[-1].strip():
            lines.append(newline)
        lines.append("### Meetings" + newline)
        lines.extend(entry_lines)
    else:
        _, end, _ = bounds
        if end > 0 and not lines[end - 1].endswith(("\n", "\r")):
            lines[end - 1] += newline
        lines[end:end] = entry_lines

    updated = "".join(lines)
    if updated != existing:
        atomic_write_text(journal_path, updated)


def is_within(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def commit_pair(
    pair: ImportPair,
    state: dict,
    state_path: Path,
    graph_dir: Path,
    dry_run: bool,
    reimport_completed: bool = False,
) -> bool:
    meeting_id = pair.summary.meeting_id
    meetings = state.setdefault("meetings", {})
    record = meetings.get(meeting_id)
    if record and record.get("status") == "complete":
        if not reimport_completed:
            LOG.info("Already imported meeting %s; skipping re-export", meeting_id)
            return False
        entry_text = render_meeting_entry(pair)
        meeting_journal = journal_relative_path(pair.summary.meeting_datetime.date())
        journal_path = graph_dir / meeting_journal
        if not is_within(journal_path, graph_dir / "journals"):
            raise ImportErrorForMeeting("planned journal path escapes the graph's journals folder")
        if dry_run:
            LOG.info("Would reimport completed meeting %s into %s", meeting_id, journal_path.name)
            return True
        ensure_journal_entry(journal_path, entry_text)
        record["journal_file"] = meeting_journal
        atomic_write_state(state_path, state)
        LOG.info("Reimported completed meeting %s into %s", meeting_id, journal_path.name)
        return True

    if not record:
        entry_text = render_meeting_entry(pair)
        journal_file = journal_relative_path(pair.summary.meeting_datetime.date())
        record = {
            "status": "planned",
            "title": pair.summary.title,
            "journal_file": journal_file,
            "journal_entry": entry_text,
        }
        meetings[meeting_id] = record
        if dry_run:
            LOG.info("Would add meeting %s to %s", meeting_id, record["journal_file"])
            del meetings[meeting_id]
            return True
        atomic_write_state(state_path, state)
    elif dry_run:
        LOG.info("Would resume incomplete import %s", meeting_id)
        return True

    meeting_journal = journal_relative_path(pair.summary.meeting_datetime.date())
    journal_path = graph_dir / meeting_journal
    if not is_within(journal_path, graph_dir / "journals"):
        raise ImportErrorForMeeting("planned journal path escapes the graph's journals folder")
    if "journal_entry" not in record:
        # Resume state created by an earlier page-based build without deleting pages.
        record["journal_entry"] = render_meeting_entry(pair)
    ensure_journal_entry(journal_path, record["journal_entry"])
    record["journal_file"] = meeting_journal
    record["status"] = "complete"
    record.pop("journal_entry", None)
    atomic_write_state(state_path, state)
    LOG.info("Imported meeting %s into %s", meeting_id, journal_path.name)
    return True


def scan_once(
    export_dir: Path,
    graph_dir: Path,
    state_dir: Path,
    dry_run: bool = False,
    pair_window_minutes: int = DEFAULT_PAIR_WINDOW_MINUTES,
    reimport_completed: bool = False,
) -> int:
    if not export_dir.is_dir():
        raise FileNotFoundError(f"export folder does not exist: {export_dir}")
    if not (graph_dir / "pages").is_dir() or not (graph_dir / "journals").is_dir():
        raise FileNotFoundError(f"graph folder must contain pages/ and journals/: {graph_dir}")
    if is_within(state_dir, graph_dir):
        raise ValueError("state directory must be outside the Logseq graph")
    state_path = state_dir / "state.json"
    state = load_state(state_path)
    files = collect_files(export_dir)
    LOG.info("Found %d .md/.txt export files", len(files))
    stable = None if dry_run else update_observations(files, state)
    if not dry_run:
        atomic_write_state(state_path, state)
    pairs, errors = find_pairs(files, stable, pair_window_minutes)
    for message in errors:
        LOG.warning("%s", message)
    imported = 0
    for pair in pairs:
        try:
            if commit_pair(pair, state, state_path, graph_dir, dry_run, reimport_completed):
                imported += 1
        except (OSError, UnicodeError, ValueError, ImportErrorForMeeting) as error:
            LOG.exception("Failed meeting %s from %s: %s", pair.summary.meeting_id, pair.summary.path.name, error)
    if not dry_run:
        pending = sum(1 for path in files if str(path.resolve()) not in stable)
        if pending:
            LOG.info("Waiting for %d files to be unchanged across %d scans", pending, STABLE_SCANS_REQUIRED)
    return imported


def run_with_lock(args: argparse.Namespace) -> int:
    if args.dry_run:
        scan_once(
            args.export_dir, args.graph_dir, args.state_dir, True,
            args.pair_window_minutes, args.reimport_completed,
        )
        return 0
    args.state_dir.mkdir(parents=True, exist_ok=True)
    lock_path = args.state_dir / "importer.lock"
    with lock_path.open("a+", encoding="utf-8") as lock_handle:
        try:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            LOG.info("Another importer run is already active")
            return 0
        scan_once(
            args.export_dir, args.graph_dir, args.state_dir, False,
            args.pair_window_minutes, args.reimport_completed,
        )
    return 0


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export-dir", type=Path, default=DEFAULT_EXPORT_DIR)
    parser.add_argument("--graph-dir", type=Path, default=DEFAULT_GRAPH_DIR)
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    parser.add_argument("--pair-window-minutes", type=int, default=DEFAULT_PAIR_WINDOW_MINUTES)
    parser.add_argument("--dry-run", action="store_true", help="show planned imports without writing state or graph files")
    parser.add_argument(
        "--reimport-completed", action="store_true",
        help="re-add completed meetings when the graph was reset for testing",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = make_parser().parse_args(argv)
    if args.pair_window_minutes < 0:
        LOG.error("--pair-window-minutes must be zero or greater")
        return 2
    try:
        return run_with_lock(args)
    except Exception:
        LOG.exception("Importer run failed")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
