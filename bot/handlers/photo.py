"""Photo message handler — crop, dither, and print an image as a receipt slip."""
from loguru import logger
from telegram import Update
from telegram.ext import ContextTypes

from agents.printer import check_reachable
from bot.security import authorized


@authorized
async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    photos = update.message.photo
    # Use medium size (index 1) — good enough for dithered thermal output,
    # avoids downloading the full-res original.
    photo = photos[min(1, len(photos) - 1)]

    if not check_reachable():
        await update.message.reply_text("Printer not reachable.")
        return

    await update.message.reply_text("Printing…")

    try:
        file = await photo.get_file()
        img_bytes = bytes(await file.download_as_bytearray())
    except Exception as exc:
        logger.error(f'photo_handler: download failed: {exc}')
        await update.message.reply_text("Download failed.")
        return

    from agents.photo_print import print_photo
    ok = print_photo(img_bytes)
    if not ok:
        await update.message.reply_text("Print failed.")
