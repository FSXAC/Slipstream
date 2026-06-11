"""Free-text message handler — task and shopping item capture."""
import asyncio
from datetime import date, datetime

from loguru import logger
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from agents.triage import check_duplicate, decompose_task, extract_from_ramble, parse_constraint_tag, score_energy, triage_task
from bot.security import authorized
from db.init import get_connection
from db.models import Task
from agents.url_utils import extract_url
from db.queries import add_shopping_item, create_task, get_task, list_tasks_by_status, mark_task_printed, update_task_constraints, update_task_due_date, update_task_energy, update_task_priority, update_task_status, update_task_title, update_task_url

SHOPPING_PREFIX = "buy:"
IMPULSE_PREFIX = "i:"
BREAKDOWN_PREFIX = "breakdown:"
RAMBLE_PREFIX = "ramble:"
NOTE_PREFIX = "note:"


@authorized
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.message.text.strip()

    if text.lower().startswith(SHOPPING_PREFIX):
        await _add_shopping(update, text[len(SHOPPING_PREFIX):].strip())
    elif text.lower().startswith(IMPULSE_PREFIX):
        await _print_ondemand(update, text[len(IMPULSE_PREFIX):].strip())
    elif text.lower().startswith(RAMBLE_PREFIX):
        await _add_ramble(update, text[len(RAMBLE_PREFIX):].strip())
    elif text.lower().startswith(NOTE_PREFIX):
        await _print_note(update, text[len(NOTE_PREFIX):].strip())
    else:
        await _add_task(update, context, text)


async def _capture_core(
    update: Update,
    raw_title: str,
) -> tuple | None:
    """URL extract → constraint parse → create inbox task → triage → apply fields.

    Returns (task_id, clean_title, energy, minutes, sched_note, effective_constraint, task_url)
    or None if a validation error was already replied to the user.
    """
    raw_title, task_url, had_multiple_urls = extract_url(raw_title)
    if had_multiple_urls:
        await update.message.reply_text(
            "Multiple URLs detected — only the first will be attached to this task.",
        )

    if not raw_title and task_url:
        await update.message.reply_text(
            "That looks like a bare link — what's it for? "
            "Add a description before the URL, e.g. *Read article: https://...*",
            parse_mode="Markdown",
        )
        return None

    after_tag, inline_constraint = parse_constraint_tag(raw_title)

    task = Task(title=after_tag, source="telegram", status="inbox")
    conn = get_connection()
    try:
        with conn:
            create_task(conn, task)
    finally:
        conn.close()

    today = date.today()
    clean_title, energy, minutes, due_date, sched_note, triage_constraint, is_appointment = (
        await asyncio.to_thread(triage_task, after_tag, today)
    )

    if is_appointment:
        conn = get_connection()
        try:
            with conn:
                update_task_status(conn, task.id, "cancelled")
        finally:
            conn.close()
        date_hint = f" on {sched_note}" if sched_note else (f" on {due_date}" if due_date else "")
        await update.message.reply_text(
            f"That sounds like a calendar event{date_hint} — add it to your calendar directly. "
            "I only track actionable tasks.",
        )
        return None

    effective_constraint = inline_constraint if inline_constraint is not None else triage_constraint

    conn = get_connection()
    try:
        with conn:
            if clean_title != after_tag:
                update_task_title(conn, task.id, clean_title)
            if energy is not None:
                update_task_energy(conn, task.id, energy, minutes)
            if due_date is not None:
                update_task_due_date(conn, task.id, datetime(due_date.year, due_date.month, due_date.day))
            if effective_constraint is not None:
                update_task_constraints(conn, task.id, effective_constraint)
            if task_url is not None:
                update_task_url(conn, task.id, task_url)
    finally:
        conn.close()

    return task.id, clean_title, energy, minutes, sched_note, effective_constraint, task_url


async def _add_task(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> None:
    if not text:
        return

    breakdown_requested = text.lower().startswith(BREAKDOWN_PREFIX)
    raw_title = text[len(BREAKDOWN_PREFIX):].strip() if breakdown_requested else text

    if breakdown_requested:
        if raw_title.lower().startswith(SHOPPING_PREFIX):
            await _add_shopping(update, raw_title[len(SHOPPING_PREFIX):].strip())
            return
        if raw_title.lower().startswith(IMPULSE_PREFIX):
            await _print_ondemand(update, raw_title[len(IMPULSE_PREFIX):].strip())
            return

    result = await _capture_core(update, raw_title)
    if result is None:
        return

    task_id, clean_title, energy, minutes, sched_note, effective_constraint, task_url = result

    # Decompose only when explicitly requested (breakdown: prefix)
    subtask_titles = None
    if breakdown_requested:
        subtask_titles = await asyncio.to_thread(decompose_task, clean_title)

    subtask_scores: list[tuple] = []
    if subtask_titles:
        subtask_scores = list(await asyncio.gather(
            *[asyncio.to_thread(score_energy, t) for t in subtask_titles]
        ))

    conn = get_connection()
    try:
        with conn:
            if subtask_titles:
                update_task_status(conn, task_id, "cancelled")
                subtasks = [
                    Task(title=t, source="telegram", status="backlog", parent_id=task_id)
                    for t in subtask_titles
                ]
                for i, st in enumerate(subtasks):
                    create_task(conn, st)
                    e, m = subtask_scores[i] if i < len(subtask_scores) else (None, None)
                    if e is not None:
                        update_task_energy(conn, st.id, e, m)
    finally:
        conn.close()

    if subtask_titles:
        parts = "\n".join(f"{i}. {t}" for i, t in enumerate(subtask_titles, 1))
        logger.info(f"Task decomposed: {task_id} — {clean_title!r} → {len(subtask_titles)} subtasks")
        await update.message.reply_text(f"Broken into {len(subtask_titles)} tasks:\n{parts}")
        return

    # Atomic task — check for duplicates against backlog,
    # excluding tasks already printed today (actioned, not abandoned).
    today = date.today()
    conn = get_connection()
    try:
        backlog = list_tasks_by_status(conn, 'backlog')
    finally:
        conn.close()

    dedup_pool = [
        t for t in backlog
        if not (t.last_printed and t.last_printed.date() == today)
    ]
    is_dup, dup_id = await asyncio.to_thread(check_duplicate, clean_title, dedup_pool)

    if is_dup and dup_id:
        conn = get_connection()
        try:
            with conn:
                update_task_status(conn, task_id, "cancelled")
            dup_task = get_task(conn, dup_id)
        finally:
            conn.close()

        dup_title = dup_task.title if dup_task else "existing task"
        kb = InlineKeyboardMarkup([[
            InlineKeyboardButton("Add as new", callback_data=f"dedup:addnew:{task_id}"),
        ]])
        logger.info(f"Duplicate detected: {task_id!r} ~ {dup_id!r} — new task auto-cancelled")
        await update.message.reply_text(
            f"Already in your backlog: *{dup_title}*",
            parse_mode="Markdown",
            reply_markup=kb,
        )
        return

    # Promote to backlog
    conn = get_connection()
    try:
        with conn:
            update_task_status(conn, task_id, "backlog")
    finally:
        conn.close()

    mins_str = f" · ~{minutes}m" if minutes is not None else ""
    energy_label = f"E={energy}" if energy is not None else "E=?"
    sched_str = f"Printing {sched_note}" if sched_note else "Added to backlog"
    detail_str = f"{sched_str}{mins_str} · {energy_label}"

    ctype = effective_constraint.get("type") if effective_constraint else None
    cnote = effective_constraint.get("note") if effective_constraint else None
    if ctype == "business_hours":
        constraint_str = f"\n⚠️ {cnote or 'Mon–Fri 9am–5pm'}"
    elif ctype == "weekend_only":
        constraint_str = "\n⚠️ Weekends only"
    elif ctype == "weekday_only":
        constraint_str = "\n⚠️ Weekdays only"
    elif ctype == "custom_window" and cnote:
        constraint_str = f"\n⚠️ {cnote}"
    else:
        constraint_str = ""

    url_str = "\n🔗 Link attached" if task_url else ""
    logger.info(f"Task captured: {task_id} — {clean_title!r} (energy={energy}{mins_str})")
    await update.message.reply_text(
        f"Got it — *{clean_title}*\n{detail_str}{constraint_str}{url_str}",
        parse_mode="Markdown",
    )


async def _print_ondemand(update: Update, text: str) -> None:
    """Triage + immediately print: identical to adding a task then /task print."""
    if not text:
        await update.message.reply_text("What task should I print?")
        return

    result = await _capture_core(update, text)
    if result is None:
        return

    task_id, clean_title, energy, minutes, sched_note, effective_constraint, task_url = result

    from agents.formatter import render_oneoff
    from agents.printer import check_reachable, print_slip
    from agents.scorer import score_priority

    today = date.today()

    # Promote to backlog and score priority
    conn = get_connection()
    try:
        with conn:
            update_task_status(conn, task_id, 'backlog')
            task = get_task(conn, task_id)
            update_task_priority(conn, task_id, score_priority(task))
            task = get_task(conn, task_id)
    finally:
        conn.close()

    mins_str = f" · ~{minutes}m" if minutes is not None else ""
    energy_label = f"E={energy}" if energy is not None else "E=?"

    if not check_reachable():
        logger.info(f'capture: i: printer unreachable — {task_id!r} left in backlog')
        await update.message.reply_text(
            f"Saved: *{clean_title}*\n{energy_label}{mins_str}\nPrinter offline — will come up in tomorrow's batch.",
            parse_mode="Markdown",
        )
        return

    conn = get_connection()
    try:
        slip = render_oneoff(task, today)
        mark_task_printed(conn, task_id, 'morning')
        conn.commit()
        ok = print_slip(slip, print_type='morning', task_id=task_id, conn=conn, qr_data=task_url)
        conn.commit()
    finally:
        conn.close()

    logger.info(f'capture: i: task_id={task_id!r} title={clean_title!r} ok={ok}')
    if ok:
        await update.message.reply_text(
            f"Printed: *{clean_title}*\n{energy_label}{mins_str}",
            parse_mode="Markdown",
        )
    else:
        await update.message.reply_text(
            f"*{clean_title}* saved — print failed; it'll come up in tomorrow's batch.",
            parse_mode="Markdown",
        )


def _build_ramble_reply(
    saved: list,   # list of (title, energy, minutes, urgent)
    dropped: list, # list of {"title", "note"}
) -> str:
    n_saved = len(saved)

    if not saved and not dropped:
        return (
            "Nothing actionable in there — that's ok, sometimes you just need to get it out. "
            "Your backlog is unchanged."
        )

    lines = []
    if n_saved == 0:
        lines.append("Honestly? Nothing in there needed action right now.")
    elif n_saved == 1:
        lines.append("Just the one thing worth keeping:")
    else:
        lines.append(f"Got it. Here's what matters ({n_saved} things):")

    if saved:
        lines.append("")
        lines.append("*Added to your backlog:*")
        for title, energy, minutes, urgent in saved:
            e_str = f"⚡{energy}" if energy is not None else "⚡?"
            m_str = f" ~{minutes}m" if minutes is not None else ""
            flag = " 🔴" if urgent else ""
            lines.append(f"• {title}{flag} {e_str}{m_str}")

    if dropped:
        lines.append("")
        lines.append("*Setting aside:*")
        for item in dropped:
            note_str = f" — {item['note']}" if item.get("note") else ""
            lines.append(f"• {item['title']}{note_str}")

    lines.append("")
    if n_saved > 0:
        lines.append("You can let the rest go. The important things are in your backlog.")
    else:
        lines.append("You can let it all go.")

    return "\n".join(lines)


async def _add_ramble(update: Update, text: str) -> None:
    if not text:
        await update.message.reply_text(
            "Just start talking — send me everything on your mind after `ramble:`",
            parse_mode="Markdown",
        )
        return

    extracted = await asyncio.to_thread(extract_from_ramble, text)

    if not extracted:
        await update.message.reply_text(
            "I had trouble pulling tasks out of that — the API might be struggling. "
            "Try again in a moment, or just send tasks one by one."
        )
        return

    backlog_items = [t for t in extracted if t["important"]]
    dropped_items = [t for t in extracted if not t["important"]]

    # Score energy for all backlog tasks concurrently
    energy_results: list = []
    if backlog_items:
        energy_results = list(await asyncio.gather(
            *[asyncio.to_thread(score_energy, t["title"]) for t in backlog_items]
        ))

    saved = []
    conn = get_connection()
    try:
        with conn:
            for i, item in enumerate(backlog_items):
                task = Task(title=item["title"], source="telegram", status="backlog")
                create_task(conn, task)
                energy, minutes = energy_results[i] if i < len(energy_results) else (None, None)
                if energy is not None:
                    update_task_energy(conn, task.id, energy, minutes)
                if item["urgent"]:
                    update_task_priority(conn, task.id, 8.0)
                saved.append((item["title"], energy, minutes, item["urgent"]))
    finally:
        conn.close()

    logger.info(
        f"Ramble: saved {len(saved)} tasks "
        f"({sum(1 for *_, u in saved if u)} urgent), "
        f"dropped {len(dropped_items)}"
    )
    reply = _build_ramble_reply(saved, dropped_items)
    await update.message.reply_text(reply, parse_mode="Markdown")


async def _print_note(update: Update, text: str) -> None:
    if not text:
        await update.message.reply_text(
            "Usage: `note: your text here` — URLs become QR codes",
            parse_mode="Markdown",
        )
        return

    from agents.formatter import render_note
    from agents.printer import check_reachable, print_slip
    from agents.url_utils import extract_url, hostname as url_hostname

    cleaned, url, had_multiple = extract_url(text)
    if had_multiple:
        await update.message.reply_text(
            "Multiple URLs detected — only the first will be used as QR."
        )

    if not cleaned and url:
        body = url_hostname(url)
    else:
        body = cleaned or text

    if not check_reachable():
        logger.error('note: printer not reachable')
        await update.message.reply_text("Printer not reachable — note not printed.")
        return

    slip = render_note(body)
    ok = print_slip(slip, print_type='note', qr_data=url)
    if ok:
        label = url_hostname(url) if (not cleaned and url) else body
        url_note = f" + QR ({url_hostname(url)})" if url else ""
        logger.info(f'note: printed {body!r}{url_note}')
        await update.message.reply_text(f"Printed: *{label}*{url_note}", parse_mode="Markdown")
    else:
        await update.message.reply_text("Print failed.")


async def _add_shopping(update: Update, text: str) -> None:
    if not text:
        await update.message.reply_text("What should I add to the shopping list?")
        return

    conn = get_connection()
    try:
        with conn:
            item = add_shopping_item(conn, text)
    finally:
        conn.close()

    logger.info(f"Shopping item added: {item.id} — {item.title!r}")
    await update.message.reply_text(f"Added to shopping list: *{item.title}*", parse_mode="Markdown")
