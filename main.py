"""Entry point: Telegram bot (aiogram) and the Mini App API server run in one process."""
import asyncio
import logging
import os
import time
from datetime import datetime, timedelta, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramRetryAfter
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo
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
WELCOME_GIF_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "welcome.gif")
# Adminlar (vergul bilan ajratilgan Telegram ID lar). /broadcast faqat ularga ishlaydi.
ADMIN_IDS = {int(x) for x in os.environ.get("ADMIN_IDS", "7909186685").split(",") if x.strip().isdigit()}
BROADCAST_DELAY = 0.05  # sekundiga ~20 xabar, Telegram limitidan past
BROADCAST_TTL = 24 * 3600  # xabar foydalanuvchilarda necha soniya turadi (1 kun)

dp = Dispatcher()


async def _expire(bot: Bot, sent):
    """TTL dan keyin yuborilgan xabarlarni foydalanuvchilar chatidan o'chiradi."""
    await asyncio.sleep(BROADCAST_TTL)
    for uid, mid in sent:
        try:
            await bot.delete_message(chat_id=uid, message_id=mid)
        except Exception as exc:  # foydalanuvchi o'zi o'chirgan yoki bloklagan bo'lishi mumkin
            logging.info("expire %s/%s failed: %s", uid, mid, exc)
        await asyncio.sleep(BROADCAST_DELAY)


async def _broadcast(bot: Bot, admin_id: int, from_chat: int, msg_id: int):
    """Xabarni barcha foydalanuvchilarga nusxalaydi (matn, rasm, video, audio, fayl)."""
    ok = failed = 0
    sent = []
    user_ids = db.all_user_ids()
    for uid in user_ids:
        for attempt in range(2):
            try:
                res = await bot.copy_message(chat_id=uid, from_chat_id=from_chat, message_id=msg_id)
                sent.append((uid, res.message_id))
                ok += 1
                break
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after + 1)
            except Exception as exc:  # bloklagan yoki botni boshlamagan
                logging.info("broadcast to %s failed: %s", uid, exc)
                failed += 1
                break
        await asyncio.sleep(BROADCAST_DELAY)
    asyncio.create_task(_expire(bot, sent))
    await bot.send_message(
        admin_id,
        f"Yuborish tugadi. Jami: {len(user_ids)}, yetib bordi: {ok}, yetmadi: {failed}. "
        f"Xabar {BROADCAST_TTL // 3600} soatdan keyin avtomatik o'chadi.",
    )


@dp.message(Command("broadcast"))
async def broadcast(message: Message, bot: Bot):
    if message.from_user.id not in ADMIN_IDS:
        return  # adminlarga boshqa javob bermaymiz
    src = message.reply_to_message
    if src is None:
        await message.answer("Yuboriladigan xabarga reply qilib /broadcast yozing (matn, rasm, video, audio yoki fayl).")
        return
    # Avval oldindan ko'rish, keyin tasdiqlash. Tugma ma'lumotida manba xabar saqlanadi.
    await bot.copy_message(chat_id=message.from_user.id, from_chat_id=src.chat.id, message_id=src.message_id)
    total = len(db.all_user_ids())
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Yuborish", callback_data=f"bc:s:{src.chat.id}:{src.message_id}"),
        InlineKeyboardButton(text="❌ Bekor qilish", callback_data="bc:c"),
    ]])
    await message.answer(f"Yuqoridagi xabar {total} ta foydalanuvchiga yuboriladi. Tasdiqlaysizmi?", reply_markup=keyboard)


@dp.message(Command("stats"))
async def stats(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    tz = timezone(timedelta(hours=5))  # Toshkent vaqti
    today = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    s = db.stats(online_after=time.time() - server.ONLINE_WINDOW, today_start=today)
    await message.answer(
        "📊 Statistika\n"
        f"Foydalanuvchilar: {s['users']}\n"
        f"Hozir onlayn: {s['online']}\n"
        f"O'ynayotganlar: {s['playing']} o'yinchi ({s['games']} ta o'yin)\n"
        f"Qidiruvdagilar: {s['queued']}\n"
        f"Bugun ro'yxatdan o'tganlar: {s['new_today']}\n"
        f"Bugun faol bo'lganlar: {s['active_today']}"
    )


@dp.callback_query(F.data.startswith("bc:"))
async def broadcast_confirm(callback: CallbackQuery, bot: Bot):
    if callback.from_user.id not in ADMIN_IDS:
        return await callback.answer()
    parts = callback.data.split(":")
    if parts[1] == "c":
        await callback.message.edit_text("Bekor qilindi.")
        return await callback.answer()
    _, _, chat_id, msg_id = parts
    await callback.message.edit_text("Yuborish boshlandi...")
    await callback.answer()
    asyncio.create_task(_broadcast(bot, callback.from_user.id, int(chat_id), int(msg_id)))


@dp.message(CommandStart())
async def start(message: Message, command: CommandObject):
    arg = command.args or ""
    if arg.startswith("ref_") and arg[4:].isdigit():
        inviter = int(arg[4:])
        user_id = message.from_user.id
        if inviter != user_id and db.get_user(user_id) is None:
            db.save_pending_referral(user_id, inviter)

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="▶️ O'YINNI BOSHLASH", web_app=WebAppInfo(url=WEBAPP_URL), style="primary")]]
    )
    await message.answer_animation(FSInputFile(WELCOME_GIF_PATH), reply_markup=keyboard)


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
