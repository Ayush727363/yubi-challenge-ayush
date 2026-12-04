"""Tolerant loaders: JSONL and plain-text transcripts; bad input becomes a RejectRecord.

Every non-blank JSONL line, and every plain-text file, yields exactly one record: a ``CallRecord``
or a ``RejectRecord``. Nothing is dropped silently and malformed content never raises. Only a file
that cannot be opened raises ``OSError``.
"""

import hashlib
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import orjson
from pydantic import ValidationError

from callguard.schema import SPEAKER_ALIASES, CallRecord, RejectRecord

Record = CallRecord | RejectRecord

_BOM = b"\xef\xbb\xbf"
_SPEAKER_LINE = re.compile(
    rf"\s*(?:\[[\d:.\s]+\]\s*)?(?P<speaker>{'|'.join(SPEAKER_ALIASES)})\s*:\s*(?P<text>.*)",
    re.IGNORECASE,
)


def load(path: Path) -> Iterator[Record]:
    """Yield one record per call in a file, choosing the format by extension, then by content."""
    if path.suffix.lower() == ".jsonl" or (
        path.suffix.lower() != ".txt" and _looks_like_json(path)
    ):
        yield from load_jsonl(path)
    else:
        yield parse_transcript(path.read_bytes())


def load_jsonl(path: Path) -> Iterator[Record]:
    """Stream a JSONL file. A repeated ``call_id`` is rejected; the first occurrence is kept."""
    seen: set[str] = set()
    with path.open("rb") as file:
        for line_no, line in enumerate(file, start=1):
            content = line.removeprefix(_BOM) if line_no == 1 else line
            if not content.strip():
                continue
            record = parse_json_line(content, line_no)
            if isinstance(record, CallRecord):
                if record.call_id in seen:
                    record = RejectRecord(
                        line_no=line_no,
                        call_id=record.call_id,
                        errors=("call_id: duplicate_call_id",),
                    )
                else:
                    seen.add(record.call_id)
            yield record


def parse_json_line(line: bytes, line_no: int) -> Record:
    """Parse one JSON object into a call, or explain why it was rejected."""
    try:
        data: Any = orjson.loads(line)
    except orjson.JSONDecodeError as error:
        # The message quotes no content, but a position is enough and cannot start to.
        return RejectRecord(line_no=line_no, errors=(f"line: invalid_json at char {error.pos}",))
    if not isinstance(data, dict):
        return RejectRecord(line_no=line_no, errors=("line: not_an_object",))
    try:
        return CallRecord.model_validate(data)
    except ValidationError as error:
        call_id = data.get("call_id")
        return RejectRecord(
            line_no=line_no,
            call_id=call_id if isinstance(call_id, str) and call_id else None,
            errors=describe_errors(error),
        )


def describe_errors(error: ValidationError) -> tuple[str, ...]:
    """Summarise a validation error as ``location: type``, without any input value."""
    details = error.errors(include_url=False, include_context=False, include_input=False)
    return tuple(f"{_location(detail['loc'])}: {detail['type']}" for detail in details)


def _location(loc: tuple[int | str, ...]) -> str:
    """Format an error location as ``turns[3].speaker``.

    Keys under ``customer.verification`` are chosen by the input, so they are not repeated.
    """
    parts = list(loc)
    if parts[:2] == ["customer", "verification"]:
        parts = parts[:2]
    path = "".join(f"[{part}]" if isinstance(part, int) else f".{part}" for part in parts)
    return path.removeprefix(".") or "line"


def parse_transcript(content: bytes) -> Record:
    """Parse one plain-text call with ``AGENT:`` / ``CUSTOMER:`` (or ``BOT:`` / ``USER:``) lines.

    A line without a speaker continues the turn above it. Text before the first speaker, such as a
    title, is skipped with a warning. The ``call_id`` is derived from the content.
    """
    try:
        text = content.removeprefix(_BOM).decode("utf-8")
    except UnicodeDecodeError as error:
        return RejectRecord(line_no=1, errors=(f"file: invalid_utf8 at byte {error.start}",))
    turns: list[dict[str, Any]] = []
    warnings: list[str] = []
    for line in text.splitlines():
        if match := _SPEAKER_LINE.fullmatch(line):
            turns.append(
                {"idx": len(turns), "speaker": match["speaker"], "text": match["text"].strip()}
            )
        elif line.strip() and turns:
            turns[-1]["text"] = f"{turns[-1]['text']} {line.strip()}".strip()
        elif line.strip() and not warnings:
            warnings.append("text_before_first_speaker_skipped")
    if not turns:
        return RejectRecord(line_no=1, errors=("file: no_speaker_lines",))
    call_id = f"TXT-{hashlib.sha256(content).hexdigest()[:12]}"
    return CallRecord.model_validate({"call_id": call_id, "turns": turns, "warnings": warnings})


def _looks_like_json(path: Path) -> bool:
    """Return whether the first non-blank content of a file starts a JSON object."""
    with path.open("rb") as file:
        for line in file:
            stripped = line.removeprefix(_BOM).strip()
            if stripped:
                return stripped.startswith(b"{")
    return False
