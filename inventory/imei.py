"""
IMEI parsing and validation for phone stock-in and selling.

One physical phone = one stock unit, even when it has two IMEIs (dual SIM).
A scanned box label often carries both numbers (sometimes run together as
30 digits); `parse_device_line` splits them into IMEI 1 and IMEI 2 so the
second SIM slot is never registered as a second phone.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional

_DIGITS = re.compile(r"\d+")


def luhn_ok(imei: str) -> bool:
    """True when a 15-digit IMEI passes its check digit (Luhn)."""
    if not imei or len(imei) != 15 or not imei.isdigit():
        return False
    total = 0
    for i, ch in enumerate(imei):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def candidates(text: str) -> List[str]:
    """15-digit IMEI candidates in scanned or typed text, in order, de-duplicated.

    Runs of exactly 30 digits are two IMEIs back to back. Longer runs are
    split into 15-digit chunks only when every chunk passes the check digit;
    otherwise they are ignored (they are serials or other numbers, not IMEIs).
    """
    out: List[str] = []
    for run in _DIGITS.findall(text or ""):
        parts: List[str] = []
        if len(run) == 15:
            parts = [run]
        elif len(run) == 14:
            continue  # missing check digit: never guess
        elif len(run) > 15 and len(run) % 15 == 0:
            chunks = [run[i:i + 15] for i in range(0, len(run), 15)]
            if all(luhn_ok(c) for c in chunks):
                parts = chunks
        for p in parts:
            if p not in out:
                out.append(p)
    return out


@dataclass
class DeviceLine:
    raw: str
    imei1: str = ""
    imei2: str = ""
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.imei1) and not self.errors


def parse_device_line(raw: str, *, allow_bad_checksum: bool = False) -> DeviceLine:
    """One line = one phone: "IMEI1" or "IMEI1 IMEI2" (any separator)."""
    line = DeviceLine(raw=(raw or "").strip())
    found = candidates(line.raw)
    if not found:
        digits = "".join(_DIGITS.findall(line.raw))
        if digits:
            line.errors.append(f"{digits} is {len(digits)} digits. An IMEI has 15.")
        else:
            line.errors.append("No IMEI found.")
        return line
    if len(found) > 2:
        line.errors.append("More than two IMEIs on one line. Put each phone on its own line.")
        return line
    line.imei1 = found[0]
    line.imei2 = found[1] if len(found) == 2 else ""
    for n in (line.imei1, line.imei2):
        if n and not luhn_ok(n):
            msg = f"{n} fails the IMEI check digit. Re-scan or check the typing."
            (line.warnings if allow_bad_checksum else line.errors).append(msg)
    return line


def parse_batch(text: str, *, allow_bad_checksum: bool = False) -> List[DeviceLine]:
    """Parse a stock-in batch (one phone per line) and flag repeats inside the batch."""
    lines = [parse_device_line(r, allow_bad_checksum=allow_bad_checksum)
             for r in (text or "").replace("\r", "").split("\n") if r.strip()]
    seen: dict = {}
    for idx, ln in enumerate(lines, start=1):
        for n in (ln.imei1, ln.imei2):
            if not n:
                continue
            if n in seen:
                ln.errors.append(f"{n} is already on line {seen[n]} of this batch.")
            else:
                seen[n] = idx
    return lines


def all_numbers(lines: List[DeviceLine]) -> List[str]:
    return [n for ln in lines for n in (ln.imei1, ln.imei2) if n]


def first_imei(text: str) -> Optional[str]:
    c = candidates(text)
    return c[0] if c else None
