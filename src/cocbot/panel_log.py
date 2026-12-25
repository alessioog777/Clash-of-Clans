"""The bot's log file as the panel reads it: only what is new, and never held open.

The bot rotates its log by renaming it, which Windows refuses while another process has
the file open: every look opens, reads and closes it. A renamed file is recognised by its
file id, so the last lines before a rotation are read from the backup.
"""

import codecs
import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

_LINE_RE = re.compile(
    r"\s*(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:,\d+)? ([A-Z]+) (cocbot[\w.]*): event=(\w+)(.*)"
)
_FIELD_RE = re.compile(r'(\w+)=("(?:[^"\\]|\\.)*"|\S+)')
_BOMS = (
    (codecs.BOM_UTF8, "utf-8"),
    (codecs.BOM_UTF16_LE, "utf-16-le"),
    (codecs.BOM_UTF16_BE, "utf-16-be"),
)
MAX_BACKUPS = 20


@dataclass(frozen=True)
class LogEvent:
    """One structured log line; ``text`` is what follows the fields after `` - ``."""

    at: datetime
    level: str
    name: str
    fields: dict[str, str] = field(default_factory=dict)
    text: str = ""

    def number(self, key: str) -> int | None:
        """The whole number in field ``key``; None when it is missing or not one."""
        value = self.fields.get(key, "")
        return int(value) if value.isascii() and value.isdigit() and len(value) < 16 else None


def parse_line(line: str) -> LogEvent | None:
    """The event in one log line; None for tracebacks, other lines and broken ones."""
    match = _LINE_RE.match(line)
    if match is None:
        return None
    stamp, level, _logger, name, rest = match.groups()
    try:
        at = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    if not 2000 <= at.year < 2100:  # Windows cannot count with it
        return None
    fields = {}
    for key, raw in _FIELD_RE.findall(rest):
        value = raw
        if raw.startswith('"'):
            try:
                value = str(json.loads(raw))
            except ValueError:
                value = raw.strip('"')
        fields[key] = value
    _, dash, text = rest.partition(" - ")
    return LogEvent(at, level, name, fields, text.strip() if dash else "")


class _Lines:
    """Turns the bytes of one file, given in pieces, into whole lines."""

    def __init__(self) -> None:
        self._wide: codecs.IncrementalDecoder | None = None
        self._started = False
        self._rest = b""
        self._wide_rest = ""

    def feed(self, data: bytes) -> list[str]:
        if not self._started and data:
            self._started = True
            for bom, encoding in _BOMS:
                if data.startswith(bom):
                    data = data[len(bom) :]
                    if encoding != "utf-8":
                        self._wide = codecs.getincrementaldecoder(encoding)("replace")
                    break
        if self._wide is not None:
            *lines, self._wide_rest = (self._wide_rest + self._wide.decode(data)).split("\n")
            return [line.rstrip("\r") for line in lines]
        *raw, self._rest = (self._rest + data).split(b"\n")
        return [_decode(line) for line in raw]

    def finish(self) -> list[str]:
        """The last line of a file that gets no more, when it lacks its line end."""
        rest = self._wide_rest or _decode(self._rest)
        self._rest, self._wide_rest = b"", ""
        return [rest] if rest else []


def _decode(line: bytes) -> str:
    line = line.rstrip(b"\r")
    try:
        return line.decode("utf-8")
    except UnicodeDecodeError:
        return line.decode("cp1252", "replace")


class LogTail:
    """Reads what was added to ``path`` since the last look.

    The first look also reads the rotated files last written after ``newer_than`` (seconds
    since the epoch).
    """

    def __init__(self, path: Path, newer_than: float = 0.0) -> None:
        self._path = path
        self._newer_than = newer_than
        self._file_id: tuple[int, int] | None = None
        self._offset = 0
        self._lines = _Lines()

    def read(self) -> list[str]:
        """The new whole lines, oldest first; none when nothing can be read now."""
        try:
            return list(self._read())
        except OSError:
            return []  # between two steps of a rotation, or not there yet

    def _read(self) -> Iterator[str]:
        with self._path.open("rb") as handle:
            stat = os.fstat(handle.fileno())
            file_id = (stat.st_dev, stat.st_ino)
            new_file = file_id != self._file_id or stat.st_size < self._offset
            handle.seek(0 if new_file else self._offset)
            data = handle.read()
        if new_file:
            yield from self._finish_rotated()
            self._file_id, self._offset, self._lines = file_id, 0, _Lines()
        self._offset += len(data)
        yield from self._lines.feed(data)

    def _finish_rotated(self) -> Iterator[str]:
        """The backups not read yet, oldest first, starting with the rest of the last file."""
        wanted: list[tuple[Path, int, _Lines]] = []
        for number in range(1, MAX_BACKUPS + 1):
            path = self._path.with_name(f"{self._path.name}.{number}")
            try:
                stat = path.stat()
            except OSError:
                break
            if self._file_id is None:
                if stat.st_mtime < self._newer_than:
                    break
            elif (stat.st_dev, stat.st_ino) == self._file_id:
                wanted.append((path, self._offset, self._lines))
                break
            wanted.append((path, 0, _Lines()))
        if self._file_id is not None and not any(lines is self._lines for _, _, lines in wanted):
            return  # truncated or replaced, not rotated: the backups are old news
        for path, offset, lines in reversed(wanted):
            try:
                with path.open("rb") as handle:
                    handle.seek(offset)
                    data = handle.read()
            except OSError:
                continue
            yield from lines.feed(data)
            yield from lines.finish()
