"""Printer diagnostic tool — connection check, paper status, and recent print history.

Designed to be called from the bot (/diag) or run standalone:
  python agents/printer_diag.py
  python agents/printer_diag.py test   # also prints a test slip
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).parent.parent))


@dataclass
class DiagResult:
    mode: str               # 'usb' | 'network'
    target: str             # 'USB 0x0fe6/0x811e' or '192.168.x.x:9100'
    reachable: bool
    connect_error: Optional[str]
    paper_status: Optional[str]      # 'ok' | 'near_end' | 'out' | None
    test_printed: Optional[bool]     # True/False if test was requested, else None
    test_error: Optional[str]        # error string if test slip failed
    recent_prints: list = field(default_factory=list)


def run_diag(conn=None, limit: int = 5, print_test: bool = False) -> DiagResult:
    """Run all diagnostic checks.

    Opens the printer connection once — probe and optional test slip share it,
    avoiding the USB double-open failure that occurs when closing and reopening
    in quick succession.
    """
    from config.settings import (
        PRINTER_CONNECTION, PRINTER_IP, PRINTER_PORT,
        USB_PROD_ID, USB_VENDOR_ID,
    )

    if PRINTER_CONNECTION == 'usb':
        mode = 'usb'
        target = f'USB {hex(USB_VENDOR_ID)}/{hex(USB_PROD_ID)}'
    else:
        mode = 'network'
        target = f'{PRINTER_IP}:{PRINTER_PORT}' if PRINTER_IP else '(no IP configured)'

    p, connect_error = _open_printer(mode)
    reachable = p is not None

    paper_status: Optional[str] = None
    test_printed: Optional[bool] = None
    test_error: Optional[str] = None

    if reachable:
        # Skip paper status on USB — the RP820 does not support the real-time
        # status command over USB, and calling it corrupts the connection state.
        if mode == "network":
            paper_status = _query_paper(p)
        if print_test:
            test_printed, test_error = _do_test_print(p)
        _close(p)
    elif print_test:
        test_printed = False
        test_error = connect_error

    recent = _recent_prints(conn, limit)

    return DiagResult(
        mode=mode,
        target=target,
        reachable=reachable,
        connect_error=connect_error,
        paper_status=paper_status,
        test_printed=test_printed,
        test_error=test_error,
        recent_prints=recent,
    )


def _open_printer(mode: str):
    """Open a printer connection. Returns (printer, None) or (None, error_str)."""
    from config.settings import PRINTER_IP, PRINTER_PORT, USB_PROD_ID, USB_VENDOR_ID
    try:
        if mode == 'usb':
            from escpos.printer import Usb
            return Usb(USB_VENDOR_ID, USB_PROD_ID), None
        from escpos.printer import Network
        return Network(PRINTER_IP, PRINTER_PORT), None
    except Exception as exc:
        return None, _shorten(str(exc))


def _query_paper(p) -> Optional[str]:
    """Query paper status. Returns 'ok', 'near_end', 'out', or None if unsupported."""
    try:
        code = p.paper_status()
        if code == 0:
            return 'out'
        if code == 1:
            return 'near_end'
        return 'ok'
    except Exception:
        return None


def _do_test_print(p) -> tuple:
    """Print a minimal test slip on an already-open connection. Returns (ok, error_or_None)."""
    from datetime import date
    from config.settings import SLIP_WIDTH
    today = date.today().strftime('%Y-%m-%d')
    dashes = SLIP_WIDTH - len('-- TEST ') - len(f' {today}')
    header = f'-- TEST {"-" * max(0, dashes)} {today}'
    text = header + '\nPrinter diagnostic test\nOK'
    try:
        p.text(text + '\n')
        p.cut()
        return True, None
    except Exception as exc:
        return False, _shorten(str(exc))


def _close(p) -> None:
    try:
        if hasattr(p, 'close'):
            p.close()
    except Exception:
        pass


def _shorten(msg: str, limit: int = 100) -> str:
    return msg if len(msg) <= limit else msg[:limit - 1] + '…'


def _recent_prints(conn, limit: int) -> list:
    own = conn is None
    if own:
        from config.settings import DB_PATH
        from db.init import get_connection
        conn = get_connection(DB_PATH)
    try:
        rows = conn.execute(
            "SELECT printed_at, print_type, outcome FROM print_log"
            " ORDER BY printed_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            {
                'printed_at': row['printed_at'],
                'print_type': row['print_type'],
                'outcome': row['outcome'],
            }
            for row in rows
        ]
    except Exception:
        return []
    finally:
        if own:
            conn.close()


def format_report(result: DiagResult) -> str:
    """Format a DiagResult as a Telegram Markdown string."""
    lines = ['*Printer diagnostics*', '']

    lines.append(f'*Mode*: {result.target}')
    if result.reachable:
        lines.append('*Status*: ✓ connected')
        if result.paper_status == 'ok':
            lines.append('*Paper*: ✓ ok')
        elif result.paper_status == 'near_end':
            lines.append('*Paper*: ⚠ near end — reload soon')
        elif result.paper_status == 'out':
            lines.append('*Paper*: ✗ out of paper')
        else:
            lines.append('*Paper*: (status unavailable)')
    else:
        lines.append('*Status*: ✗ not connected')
        if result.connect_error:
            lines.append(f'`{result.connect_error}`')

    lines.append('')
    if result.recent_prints:
        lines.append(f'*Last {len(result.recent_prints)} print jobs*')
        for entry in result.recent_prints:
            ts = entry['printed_at']
            if isinstance(ts, str):
                try:
                    ts = datetime.fromisoformat(ts).strftime('%m-%d %H:%M')
                except ValueError:
                    ts = ts[:16]
            pt = entry['print_type']
            outcome = entry['outcome']
            icon = '✓' if outcome not in ('error', 'dropped') else '✗'
            lines.append(f'  {icon} {ts} — {pt} — {outcome}')
    else:
        lines.append('*Last print jobs*: none on record')

    if result.test_printed is True:
        lines += ['', '*Test slip*: ✓ printed']
    elif result.test_printed is False:
        lines += ['', '*Test slip*: ✗ failed']
        if result.test_error:
            lines.append(f'`{result.test_error}`')

    return '\n'.join(lines)


if __name__ == '__main__':
    from dotenv import load_dotenv
    load_dotenv()
    from config.log_setup import setup
    setup('printer_diag')

    do_test = 'test' in sys.argv[1:]
    result = run_diag(print_test=do_test)
    print(format_report(result))
