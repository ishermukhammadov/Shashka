"""Entry point: Telegram bot (aiogram) and the Mini App API server run in one process."""
import asyncio
import logging
import os

from aiogram import Bot, Dispatcher
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo
from aiohttp import web

import db
import server

BOT_TOKEN = os.environ["BOT_TOKEN"]
# Public HTTPS URL of this app. Render sets RENDER_EXTERNAL_URL automatically; WEBAPP_URL overrides it.
WEBAPP_URL = os.environ.get("WEBAPP_URL") or os.environ.get("RENDER_EXTERNAL_URL", "")
if not WEBAPP_URL:
    raise SystemExit("Set WEBAPP_URL (public https URL of this app)")
PORT = int(os.environ.get("PORT", "8080"))
LOGO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "logo.png")

dp = Dispatcher()


@dp.message(CommandStart())
async def start(message: Message, command: CommandObject):
    arg = command.args or ""
    if arg.startswith("ref_") and arg[4:].isdigit():
        inviter = int(arg[4:])
        user_id = message.from_user.id
        if inviter != user_id and db.get_user(user_id) is None:
            db.save_pending_referral(user_id, inviter)

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="O'ynash", web_app=WebAppInfo(url=WEBAPP_URL), style="primary")]]
    )
    await message.answer_photo(FSInputFile(LOGO_PATH), caption="Shashka o'yiniga xush kelibsiz!", reply_markup=keyboard)


async def main():
    logging.basicConfig(level=logging.INFO)
    bot = Bot(BOT_TOKEN)
    me = await bot.get_me()
    runner = web.AppRunner(server.make_app(BOT_TOKEN, bot=bot, bot_username=me.username or ""))
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    logging.info("API listening on port %s, bot @%s", PORT, me.username)
    try:
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
