from __future__ import annotations

import asyncio
import datetime as dt
import os
import re
import subprocess
from pathlib import Path
from typing import AsyncIterator, List, Literal, Optional, Tuple

from .models import LogEntry

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

ISO_TS_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)\s*[-|:\]]?\s*(.*)$"
)
BRACKET_LEVEL_RE = re.compile(r"\b(CRITICAL|FATAL|ERROR|ERR|WARNING|WARN|INFO|DEBUG)\b", re.IGNORECASE)


def get_default_log_dir() -> Path:
    xdg_state = os.environ.get("XDG_STATE_HOME")
    base = Path(xdg_state) if xdg_state else Path.home() / ".local" / "state"
    return base / "eva-logs"


def detect_systemd_log_directive() -> Literal["append", "file"]:
    """Use 'append' on systemd >= 240, falling back to 'file' on systemd 236-239 (e.g. RHEL 8)."""
    try:
        out = subprocess.check_output(["systemctl", "--version"], stderr=subprocess.DEVNULL, text=True, timeout=3)
        m = re.search(r"systemd\s+(\d+)", out)
        if m and int(m.group(1)) < 240:
            return "file"
    except Exception:
        pass
    return "append"


def infer_log_level(message: str) -> LogLevel:
    m = BRACKET_LEVEL_RE.search(message)
    if m:
        tok = m.group(1).upper()
        if tok in ("CRITICAL", "FATAL"):
            return "CRITICAL"
        if tok in ("ERROR", "ERR"):
            return "ERROR"
        if tok in ("WARNING", "WARN"):
            return "WARNING"
        if tok == "DEBUG":
            return "DEBUG"
        return "INFO"
    lower = message.lower()
    if "traceback (most recent call last)" in lower or "exception:" in lower:
        return "ERROR"
    return "INFO"


def parse_log_line(raw: str, unit: str, fallback_ts: Optional[str] = None) -> Optional[LogEntry]:
    line = raw.rstrip("\r\n")
    if not line:
        return None
    ts = fallback_ts or dt.datetime.now(dt.timezone.utc).isoformat()
    msg = line
    m = ISO_TS_RE.match(line)
    if m:
        raw_ts = m.group(1).replace(" ", "T").replace(",", ".")
        ts = raw_ts
        msg = m.group(2).strip() or line
    level = infer_log_level(msg)
    return LogEntry(timestamp=ts, level=level, unit=unit, message=msg)


def _filter_entry(entry: LogEntry, level: Optional[str], search: Optional[str]) -> bool:
    if level and level.upper() != "ALL":
        lvl = level.upper()
        if lvl == "ERROR":
            if entry.level not in ("ERROR", "CRITICAL"):
                return False
        elif entry.level != lvl:
            return False
    if search:
        if search.lower().strip() not in entry.message.lower():
            return False
    return True


def read_log_file_tail(
    file_path: str,
    unit: str,
    lines: int = 150,
    level: Optional[str] = None,
    search: Optional[str] = None,
) -> List[LogEntry]:
    """Read last N lines from a log file efficiently."""
    p = Path(file_path)
    if not p.is_file():
        return []

    max_lines = max(1, min(lines, 5000))
    # Read bounded tail chunk from EOF (up to 2 MB) to avoid loading huge log files
    chunk_bytes = 2 * 1024 * 1024
    try:
        size = p.stat().st_size
        mtime_iso = dt.datetime.fromtimestamp(p.stat().st_mtime, tz=dt.timezone.utc).isoformat()
        with p.open("rb") as f:
            if size > chunk_bytes:
                f.seek(size - chunk_bytes)
                raw_data = f.read()
                # Drop partial first line after seek
                nl = raw_data.find(b"\n")
                if nl != -1:
                    raw_data = raw_data[nl + 1 :]
            else:
                raw_data = f.read()
    except OSError:
        return []

    text_lines = raw_data.decode("utf-8", errors="replace").splitlines()
    entries: List[LogEntry] = []
    for raw in text_lines:
        entry = parse_log_line(raw, unit, fallback_ts=mtime_iso)
        if entry and _filter_entry(entry, level, search):
            entries.append(entry)

    return entries[-max_lines:]


async def stream_log_file(file_path: str, unit: str, lines: int = 80) -> AsyncIterator[LogEntry]:
    """Emit initial tail lines and follow newly appended lines asynchronously."""
    p = Path(file_path)
    initial = read_log_file_tail(file_path, unit, lines=lines)
    for entry in initial:
        yield entry

    offset = p.stat().st_size if p.is_file() else 0
    last_inode = p.stat().st_ino if p.is_file() else None
    carry = ""

    while True:
        await asyncio.sleep(0.3)
        if not p.is_file():
            offset = 0
            last_inode = None
            carry = ""
            continue
        try:
            st = p.stat()
        except OSError:
            continue

        # Handle file rotation or truncation cleanly
        if last_inode is not None and (st.st_ino != last_inode or st.st_size < offset):
            offset = 0
            carry = ""
        last_inode = st.st_ino

        if st.st_size <= offset:
            continue

        try:
            with p.open("rb") as f:
                f.seek(offset)
                chunk = f.read()
                offset = f.tell()
        except OSError:
            continue

        text = carry + chunk.decode("utf-8", errors="replace")
        parts = text.splitlines(keepends=True)
        carry = ""
        now_iso = dt.datetime.now(dt.timezone.utc).isoformat()
        for part in parts:
            if not part.endswith("\n") and not part.endswith("\r"):
                carry = part
                break
            entry = parse_log_line(part, unit, fallback_ts=now_iso)
            if entry:
                yield entry


def patch_unit_for_file_logging(
    unit_content: str,
    log_path: str,
    directive: Literal["append", "file"] = "append",
) -> Tuple[str, bool]:
    """Insert or update StandardOutput=/StandardError= inside [Service]. Returns (new_content, changed)."""
    target_val = f"{directive}:{log_path}"
    out_line = f"StandardOutput={target_val}"
    err_line = f"StandardError={target_val}"

    lines = unit_content.splitlines()
    new_lines: List[str] = []
    in_service = False
    found_service = False
    has_out = False
    has_err = False

    def flush_missing() -> None:
        nonlocal has_out, has_err
        if not has_out:
            new_lines.append(out_line)
            has_out = True
        if not has_err:
            new_lines.append(err_line)
            has_err = True

    for raw in lines:
        stripped = raw.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_service:
                flush_missing()
            in_service = stripped == "[Service]"
            if in_service:
                found_service = True
            new_lines.append(raw)
            continue

        if in_service and stripped.startswith("StandardOutput="):
            new_lines.append(out_line)
            has_out = True
            continue
        if in_service and stripped.startswith("StandardError="):
            new_lines.append(err_line)
            has_err = True
            continue

        new_lines.append(raw)

    if in_service:
        flush_missing()

    if not found_service:
        if new_lines and new_lines[-1].strip():
            new_lines.append("")
        new_lines.extend(["[Service]", out_line, err_line])

    updated = "\n".join(new_lines) + "\n"
    return updated, updated != unit_content
