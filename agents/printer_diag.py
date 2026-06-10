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
    paper_status: Optional[str]  # 'ok' | 'near_end' | 'out' | None
    recent_prints: list = field(default_factory=list)


def run_diag(conn=None, limit: int = 5) -> DiagResult:
    """Run all diagnostic checks. conn is an optional open DB connection."""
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

    reachable, connect_error, paper_status = _probe_printer(mode)
    recent = _recent_prints(conn, limit)

    return DiagResult(
        mode=mode,
        target=target,
        reachable=reachable,
        connect_error=connect_error,
        paper_status=paper_status,
        recent_prints=recent,
    )


def _probe_printer(mode: str):
    """Open a connection, query paper status, close. Returns (reachable, error, paper_status)."""
    from config.settings import PRINTER_IP, PRINTER_PORT, USB_PROD_ID, USB_VENDOR_ID
    try:
        if mode == 'usb':
            from escpos.printer import Usb
            p = Usb(USB_VENDOR_ID, USB_PROD_ID)
        else:
            from escpos.printer import Network
            p = Network(PRINTER_IP, PRINTER_PORT)
    except Exception as exc:
        return False, _shorten(str(exc)), None

    paper_status = _query_paper(p)
    _close(p)
    return True, None, paper_status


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


def print_test_slip() -> bool:
    """Print a minimal test slip. Returns True on success."""
    from datetime import date
    from config.settings import SLIP_WIDTH
    from agents.printer import _connect
    today = date.today().strftime('%Y-%m-%d')
    dashes = SLIP_WIDTH - len('-- TEST ') - len(f' {today}')
    header = f'-- TEST {"-" * max(0, dashes)} {today}'
    text = header + '\nPrinter diagnostic test\nOK'
    try:
        p = _connect()
    except Exception:
        return False
    try:
        p.text(text + '\n')
        p.cut()
        return True
    except Exception:
        return False
    finally:
        _close(p)


def format_report(result: DiagResult, test_printed: Optional[bool] = None) -> str:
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

    if test_printed is True:
        lines += ['', '*Test slip*: ✓ printed']
    elif test_printed is False:
        lines += ['', '*Test slip*: ✗ failed']

    return '\n'.join(lines)


if __name__ == '__main__':
    from dotenv import load_dotenv
    load_dotenv()
    from config.log_setup import setup
    setup('printer_diag')

    do_test = 'test' in sys.argv[1:]
    result = run_diag()
    print(format_report(result))

    if do_test:
        if result.reachable:
            ok = print_test_slip()
            print(f'\nTest slip: {"printed" if ok else "failed"}')
        else:
            print('\nTest slip: skipped (printer not connected)')
