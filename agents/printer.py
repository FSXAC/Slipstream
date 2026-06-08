from __future__ import annotations

import socket
import sqlite3
from datetime import datetime
from typing import Optional

from loguru import logger

from config.settings import (
    PRINTER_CONNECTION,
    PRINTER_IP,
    PRINTER_PORT,
    USB_PROD_ID,
    USB_VENDOR_ID,
)
from db.models import PrintLog
from db.queries import log_print


def _connect():
    """Open and return an escpos printer object for the configured backend."""
    if PRINTER_CONNECTION == 'usb':
        from escpos.printer import Usb
        return Usb(USB_VENDOR_ID, USB_PROD_ID)
    from escpos.printer import Network
    return Network(PRINTER_IP, PRINTER_PORT)


def _close(p) -> None:
    try:
        if hasattr(p, 'close'):
            p.close()
    except Exception:
        pass


def _log_entry(
    conn: Optional[sqlite3.Connection],
    task_id: Optional[str],
    slip_text: str,
    print_type: str,
    outcome: str,
) -> None:
    if conn is None:
        return
    log_print(conn, PrintLog(
        task_id=task_id,
        printed_at=datetime.now(),
        slip_text=slip_text,
        print_type=print_type,
        outcome=outcome,
    ))


def check_reachable() -> bool:
    """Return True if the printer is reachable without printing anything."""
    if PRINTER_CONNECTION == 'usb':
        try:
            from escpos.printer import Usb
            p = Usb(USB_VENDOR_ID, USB_PROD_ID)
            _close(p)
            return True
        except Exception:
            return False
    # Network: test TCP socket without sending data
    if not PRINTER_IP:
        return False
    try:
        s = socket.create_connection((PRINTER_IP, PRINTER_PORT), timeout=2)
        s.close()
        return True
    except OSError:
        return False


def print_slip(
    text: str,
    print_type: str = 'morning',
    task_id: Optional[str] = None,
    conn: Optional[sqlite3.Connection] = None,
    *,
    _printer=None,
) -> bool:
    """Print a single slip followed by a cut. Returns True on success."""
    opened = _printer is None
    try:
        p = _printer if _printer is not None else _connect()
    except Exception as exc:
        logger.error(f"printer connect failed: {exc}")
        _log_entry(conn, task_id, text, print_type, 'error')
        return False

    try:
        p.text(text + '\n')
        p.cut()
        _log_entry(conn, task_id, text, print_type, 'pending')
        return True
    except Exception as exc:
        logger.error(f"print_slip failed: {exc}")
        _log_entry(conn, task_id, text, print_type, 'error')
        return False
    finally:
        if opened:
            _close(p)


def print_batch(
    slips: list[str],
    print_type: str = 'morning',
    task_ids: Optional[list[Optional[str]]] = None,
    conn: Optional[sqlite3.Connection] = None,
    *,
    _printer=None,
) -> bool:
    """Print multiple slips in one connection. Returns True if all succeeded."""
    if not slips:
        return True
    if task_ids is None:
        task_ids = [None] * len(slips)

    opened = _printer is None
    try:
        p = _printer if _printer is not None else _connect()
    except Exception as exc:
        logger.error(f"printer connect failed: {exc}")
        return False

    try:
        for text, task_id in zip(slips, task_ids):
            p.text(text + '\n')
            p.cut()
            _log_entry(conn, task_id, text, print_type, 'pending')
        return True
    except Exception as exc:
        logger.error(f"print_batch failed at slip {slips.index(text) if 'text' in dir() else '?'}: {exc}")
        return False
    finally:
        if opened:
            _close(p)
