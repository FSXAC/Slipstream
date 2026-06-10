"""Bot command handlers — /ping, /list, /sl, /note, /more, /diag, /help, /version."""
from datetime import date

from loguru import logger
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from bot.security import authorized
from config.settings import BOT_VERSION
from db.init import get_connection
from db.queries import list_tasks_by_status, list_unpurchased, mark_task_printed

_LIST_LIMIT = 10


@authorized
async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.info(f'/ping user_id={update.effective_user.id}')
    await update.message.reply_text("pong 🏓")


@authorized
async def list_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = get_connection()
    try:
        tasks = list_tasks_by_status(conn, "backlog")
    finally:
        conn.close()

    logger.info(f'/list user_id={update.effective_user.id} results={len(tasks)}')
    if not tasks:
        await update.message.reply_text("Backlog is empty. Send me a task to add one.")
        return

    today = date.today()
    lines = [f"📋 *Backlog* ({len(tasks)} task{'s' if len(tasks) != 1 else ''})"]

    for i, task in enumerate(tasks[:_LIST_LIMIT], 1):
        line = f"{i}. {task.title}"
        if task.due_date:
            delta = (task.due_date.date() - today).days
            if delta == 0:
                line += " — due *today*"
            elif delta == 1:
                line += " — due tomorrow"
            elif delta < 0:
                line += f" — *overdue* ({-delta}d)"
            elif delta <= 7:
                line += f" — due in {delta}d"
        if task.constraints:
            line += " ⚠️"
        lines.append(line)

    if len(tasks) > _LIST_LIMIT:
        lines.append(f"_…and {len(tasks) - _LIST_LIMIT} more_")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


@authorized
async def shopping_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    conn = get_connection()
    try:
        items = list_unpurchased(conn)
    finally:
        conn.close()

    logger.info(f'/sl user_id={update.effective_user.id} results={len(items)}')
    if not items:
        await update.message.reply_text(
            "Shopping list is empty.\n"
            "Add items with: `buy: oat milk`",
            parse_mode="Markdown",
        )
        return

    lines = [f"🛒 *Shopping list* ({len(items)} item{'s' if len(items) != 1 else ''})"]
    for item in items:
        lines.append(f"○ {item.title}")

    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("🖨 Print & clear", callback_data="shop_print"),
    ]])
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown", reply_markup=kb)


@authorized
async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.info(f'/help user_id={update.effective_user.id}')
    text = (
        "*Slipstream*\n\n"
        "*Commands*\n"
        "/list — show your backlog\n"
        "/more — print one more top-priority backlog task\n"
        "/sl — show shopping list \\(or /shoppinglist\\)\n"
        "/note [text] — print a note slip immediately\n"
        "/task [command] — escalate, defer, cancel, or rename a task\n"
        "/habit [command] — manage habits\n"
        "/recurring [command] — manage recurring tasks\n"
        "/stack [command] — manage habit stacks\n"
        "/diag — printer diagnostics\n"
        "/diag test — diagnostics \+ print a test slip\n"
        "/ping — check the bot is alive\n"
        "/version — show the bot version\n"
        "/help — show this message\n\n"
        "*Capture*\n"
        "Send any message to add a task to your backlog.\n"
        "`buy: oat milk` — add to shopping list\n"
        "`i: model kit session` — impulse\\-print an IF TIME slip now\n"
        "`breakdown: clean apartment` — decompose into subtasks\n"
        "`ramble: [brain dump]` — extract tasks from a brain dump\n\n"
        "*Constraints* \\(append to any task\\)\n"
        "`[biz]` — Mon–Fri 9am–5pm\n"
        "`[biz: 9am-5pm ET]` — custom business hours\n"
        "`[weekend]` — weekend only\n"
        "`[weekday]` — weekdays only\n"
        "`[hours: 7am-3pm PT]` — custom window\n\n"
        "_Example:_ `Call the dentist`\n"
        "_Example:_ `Call insurance company [biz]`\n"
        "_Example:_ `buy: oat milk`\n"
        "_Example:_ `breakdown: sort out finances`\n\n"
        "*Task management*\n"
        "`/task urgent call dentist` — highest priority\n"
        "`/task boost model kit` — moderate priority bump \\(\\+3\\)\n"
        "`/task snooze pay tax 2 weeks` — defer by N days\n"
        "`/task due call dentist friday` — set due date\n"
        "`/task cancel model kit` — remove from backlog\n"
        "`/task rename old title → new title` — rename\n"
        "`/task info call dentist` — show details\n\n"
        "*Habits*\n"
        "`/habit` — list habits with progress\n"
        "`/habit add meditate 5×/week` — add a habit\n"
        "`/habit done meditate` — log a completion\n"
        "`/habit pause meditate` — pause a habit\n"
        "`/habit resume meditate` — resume a habit\n"
        "`/habit remove meditate` — remove a habit\n\n"
        "*Recurring tasks*\n"
        "`/recurring` — list recurring tasks\n"
        "`/recurring add pay credit card every month` — add one\n"
        "`/recurring done pay credit card` — mark done \\(advances next due\\)\n"
        "`/recurring pause pay credit card` — pause\n"
        "`/recurring remove pay credit card` — remove\n\n"
        "*Habit stacks*\n"
        "`/stack` — list stacks\n"
        "`/stack meditate then journal` — chain two habits\n"
        "`/stack remove meditate` — remove stack starting with a habit"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


@authorized
async def more_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Print one more top-priority backlog task."""
    from agents.morning import _defer_business_hours, _render_task_slip
    from agents.printer import check_reachable, print_batch

    today = date.today()
    conn = get_connection()
    try:
        backlog = list_tasks_by_status(conn, 'backlog')
        backlog = _defer_business_hours(backlog, today)
        if not backlog:
            await update.message.reply_text("Backlog is empty.")
            return

        task = backlog[0]  # list_tasks_by_status returns priority DESC

        if not check_reachable():
            logger.error('/more: printer not reachable')
            await update.message.reply_text("Printer not reachable.")
            return

        slip = _render_task_slip(task, conn, today)
        ok = print_batch([slip], print_type='morning', task_ids=[task.id], conn=conn,
                         qr_data_list=[task.url])
        if ok:
            mark_task_printed(conn, task.id, 'morning')
            conn.commit()
            logger.info(f'/more printed: {task.title!r} task_id={task.id}')
            await update.message.reply_text(f"Printed: *{task.title}*", parse_mode="Markdown")
        else:
            conn.rollback()
            await update.message.reply_text("Print failed.")
    except Exception as exc:
        logger.exception(f'/more error: {exc}')
        conn.rollback()
        await update.message.reply_text("Error printing task.")
    finally:
        conn.close()


@authorized
async def note_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    raw = update.message.text or ''
    parts = raw.split(None, 1)
    text = parts[1] if len(parts) > 1 else ''
    if not text:
        await update.message.reply_text(
            "Usage: `/note your note text here`\n"
            "URLs are printed as QR codes: `/note https://example.com`",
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

    # Determine what text to render on the slip
    if not cleaned and url:
        # URL-only note: use hostname as the body label
        body = url_hostname(url)
    else:
        body = cleaned or text  # fall back to original if extraction left nothing

    if not check_reachable():
        logger.error('note: printer not reachable')
        await update.message.reply_text("Printer not reachable — note not printed.")
        return

    slip = render_note(body)
    ok = print_slip(slip, print_type='note', qr_data=url)
    if ok:
        label = url_hostname(url) if (not cleaned and url) else body
        url_note = f" + QR ({url_hostname(url)})" if url else ""
        logger.info(f'/note printed: {body!r}{url_note}')
        await update.message.reply_text(f"Printed: *{label}*{url_note}", parse_mode="Markdown")
    else:
        await update.message.reply_text("Print failed.")


@authorized
async def version(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.info(f'/version user_id={update.effective_user.id}')
    await update.message.reply_text(f"Slipstream bot version {BOT_VERSION}")


@authorized
async def diag_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Run printer diagnostics. Add 'test' to also print a test slip."""
    from agents.printer_diag import format_report, print_test_slip, run_diag

    do_test = bool(context.args and context.args[0].lower() == 'test')
    logger.info(f'/diag user_id={update.effective_user.id} test={do_test}')

    conn = get_connection()
    try:
        result = run_diag(conn)
    finally:
        conn.close()

    test_printed = None
    if do_test:
        test_printed = print_test_slip() if result.reachable else False

    await update.message.reply_text(format_report(result, test_printed), parse_mode='Markdown')
