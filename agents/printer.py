from __future__ import annotations

import socket
import sqlite3
from datetime import datetime
from typing import TYPE_CHECKING, Optional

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

if TYPE_CHECKING:
    from db.models import Task
    from PIL import Image


def _connect():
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


def _print_qr(p, qr_data: str) -> None:
    """Print a small native QR code left-aligned above the slip text."""
    try:
        p.set(align='left')
        p.qr(qr_data, native=True, size=2)
        p.text('\n')
    except Exception as exc:
        logger.warning(f'QR print skipped: {exc}')


def check_reachable() -> bool:
    if PRINTER_CONNECTION == 'usb':
        try:
            from escpos.printer import Usb
            p = Usb(USB_VENDOR_ID, USB_PROD_ID)
            _close(p)
            logger.debug('printer reachable (USB)')
            return True
        except Exception:
            logger.debug('printer not reachable (USB)')
            return False
    if not PRINTER_IP:
        return False
    try:
        s = socket.create_connection((PRINTER_IP, PRINTER_PORT), timeout=2)
        s.close()
        logger.debug(f'printer reachable ({PRINTER_IP}:{PRINTER_PORT})')
        return True
    except OSError:
        logger.debug(f'printer not reachable ({PRINTER_IP}:{PRINTER_PORT})')
        return False


def print_slip(
    text: str,
    print_type: str = 'morning',
    task_id: Optional[str] = None,
    conn: Optional[sqlite3.Connection] = None,
    qr_data: Optional[str] = None,
    *,
    _printer=None,
) -> bool:
    """Print a single slip, optionally preceded by a small QR code."""
    opened = _printer is None
    try:
        p = _printer if _printer is not None else _connect()
    except Exception as exc:
        logger.error(f'printer connect failed: {exc}')
        _log_entry(conn, task_id, text, print_type, 'error')
        return False

    try:
        if qr_data is not None:
            _print_qr(p, qr_data)
        p.text(text + '\n')
        p.cut()
        _log_entry(conn, task_id, text, print_type, 'pending')
        logger.debug(f'print_slip ok task_id={task_id} type={print_type}')
        return True
    except Exception as exc:
        logger.error(f'print_slip failed: {exc}')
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
    qr_data_list: Optional[list[Optional[str]]] = None,
    *,
    _printer=None,
) -> bool:
    """Print multiple slips in one connection. Returns True if all succeeded."""
    if not slips:
        return True
    if task_ids is None:
        task_ids = [None] * len(slips)
    if qr_data_list is None:
        qr_data_list = [None] * len(slips)

    opened = _printer is None
    try:
        p = _printer if _printer is not None else _connect()
    except Exception as exc:
        logger.error(f'printer connect failed: {exc}')
        return False

    try:
        for text, task_id, qr_data in zip(slips, task_ids, qr_data_list):
            if qr_data is not None:
                _print_qr(p, qr_data)
            p.text(text + '\n')
            p.cut()
            _log_entry(conn, task_id, text, print_type, 'pending')
        logger.info(f'print_batch ok: {len(slips)} slip(s) type={print_type}')
        return True
    except Exception as exc:
        logger.error(f'print_batch failed: {exc}')
        return False
    finally:
        if opened:
            _close(p)


# ── Image API ─────────────────────────────────────────────────────────────────

def print_image(img: 'Image.Image') -> bool:
    """Print a PIL Image on the receipt, then cut. No DB logging.

    Uses ESC * (bitImageColumn) — the most universally supported image command
    on Rongta/receipt printers. Sends ESC @ first to clear any leftover printer
    state from a previous interrupted job.
    """
    try:
        p = _connect()
    except Exception as exc:
        logger.error(f'printer connect failed: {exc}')
        return False
    try:
        p._raw(b'\x1b\x40')  # ESC @ — printer init, clears buffer/state
        p.image(img, impl='bitImageColumn', center=False)
        p.cut()
        logger.info('print_image: ok')
        return True
    except Exception as exc:
        logger.error(f'print_image failed: {exc}')
        return False
    finally:
        _close(p)


# ── Task-level API ────────────────────────────────────────────────────────────

def print_task(
    task: 'Task',
    print_type: str = 'morning',
    conn: Optional[sqlite3.Connection] = None,
    *,
    _printer=None,
) -> bool:
    """Format a Task as a oneoff slip and print it.

    High-level convenience wrapper — callers pass a Task object directly
    without touching the formatter or managing QR data.
    """
    logger.info(f'print_task: "{task.title}" type={print_type}')
    from agents.formatter import render_oneoff
    slip = render_oneoff(task)
    return print_slip(
        slip,
        print_type=print_type,
        task_id=task.id,
        conn=conn,
        qr_data=task.title,
        _printer=_printer,
    )


def print_tasks(
    tasks: list['Task'],
    print_type: str = 'morning',
    conn: Optional[sqlite3.Connection] = None,
    *,
    _printer=None,
) -> bool:
    """Format a list of Tasks as oneoff slips and print them in one connection."""
    logger.info(f'print_tasks: {len(tasks)} task(s) type={print_type}')
    from agents.formatter import render_oneoff
    slips = [render_oneoff(t) for t in tasks]
    task_ids = [t.id for t in tasks]
    qr_data_list = [t.title for t in tasks]
    return print_batch(
        slips,
        print_type=print_type,
        task_ids=task_ids,
        conn=conn,
        qr_data_list=qr_data_list,
        _printer=_printer,
    )
