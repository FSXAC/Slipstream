"""Shopping list print callback — handles the 'shop_print' inline button."""
from loguru import logger
from telegram import Update
from telegram.ext import ContextTypes

from agents.formatter import render_shopping
from agents.printer import check_reachable, print_slip
from bot.security import authorized
from config.settings import DB_PATH
from db.init import get_connection
from db.queries import list_unpurchased, mark_all_purchased


@authorized
async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    user_id = update.effective_user.id
    conn = get_connection(DB_PATH)
    try:
        items = list_unpurchased(conn)
        if not items:
            logger.info(f'shopping.print user_id={user_id} — nothing to print')
            await query.edit_message_text("Shopping list is already empty.", reply_markup=None)
            return

        if not check_reachable():
            logger.error('shopping.print: printer not reachable')
            await query.answer("Printer not reachable — check connection.", show_alert=True)
            return

        slip = render_shopping(items)
        ok = print_slip(slip, print_type='shopping', conn=conn)
        if not ok:
            await query.answer("Print failed — check printer.", show_alert=True)
            return

        count = mark_all_purchased(conn)
        conn.commit()
        logger.info(f'shopping.print user_id={user_id} items={count}')
        await query.edit_message_text(
            f"🖨 Printed & cleared {count} item{'s' if count != 1 else ''}.",
            reply_markup=None,
        )
    finally:
        conn.close()
