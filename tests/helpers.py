from __future__ import annotations

import io
from pathlib import Path


class DummyPrinter:
    """Captures text(), cut(), qr() calls — drop-in mock for escpos printers."""

    def __init__(self) -> None:
        self._buf = io.StringIO()

    def text(self, s: str) -> None:
        self._buf.write(s)

    def cut(self) -> None:
        self._buf.write('\n' + '-' * 42 + '\n')

    def qr(self, content: str, **kwargs) -> None:
        self._buf.write(f'[QR:{content}]\n')

    def set(self, **kwargs) -> None:
        pass

    def getvalue(self) -> str:
        return self._buf.getvalue()

    def save(self, path: str | Path) -> None:
        Path(path).write_text(self._buf.getvalue(), encoding='utf-8')


def print_slips_to_file(slips: list[str], path: str | Path) -> None:
    """Write a formatted slip batch to a file for visual inspection."""
    p = DummyPrinter()
    for slip in slips:
        p.text(slip + '\n')
        p.cut()
    p.save(path)
