"""Keep the exact input for each account, separate from derived login results."""
from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from itertools import groupby
from pathlib import Path
from time import time_ns

from cryptography.fernet import Fernet, InvalidToken


@dataclass(frozen=True)
class Original:
    text: str
    batch: int
    index: int = 0
    size: int = 1
    before: str = ""
    after: str = ""
    array: bool = False


def _line_email(line: str) -> str:
    # Use the same delimiter precedence as BatchLogin.parseLine. Other fields
    # may themselves contain addresses, delimiters, or URLs.
    line = line.strip().lstrip("\ufeff")
    separators = ["----", "|", "\t", ":" if "://" not in line else "", ","]
    separator = next((s for s in separators if s and s in line), None)
    return next((s.strip() for s in line.split(separator) if "@" in s and "://" not in s), "")


def _array_spans(source: str):
    decoder = json.JSONDecoder()
    spaces = re.compile(r"\s*")
    cursor = source.index("[") + 1
    while True:
        start = spaces.match(source, cursor).end()
        item, end = decoder.raw_decode(source, start)
        if not isinstance(item, dict):
            raise ValueError
        yield str(item.get("email") or "").strip(), start, end
        cursor = spaces.match(source, end).end()
        if source[cursor:cursor + 1] == "]" and not source[cursor + 1:].strip():
            return
        if source[cursor:cursor + 1] != ",":
            raise ValueError
        cursor += 1


def parse_originals(source: str) -> list[tuple[str, Original]]:
    """Only keep whitespace and punctuation between rows, never another account."""
    array = source.lstrip().lstrip("\ufeff").lstrip().startswith("[")
    try:
        spans = list(_array_spans(source)) if array else [
            (_line_email(m[0]), m.start(), m.end())
            for m in re.finditer(r"[^\r\n]+", source) if m[0].strip().strip("\ufeff").strip()
        ]
    except (ValueError, RecursionError) as exc:
        raise ValueError("请检查原始 JSON 数组格式") from exc
    if not spans or any(not email for email, _, _ in spans):
        raise ValueError("原始资料中有未识别的邮箱，请检查输入格式")
    batch = time_ns()
    rows = []
    previous = 0
    for index, (email, start, end) in enumerate(spans):
        row = Original(source[start:end], batch, index, len(spans), source[previous:start],
                       source[end:] if index == len(spans) - 1 else "", array)
        rows.append((email.casefold(), row))
        previous = end
    return rows


def render_originals(records: list[Original]) -> str:
    records.sort(key=lambda r: (r.batch, r.index))
    parts = []
    for _, group in groupby(records, key=lambda r: r.batch):
        rows = list(group)
        first = rows[0]
        if len(rows) == first.size:
            # A complete batch round-trips including blank lines, JSON layout and final newline.
            block = "".join(r.before + r.text + r.after for r in rows)
        elif first.array:
            block = "[" + ",".join(r.text for r in rows) + "]"
        else:
            block = "\n".join(r.text for r in rows)
        if parts and not parts[-1].endswith(("\n", "\r")):
            parts.append("\n")
        parts.append(block)
    if len(parts) > 1 and all(r.array for r in records):
        return "[" + ",".join(r.text for r in records) + "]"
    return "".join(parts)


class OriginalStore:
    """Ciphertext travels with the live account. The key stays outside account snapshots."""

    def __init__(self, key_path: Path):
        self.key_path = key_path

    def _cipher(self, *, create: bool = False) -> Fernet:
        if create and not self.key_path.exists():
            try:
                fd = os.open(self.key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(Fernet.generate_key())
        return Fernet(self.key_path.read_bytes())

    def seal(self, row: Original, *, create: bool) -> str:
        data = json.dumps(asdict(row), ensure_ascii=False).encode("utf-8")
        return self._cipher(create=create).encrypt(data).decode("ascii")

    def export(self, rows: list[dict]) -> str:
        try:
            cipher = self._cipher()
            originals = [Original(**json.loads(cipher.decrypt(r["import_original"]))) for r in rows]
        except (InvalidToken, OSError, ValueError, TypeError) as exc:
            raise ValueError("无法读取完整原文，请检查原文密钥和账号备份") from exc
        return render_originals(originals)
