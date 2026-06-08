from __future__ import annotations

import io
from pathlib import Path


class _NoClose:
    """Wraps a DB connection to make close() a no-op.

    Use this when patching get_connection() in handler tests — handlers close
    the connection they receive, which would make the fixture unusable for
    post-call assertions. Wrapping prevents that.
    """
    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        pass

    def __enter__(self):
        return self._conn.__enter__()

    def __exit__(self, *args):
        return self._conn.__exit__(*args)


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
