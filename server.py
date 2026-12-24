"""HTTP API and static hosting for the Mini App."""
import asyncio
import hashlib
import hmac
import json
import logging
import mimetypes
import os
import random
import re
import time
import uuid
from datetime import date, datetime, timedelta
from urllib.parse import parse_qsl
from zoneinfo import ZoneInfo

from aiohttp import web

import botai
import db
import game
import shop

log = logging.getLogger("shashka")

TZ = ZoneInfo("Asia/Tashkent")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INDEX_PATH = os.path.join(BASE_DIR, "static", "index.html")
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", os.path.join(BASE_DIR, "uploads"))
MAX_UPLOAD = 20 * 1024 * 1024

MOVE_TIMEOUT = 60          # seconds per move
SEARCH_TIMEOUT = 60        # seconds to look for an opponent
DISCONNECT_AFTER = 15      # silent this long -> counted as disconnected
RECONNECT_GRACE = 60       # then this much more to come back before forfeit
ONLINE_WINDOW = 60         # "online now" if seen within this many seconds
QUIET_LIMIT = 15           # plies without a capture -> draw
DAILY_BONUS = 10
REGISTER_BONUS = 100
REFERRAL_BONUS = 15
K_FACTOR = 32
STAKE_LOCK = {1: 0, 5: 0, 10: 0, 20: 200, 50: 500}   # balance needed to unlock each stake
REGIONS = [
    "Andijon", "Buxoro", "Farg'ona", "Jizzax", "Namangan", "Navoiy", "Qashqadaryo",
    "Qoraqalpog'iston Respublikasi", "Samarqand", "Sirdaryo", "Surxondaryo",
    "Toshkent viloyati", "Xorazm", "Toshkent shahri",
]
LANGS = {"uz", "ru", "en"}
THEMES = {"day", "night"}
NICK_RE = re.compile(r"^[A-Za-z0-9_]{3,16}$")
MEDIA_KINDS = {"photo": "image/", "voice": "audio/", "video": "video/"}
COLOR_OF_FIELD = {"w": "seen_white", "b": "seen_black"}


def now():
    return time.time()


BOT_DELAY = 1.2          # bot yurishidan oldin kutish (sekund), real ko'rinishi uchun
_bot_locks = {}

REMATCH_WINDOW = 15      # raqib revanchga javob berish uchun soniya
REMATCH = {}             # game_id -> {"from", "to", "until", "stake"}
REMATCH_DECLINED = {}    # tg_id -> True, rad etilganini so'ragan o'yinchiga xabar uchun


MAX_AVATAR = 5 * 1024 * 1024
AVATAR_DIR = os.path.join(UPLOAD_DIR, "avatars")


def photo_of(u):
    """Profil rasmining versiyasi (keshni yangilash uchun) yoki None."""
    p = u["avatar_path"] if "avatar_path" in u.keys() else None
    if not p or not os.path.exists(p):
        return None
    return os.path.basename(p).split(".")[0]


def bot_color(g):
    """Rang, agar o'yinda bot bo'lsa; aks holda None."""
    if g["white"] in botai.BY_ID:
        return game.WHITE
    if g["black"] in botai.BY_ID:
        return game.BLACK
    return None


def today_str():
    return datetime.now(TZ).date().isoformat()


def seconds_to_bonus_reset():
    """Kunlik bonus yangilanishigacha qolgan soniya (Toshkent bo'yicha keyingi yarim tun)."""
    t = datetime.now(TZ)
    nxt = (t + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int((nxt - t).total_seconds())


def err(msg, status=400):
    return web.json_response({"error": msg}, status=status)


# ---- Telegram auth -------------------------------------------------------

def validate_init_data(init_data, bot_token):
    """Check the WebApp initData signature. Returns the Telegram user dict or None."""
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received = pairs.pop("hash", None)
    if not received or "user" not in pairs:
        return None
    check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        return None
    if now() - int(pairs.get("auth_date", 0)) > 86400:
        return None
    return json.loads(pairs["user"])


@web.middleware
async def auth_middleware(request, handler):
    if not request.path.startswith("/api/"):
        return await handler(request)
    tg_user = validate_init_data(request.headers.get("X-Init-Data", ""), request.app["bot_token"])
    if not tg_user:
        return err("Autentifikatsiya xatosi", 401)
    request["tg"] = tg_user
    if db.get_user(tg_user["id"]):
        db.update_user(tg_user["id"], last_seen=now())
    return await handler(request)


# ---- helpers -------------------------------------------------------------

def public(u):
    return {
        "tg_id": u["tg_id"], "nick": u["nick"], "first_name": u["first_name"],
        "last_name": u["last_name"], "elo": u["elo"], "diamonds": u["diamonds"],
        "lang": u["lang"], "theme": u["theme"], "sound": bool(u["sound"]),
        "private": bool(u["private"]), "avatar": u["avatar"], "photo": photo_of(u),
        "equipped_frame": u["equipped_frame"], "equipped_board": u["equipped_board"],
        "equipped_piece": u["equipped_piece"],
    }


def short_user(u):
    return {"tg_id": u["tg_id"], "nick": u["nick"], "avatar": u["avatar"], "photo": photo_of(u),
            "frame": u["equipped_frame"], "elo": u["elo"], "last_seen": u["last_seen"]}


def color_of(g, tg_id):
    return game.WHITE if g["white"] == tg_id else game.BLACK


def age_from(birth):
    t = datetime.now(TZ).date()
    return t.year - birth.year - ((t.month, t.day) < (birth.month, birth.day))


def palette_for(index, kind):
    light, dark = shop.palette(kind, index)
    return [light, dark]


def game_view(g, tg_id):
    my_color = color_of(g, tg_id)
    board = json.loads(g["board"])
    moves = []
    if g["to_move"] == my_color:
        moves = [
            {"from": list(m["from"]), "path": [list(p) for p in m["path"]]}
            for m in game.legal_moves(board, my_color)
        ]
    opp_id = g["black"] if my_color == game.WHITE else g["white"]
    opp = db.get_user(opp_id)
    me = db.get_user(tg_id)
    w_user = db.get_user(g["white"])
    b_user = db.get_user(g["black"])
    opp_seen = g[COLOR_OF_FIELD[game.opponent(my_color)]]
    incoming = None
    if opp_id and opp_id > 0:
        for m in reversed(db.conversation(tg_id, opp_id, 20)):
            if m["from_id"] == opp_id:
                incoming = {"id": m["id"], "kind": m["kind"], "body": m["body"],
                            "unread": m["read_at"] is None}
                break
    return {
        "incoming": incoming,
        "id": g["id"],
        "color": my_color,
        "stake": g["stake"],
        "board": board,
        "to_move": g["to_move"],
        "moves": moves,
        "clock": MOVE_TIMEOUT - (now() - g["last_move_at"]),
        "board_colors": palette_for(me["equipped_board"], "board"),
        "piece_colors": {
            "w": shop.palette("piece", w_user["equipped_piece"])[0],
            "b": shop.palette("piece", b_user["equipped_piece"])[1],
        },
        "opponent": {
            "tg_id": opp_id,
            "nick": botai.BY_ID[opp_id][1]["title"] if opp_id in botai.BY_ID else opp["nick"],
            "elo": opp["elo"], "avatar": opp["avatar"], "photo": photo_of(opp),
            "frame": opp["equipped_frame"],
            "online": opp_id in botai.BY_ID or now() - opp_seen <= DISCONNECT_AFTER,
        } if opp else None,
        "offline_color": g["offline_color"],
    }


def result_notice(g, tg_id, reason):
    if g["result"] == "draw":
        kind = "draw"
    elif g["result"] == color_of(g, tg_id):
        kind = "win"
    else:
        kind = "loss"
    opp = g["black"] if g["white"] == tg_id else g["white"]
    is_bot = bot_color(g) is not None
    # Raqib bilan do'stlik holati (bot bo'lsa yoki o'zi bo'lsa — yo'q)
    friend_rel = None if (is_bot or opp <= 0) else (db.rel(tg_id, opp) or "none")
    return {
        "kind": kind, "reason": reason,
        "game_id": g["id"], "stake": g["stake"], "bot": is_bot,
        "opp_id": None if friend_rel is None else opp,
        "friend_rel": friend_rel,
    }


def settle(g, winner, reason):
    """Finish a game: pay out olmos, update ELO, store result. Returns the updated row."""
    if bot_color(g) is not None:
        # Bot o'yinida olmos ham, reyting ham o'zgarmaydi
        uw, ub = db.get_user(g["white"]), db.get_user(g["black"])
        db.finish_game(g["id"], winner or "draw", reason, uw["elo"], ub["elo"])
        return db.get_game(g["id"])
    stake = g["stake"]
    if winner is None:
        db.add_olmos(g["white"], stake)
        db.add_olmos(g["black"], stake)
        score_white = 0.5
    else:
        winner_id = g["white"] if winner == game.WHITE else g["black"]
        db.add_olmos(winner_id, 2 * stake)
        score_white = 1.0 if winner == game.WHITE else 0.0

    uw, ub = db.get_user(g["white"]), db.get_user(g["black"])
    expected_w = 1 / (1 + 10 ** ((ub["elo"] - uw["elo"]) / 400))
    new_w = round(uw["elo"] + K_FACTOR * (score_white - expected_w))
    new_b = round(ub["elo"] + K_FACTOR * ((1 - score_white) - (1 - expected_w)))
    db.set_elo(g["white"], new_w)
    db.set_elo(g["black"], new_b)

    db.finish_game(g["id"], winner or "draw", reason, new_w, new_b)
    return db.get_game(g["id"])


def check_move_timeout(g):
    if g["status"] != "active" or now() - g["last_move_at"] <= MOVE_TIMEOUT:
        return g
    if bot_color(g) == g["to_move"]:
        return g  # bot o'z navbatida vaqt bilan cheklanmaydi
    return settle(g, game.opponent(g["to_move"]), "timeout")


def check_presence(g, tg_id):
    """Track who is connected. A player silent for too long loses after the grace period."""
    my_color = color_of(g, tg_id)
    db.set_presence(g["id"], COLOR_OF_FIELD[my_color], now())
    g = db.get_game(g["id"])
    opp_color = game.opponent(my_color)
    opp_seen = g[COLOR_OF_FIELD[opp_color]]

    if g["offline_color"] == opp_color:
        if opp_seen > g["offline_since"]:
            db.set_offline(g["id"], None, None)
        elif now() - g["offline_since"] > DISCONNECT_AFTER + RECONNECT_GRACE:
            return settle(g, my_color, "disconnect")
    elif g["offline_color"] is None and now() - opp_seen > DISCONNECT_AFTER:
        db.set_offline(g["id"], opp_color, opp_seen)
    return db.get_game(g["id"])


async def bot_turn(g):
    """Agar navbat botda bo'lsa, botning yurishini bajaradi. Yangi holatni qaytaradi."""
    color = bot_color(g)
    if color is None:
        return g
    lock = _bot_locks.setdefault(g["id"], asyncio.Lock())
    async with lock:
        g = db.get_game(g["id"])
        if g["status"] != "active" or g["to_move"] != color or now() - g["last_move_at"] < BOT_DELAY:
            return g
        board = json.loads(g["board"])
        bot_id = g["white"] if color == game.WHITE else g["black"]
        level = botai.BY_ID[bot_id][0]
        m = await asyncio.to_thread(botai.choose_move, board, color, level)
        if m is None:
            return settle(g, game.opponent(color), "no_moves")
        new_board = game.apply_move(board, m)
        quiet = 0 if m["captured"] else g["quiet_plies"] + 1
        nxt = game.opponent(color)
        if quiet >= QUIET_LIMIT:
            return settle(g, None, "quiet_plies")
        winner = game.outcome(new_board, nxt)
        if winner:
            return settle(g, winner, "no_moves")
        db.save_game(g["id"], new_board, nxt, quiet, now())
        return db.get_game(g["id"])


def try_match(tg_id, stake):
    """Pair this player with a queued opponent of the same stake. Returns the new game or None."""
    me = db.get_user(tg_id)
    skip = db.blocked_either_way(tg_id)
    while True:
        opp_id = db.pop_opponent(stake, tg_id, skip)
        if opp_id is None:
            return None
        opp = db.get_user(opp_id)
        if not opp or opp["diamonds"] < stake:
            continue
        if me["diamonds"] < stake:
            db.leave_queue(tg_id)
            return None
        db.leave_queue(tg_id)
        db.add_olmos(tg_id, -stake)
        db.add_olmos(opp_id, -stake)
        white, black = (tg_id, opp_id) if random.random() < 0.5 else (opp_id, tg_id)
        gid = db.create_game(white, black, stake, game.initial_board(), game.WHITE, now())
        return db.get_game(gid)


async def notify(request, tg_id, text):
    bot = request.app.get("bot")
    if not bot:
        return
    try:
        await bot.send_message(tg_id, text)
    except Exception as exc:  # user has not started the bot, or was blocked there
        log.info("notify %s failed: %s", tg_id, exc)


def require_user(request):
    u = db.get_user(request["tg"]["id"])
    return u


# ---- state, registration, bonus ------------------------------------------

async def get_state(request):
    tg = request["tg"]["id"]
    u = db.get_user(tg)
    if not u:
        return web.json_response({"registered": False})

    out = {
        "registered": True,
        "me": public(u),
        "rank": db.rank(tg),
        "stakes": [{"stake": s, "unlocked": u["diamonds"] >= lock} for s, lock in STAKE_LOCK.items()],
        "daily_available": u["last_bonus_date"] != today_str(),
        "bonus_reset_in": seconds_to_bonus_reset(),
        "unread": db.unread_total(tg),
        "incoming_requests": len(db.relations_of(tg, "in")),
        "owned": sorted(db.owned_items(tg) | shop.FREE_ITEMS),
        "bot_username": request.app["bot_username"],
    }

    g = db.active_game(tg)
    if g:
        was_active = g["status"] == "active"
        g = await bot_turn(g)
        g = check_move_timeout(g)
        if g["status"] == "active" and bot_color(g) is None:
            g = check_presence(g, tg)
        if was_active and g["status"] == "finished":
            out["notice"] = result_notice(g, tg, g["reason"])
        if g["status"] == "active":
            out["game"] = game_view(g, tg)
            return web.json_response(out)

    if REMATCH_DECLINED.pop(tg, None):
        out["notice"] = {"kind": "rematch_declined"}
    pending = pending_rematch_for(tg)
    if pending:
        gid, r = pending
        out["rematch_request"] = {
            "game_id": gid,
            "nick": db.get_user(r["from"])["nick"],
            "expires_in": max(0, round(r["until"] - now(), 1)),
        }

    q = db.get_queue(tg)
    if q:
        if now() - q["joined_at"] > SEARCH_TIMEOUT:
            db.leave_queue(tg)
            out["notice"] = {"kind": "no_opponent"}
        else:
            started = try_match(tg, q["stake"])
            if started:
                out["game"] = game_view(started, tg)
                return web.json_response(out)
            out["search"] = {"stake": q["stake"], "since": q["joined_at"]}
    return web.json_response(out)


async def register(request):
    tg = request["tg"]["id"]
    if db.get_user(tg):
        return err("Siz allaqachon ro'yxatdan o'tgansiz", 409)
    try:
        body = await request.json()
        first = str(body["first_name"]).strip()
        last = str(body["last_name"]).strip()
        nick = str(body["nick"]).strip()
        region = str(body["region"])
        district = str(body["district"]).strip()
        birth = date.fromisoformat(str(body["birth_date"]))
        lang = str(body.get("lang", "uz"))
    except (KeyError, TypeError, ValueError):
        return err("Ma'lumotlar noto'g'ri", 400)

    if not first or not last or len(first) > 40 or len(last) > 40:
        return err("Ism va familiya kiritilishi kerak", 400)
    if not NICK_RE.match(nick):
        return err("Nik 3-16 belgi: harf, raqam yoki _", 400)
    if db.nick_taken(nick):
        return err("Bu nik band", 409)
    if region not in REGIONS:
        return err("Viloyatni tanlang", 400)
    if not district or len(district) > 60:
        return err("Tumanni kiriting", 400)
    if age_from(birth) < 18:
        return err("Ro'yxatdan o'tish uchun 18 yosh kerak", 403)
    if lang not in LANGS:
        lang = "uz"

    db.create_user(tg, first, last, nick, region, district, birth.isoformat(), lang, now(), REGISTER_BONUS)

    inviter = db.pop_pending_referral(tg)
    if inviter and inviter != tg and db.get_user(inviter):
        db.add_olmos(inviter, REFERRAL_BONUS)
    return web.json_response({"ok": True})


async def daily(request):
    tg = request["tg"]["id"]
    if not db.get_user(tg):
        return err("Avval ro'yxatdan o'ting", 403)
    if not db.claim_daily(tg, today_str(), DAILY_BONUS):
        return err("Kunlik bonus allaqachon olingan", 409)
    return web.json_response({"ok": True})


# ---- matchmaking and games -----------------------------------------------

async def join_queue(request):
    tg = request["tg"]["id"]
    u = db.get_user(tg)
    if not u:
        return err("Avval ro'yxatdan o'ting", 403)
    try:
        stake = int((await request.json())["stake"])
    except (KeyError, TypeError, ValueError):
        return err("Stavka noto'g'ri", 400)
    if stake not in STAKE_LOCK:
        return err("Stavka noto'g'ri", 400)
    if db.active_game(tg):
        return err("Sizda faol o'yin bor", 409)
    if u["diamonds"] < max(stake, STAKE_LOCK[stake]):
        return err(f"Minimal olmos {STAKE_LOCK[stake]} ta bo'lishi kerak", 403)
    db.join_queue(tg, stake, now())
    try_match(tg, stake)
    return web.json_response({"ok": True})


async def start_bot_game(request):
    tg = request["tg"]["id"]
    u = db.get_user(tg)
    if not u:
        return err("Avval ro'yxatdan o'ting", 403)
    try:
        level = (await request.json())["level"]
    except (KeyError, TypeError, ValueError):
        return err("Daraja noto'g'ri", 400)
    if level not in botai.LEVELS:
        return err("Daraja noto'g'ri", 400)
    if db.active_game(tg):
        return err("Sizda faol o'yin bor", 409)
    db.leave_queue(tg)
    bot_id = botai.LEVELS[level]["id"]
    my_color = random.choice([game.WHITE, game.BLACK])
    white, black = (tg, bot_id) if my_color == game.WHITE else (bot_id, tg)
    db.create_game(white, black, 0, game.initial_board(), game.WHITE, now())
    return web.json_response({"ok": True})


async def leave_queue(request):
    db.leave_queue(request["tg"]["id"])
    return web.json_response({"ok": True})


async def move(request):
    tg = request["tg"]["id"]
    g = db.active_game(tg)
    if not g:
        return err("O'yin topilmadi", 404)
    g = check_move_timeout(g)
    if g["status"] != "active":
        return web.json_response({"ok": True, "notice": result_notice(g, tg, g["reason"])})

    my = color_of(g, tg)
    if g["to_move"] != my:
        return err("Hozir sizning navbatingiz emas", 409)
    try:
        body = await request.json()
        origin = tuple(body["from"])
        path = [tuple(p) for p in body["path"]]
    except (KeyError, TypeError, ValueError):
        return err("Noto'g'ri so'rov", 400)

    board = json.loads(g["board"])
    m = game.find_move(board, my, origin, path)
    if m is None:
        return err("Bunday yurish mumkin emas", 400)

    new_board = game.apply_move(board, m)
    quiet = 0 if m["captured"] else g["quiet_plies"] + 1
    next_player = game.opponent(my)

    if quiet >= QUIET_LIMIT:
        g = settle(g, None, "quiet_plies")
        return web.json_response({"ok": True, "notice": result_notice(g, tg, "quiet_plies")})

    winner = game.outcome(new_board, next_player)
    if winner:
        g = settle(g, winner, "no_moves")
        return web.json_response({"ok": True, "notice": result_notice(g, tg, "no_moves")})

    db.save_game(g["id"], new_board, next_player, quiet, now())
    return web.json_response({"ok": True})


async def resign(request):
    tg = request["tg"]["id"]
    g = db.active_game(tg)
    if not g:
        return err("O'yin topilmadi", 404)
    g = check_move_timeout(g)
    if g["status"] != "active":
        return web.json_response({"ok": True, "notice": result_notice(g, tg, g["reason"])})
    g = settle(g, game.opponent(color_of(g, tg)), "resign")
    return web.json_response({"ok": True, "notice": result_notice(g, tg, "resign")})


def pending_rematch_for(tg_id):
    """Active rematch request addressed to tg_id, or None. Drops expired requests."""
    for gid, r in list(REMATCH.items()):
        if now() > r["until"]:
            REMATCH.pop(gid, None)
            continue
        if r["to"] == tg_id:
            return gid, r
    return None


def _start_game(white_id, black_id, stake):
    return db.create_game(white_id, black_id, stake, game.initial_board(), game.WHITE, now())


async def rematch(request):
    tg = request["tg"]["id"]
    try:
        gid = int((await request.json())["game_id"])
    except (KeyError, TypeError, ValueError):
        return err("Noto'g'ri so'rov", 400)
    g = db.get_game(gid)
    if not g or g["status"] != "finished" or tg not in (g["white"], g["black"]):
        return err("O'yin topilmadi", 404)
    if db.active_game(tg):
        return err("Sizda faol o'yin bor", 409)
    opp = g["black"] if tg == g["white"] else g["white"]

    if bot_color(g) is not None:
        my_color = random.choice([game.WHITE, game.BLACK])
        white, black = (tg, opp) if my_color == game.WHITE else (opp, tg)
        _start_game(white, black, 0)
        return web.json_response({"ok": True, "started": True})

    if db.active_game(opp):
        return err("Raqib hozir boshqa o'yinda", 409)
    if opp in db.blocked_either_way(tg):
        return err("Bu o'yinchiga revanch yuborib bo'lmaydi", 403)
    stake = g["stake"]
    if db.get_user(tg)["diamonds"] < stake or db.get_user(opp)["diamonds"] < stake:
        return err("Olmos yetarli emas", 403)
    REMATCH[gid] = {"from": tg, "to": opp, "until": now() + REMATCH_WINDOW, "stake": stake}
    return web.json_response({"ok": True, "started": False})


async def rematch_accept(request):
    tg = request["tg"]["id"]
    try:
        gid = int((await request.json())["game_id"])
    except (KeyError, TypeError, ValueError):
        return err("Noto'g'ri so'rov", 400)
    r = REMATCH.get(gid)
    if not r or r["to"] != tg or now() > r["until"]:
        REMATCH.pop(gid, None)
        return err("Revanch muddati tugagan", 410)
    if db.active_game(tg) or db.active_game(r["from"]):
        REMATCH.pop(gid, None)
        return err("Faol o'yin bor, revanch bekor qilindi", 409)
    stake = r["stake"]
    if db.get_user(tg)["diamonds"] < stake or db.get_user(r["from"])["diamonds"] < stake:
        REMATCH.pop(gid, None)
        return err("Olmos yetarli emas", 403)
    REMATCH.pop(gid, None)
    db.add_olmos(tg, -stake)
    db.add_olmos(r["from"], -stake)
    white, black = (tg, r["from"]) if random.random() < 0.5 else (r["from"], tg)
    _start_game(white, black, stake)
    return web.json_response({"ok": True})


async def rematch_decline(request):
    tg = request["tg"]["id"]
    try:
        gid = int((await request.json())["game_id"])
    except (KeyError, TypeError, ValueError):
        return err("Noto'g'ri so'rov", 400)
    r = REMATCH.get(gid)
    if r and r["to"] == tg:
        REMATCH.pop(gid, None)
        REMATCH_DECLINED[r["from"]] = True
    return web.json_response({"ok": True})


async def leaderboard(request):
    tg = request["tg"]["id"]
    top = []
    for r in db.leaderboard(100):
        r["photo"] = photo_of(r)
        r.pop("avatar_path", None)
        top.append(r)
    return web.json_response({"top": top, "my_rank": db.rank(tg), "my_tg_id": tg})


# ---- settings, avatar, shop ----------------------------------------------

async def settings(request):
    tg = request["tg"]["id"]
    u = db.get_user(tg)
    if not u:
        return err("Avval ro'yxatdan o'ting", 403)
    try:
        body = await request.json()
    except ValueError:
        return err("Noto'g'ri so'rov", 400)
    changes = {}
    if body.get("lang") in LANGS:
        changes["lang"] = body["lang"]
    if body.get("theme") in THEMES:
        changes["theme"] = body["theme"]
    if "sound" in body:
        changes["sound"] = 1 if body["sound"] else 0
    if "private" in body:
        wants_private = bool(body["private"])
        if wants_private and "profile:private" not in db.owned_items(tg):
            return err("Yopiq profil uchun avval 500 olmosga sotib oling", 403)
        changes["private"] = 1 if wants_private else 0
    db.update_user(tg, **changes)
    return web.json_response({"ok": True})


async def set_avatar(request):
    tg = request["tg"]["id"]
    if not db.get_user(tg):
        return err("Avval ro'yxatdan o'ting", 403)
    try:
        idx = int((await request.json())["avatar"])
    except (KeyError, TypeError, ValueError):
        return err("Noto'g'ri avatar", 400)
    if not 0 <= idx < len(shop.AVATARS):
        return err("Noto'g'ri avatar", 400)
    db.update_user(tg, avatar=idx)
    return web.json_response({"ok": True})


async def upload_avatar(request):
    tg = request["tg"]["id"]
    u = db.get_user(tg)
    if not u:
        return err("Avval ro'yxatdan o'ting", 403)
    reader = await request.multipart()
    saved = None
    async for part in reader:
        if part.name != "file":
            continue
        mime = part.headers.get("Content-Type", "")
        if not mime.startswith("image/"):
            return err("Faqat rasm yuklash mumkin", 400)
        os.makedirs(AVATAR_DIR, exist_ok=True)
        ext = mimetypes.guess_extension(mime) or ".img"
        path = os.path.join(AVATAR_DIR, uuid.uuid4().hex + ext)
        size = 0
        with open(path, "wb") as f:
            while True:
                chunk = await part.read_chunk()
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_AVATAR:
                    f.close()
                    os.remove(path)
                    return err("Rasm juda katta (5 MB gacha)", 413)
                f.write(chunk)
        saved = path
    if not saved:
        return err("Fayl yuborilmadi", 400)
    old = u["avatar_path"]
    db.update_user(tg, avatar_path=saved)
    if old and os.path.exists(old):
        os.remove(old)
    return web.json_response({"ok": True})


async def delete_avatar(request):
    tg = request["tg"]["id"]
    u = db.get_user(tg)
    if not u:
        return err("Avval ro'yxatdan o'ting", 403)
    if u["avatar_path"] and os.path.exists(u["avatar_path"]):
        os.remove(u["avatar_path"])
    db.update_user(tg, avatar_path=None)
    return web.json_response({"ok": True})


async def get_avatar(request):
    if not db.get_user(request["tg"]["id"]):
        return err("Avval ro'yxatdan o'ting", 403)
    u = db.get_user(int(request.match_info["tg_id"]))
    if not u or not photo_of(u):
        return err("Rasm topilmadi", 404)
    return web.FileResponse(u["avatar_path"], headers={"Cache-Control": "private, max-age=3600"})


async def shop_catalog(request):
    tg = request["tg"]["id"]
    u = db.get_user(tg)
    if not u:
        return err("Avval ro'yxatdan o'ting", 403)
    owned = db.owned_items(tg) | shop.FREE_ITEMS
    groups = {}
    for group, items in shop.CATALOG.items():
        groups[group] = [
            {**item,
             "owned": item["id"] in owned,
             "equipped": _is_equipped(u, item),
             "locked_elo": u["elo"] < item["min_elo"]}
            for item in items
        ]
    return web.json_response({
        "diamonds": u["diamonds"], "elo": u["elo"], "groups": groups,
        "avatars": shop.AVATARS, "avatar": u["avatar"],
        "premium_elo": shop.PREMIUM_ELO,
    })


def _is_equipped(u, item):
    kind = item["id"].split(":")[0]
    column = shop.EQUIP_COLUMN.get(kind)
    return bool(column and u[column] == item["index"])


async def shop_buy(request):
    tg = request["tg"]["id"]
    u = db.get_user(tg)
    if not u:
        return err("Avval ro'yxatdan o'ting", 403)
    try:
        item_id = str((await request.json())["id"])
    except (KeyError, TypeError, ValueError):
        return err("Noto'g'ri so'rov", 400)
    item = shop.BY_ID.get(item_id)
    if not item:
        return err("Bunday mahsulot yo'q", 404)
    owned = db.owned_items(tg) | shop.FREE_ITEMS
    if item_id in owned:
        return err("Bu mahsulot allaqachon sizda", 409)
    if u["elo"] < item["min_elo"]:
        return err(f"Bu mahsulot uchun {item['min_elo']} ELO kerak", 403)
    if u["diamonds"] < item["price"]:
        return err("Olmos yetarli emas", 403)
    db.add_olmos(tg, -item["price"])
    db.add_owned(tg, item_id)
    return web.json_response({"ok": True})


async def shop_equip(request):
    tg = request["tg"]["id"]
    u = db.get_user(tg)
    if not u:
        return err("Avval ro'yxatdan o'ting", 403)
    try:
        item_id = str((await request.json())["id"])
    except (KeyError, TypeError, ValueError):
        return err("Noto'g'ri so'rov", 400)
    item = shop.BY_ID.get(item_id)
    kind = item_id.split(":")[0] if item else None
    column = shop.EQUIP_COLUMN.get(kind)
    if not item or not column:
        return err("Bu mahsulotni kiydirib bo'lmaydi", 400)
    owned = db.owned_items(tg) | shop.FREE_ITEMS
    if item_id not in owned:
        return err("Avval sotib oling", 403)
    if u["elo"] < item["min_elo"]:
        return err(f"Bu mahsulot uchun {item['min_elo']} ELO kerak", 403)
    db.update_user(tg, **{column: item["index"]})
    return web.json_response({"ok": True})


# ---- friends, blocks, profiles -------------------------------------------

async def friends(request):
    tg = request["tg"]["id"]
    if not db.get_user(tg):
        return err("Avval ro'yxatdan o'ting", 403)
    friend_rows = db.relations_of(tg, "friend")
    items = []
    for f in friend_rows:
        last = db.last_message(tg, f["tg_id"])
        items.append({
            **short_user(f),
            "unread": db.unread_from(tg, f["tg_id"]),
            "last": {"kind": last["kind"], "body": last["body"], "from_me": last["from_id"] == tg,
                     "created_at": last["created_at"]} if last else None,
        })
    items.sort(key=lambda x: (x["last"]["created_at"] if x["last"] else 0), reverse=True)
    incoming = [short_user(u) for u in db.relations_of(tg, "in")]
    outgoing = [short_user(u) for u in db.relations_of(tg, "out")]
    return web.json_response({"friends": items, "incoming": incoming, "outgoing": outgoing})


async def friend_request(request):
    tg = request["tg"]["id"]
    if not db.get_user(tg):
        return err("Avval ro'yxatdan o'ting", 403)
    try:
        target = int((await request.json())["tg_id"])
    except (KeyError, TypeError, ValueError):
        return err("Telegram ID noto'g'ri", 400)
    if target == tg:
        return err("O'zingizga so'rov yuborib bo'lmaydi", 400)
    other = db.get_user(target)
    if not other:
        return err("Bunday ID topilmadi", 404)
    if target in db.blocked_either_way(tg):
        return err("Bu foydalanuvchi bilan aloqa yo'q", 403)
    state_ = db.rel(tg, target)
    if state_ == "friend":
        return err("Siz allaqachon do'stsiz", 409)
    if state_ == "out":
        return err("So'rov allaqachon yuborilgan", 409)
    if state_ == "in":
        return err("Bu odam sizga so'rov yuborgan. Qabul qiling", 409)
    ts = now()
    db.set_rel(tg, target, "out", ts)
    db.set_rel(target, tg, "in", ts)
    me = db.get_user(tg)
    await notify(request, target, f"👋 {me['nick']} sizga do'stlik so'rovi yubordi.")
    return web.json_response({"ok": True})


async def friend_accept(request):
    tg = request["tg"]["id"]
    try:
        target = int((await request.json())["tg_id"])
    except (KeyError, TypeError, ValueError):
        return err("Noto'g'ri so'rov", 400)
    if db.rel(tg, target) != "in":
        return err("Bunday so'rov yo'q", 404)
    ts = now()
    db.set_rel(tg, target, "friend", ts)
    db.set_rel(target, tg, "friend", ts)
    me = db.get_user(tg)
    await notify(request, target, f"✅ {me['nick']} so'rovingizni qabul qildi.")
    return web.json_response({"ok": True})


async def friend_reject(request):
    tg = request["tg"]["id"]
    try:
        target = int((await request.json())["tg_id"])
    except (KeyError, TypeError, ValueError):
        return err("Noto'g'ri so'rov", 400)
    if db.rel(tg, target) != "in":
        return err("Bunday so'rov yo'q", 404)
    db.del_rel(tg, target)
    db.del_rel(target, tg)
    me = db.get_user(tg)
    await notify(request, target, f"❌ {me['nick']} so'rovingizni rad etdi.")
    return web.json_response({"ok": True})


async def friend_remove(request):
    tg = request["tg"]["id"]
    try:
        target = int((await request.json())["tg_id"])
    except (KeyError, TypeError, ValueError):
        return err("Noto'g'ri so'rov", 400)
    if db.rel(tg, target) in ("friend", "out", "in"):
        db.del_rel(tg, target)
        db.del_rel(target, tg)
    return web.json_response({"ok": True})


async def block(request):
    tg = request["tg"]["id"]
    try:
        target = int((await request.json())["tg_id"])
    except (KeyError, TypeError, ValueError):
        return err("Noto'g'ri so'rov", 400)
    if target == tg or not db.get_user(target):
        return err("Foydalanuvchi topilmadi", 404)
    db.del_rel(tg, target)
    db.del_rel(target, tg)
    db.set_rel(tg, target, "blocked", now())
    return web.json_response({"ok": True})


async def unblock(request):
    tg = request["tg"]["id"]
    try:
        target = int((await request.json())["tg_id"])
    except (KeyError, TypeError, ValueError):
        return err("Noto'g'ri so'rov", 400)
    if db.rel(tg, target) == "blocked":
        db.del_rel(tg, target)
    return web.json_response({"ok": True})


async def profile(request):
    tg = request["tg"]["id"]
    me = db.get_user(tg)
    if not me:
        return err("Avval ro'yxatdan o'ting", 403)
    target_id = int(request.match_info["tg_id"])
    u = db.get_user(target_id)
    if not u:
        return err("Foydalanuvchi topilmadi", 404)
    if target_id != tg and db.rel(target_id, tg) == "blocked":
        return err("Foydalanuvchi topilmadi", 404)

    relation = "self" if target_id == tg else (db.rel(tg, target_id) or "none")
    is_private = bool(u["private"]) and target_id != tg
    out = {
        "tg_id": target_id, "nick": u["nick"], "avatar": u["avatar"], "photo": photo_of(u), "frame": u["equipped_frame"],
        "elo": u["elo"], "diamonds": u["diamonds"], "private": bool(u["private"]),
        "relation": relation, "online": now() - u["last_seen"] <= ONLINE_WINDOW,
        "last_seen": u["last_seen"],
    }
    if not is_private:
        games_ = db.finished_games(target_id, 20)
        wins = draws = losses = 0
        history = []
        for g in games_:
            color = color_of(g, target_id)
            if g["result"] == "draw":
                draws += 1
                outcome = "draw"
            elif g["result"] == color:
                wins += 1
                outcome = "win"
            else:
                losses += 1
                outcome = "loss"
            history.append({"id": g["id"], "outcome": outcome, "stake": g["stake"], "reason": g["reason"]})
        total = wins + draws + losses
        pct = lambda n: round(100 * n / total) if total else 0
        out.update({
            "age": age_from(date.fromisoformat(u["birth_date"])),
            "region": u["region"],
            "stats": {"wins": pct(wins), "draws": pct(draws), "losses": pct(losses), "games": total},
            "history": history,
            "friends": [short_user(f) for f in db.relations_of(target_id, "friend")],
        })
    return web.json_response(out)


# ---- chat ----------------------------------------------------------------

def _are_friends(a, b):
    return db.rel(a, b) == "friend"


def _can_chat(tg_id, other):
    """Friends may chat; so may two players in a live game with each other (text only, see chat_send_media)."""
    if _are_friends(tg_id, other):
        return True
    if other <= 0:
        return False
    g = db.active_game(tg_id)
    return bool(g) and g["status"] == "active" and other in (g["white"], g["black"]) and bot_color(g) is None


async def chats(request):
    tg = request["tg"]["id"]
    if not db.get_user(tg):
        return err("Avval ro'yxatdan o'ting", 403)
    return await friends(request)


async def chat_history(request):
    tg = request["tg"]["id"]
    other = int(request.match_info["tg_id"])
    if not _can_chat(tg, other):
        return err("Faqat do'stlar bilan yozishish mumkin", 403)
    db.mark_read(tg, other, now())
    msgs = db.conversation(tg, other, 200)
    return web.json_response({"messages": [
        {"id": m["id"], "from_me": m["from_id"] == tg, "kind": m["kind"], "body": m["body"],
         "created_at": m["created_at"], "read": m["read_at"] is not None}
        for m in msgs
    ], "friend": short_user(db.get_user(other))})


async def chat_send_text(request):
    tg = request["tg"]["id"]
    other = int(request.match_info["tg_id"])
    if not _can_chat(tg, other):
        return err("Faqat do'stlar bilan yozishish mumkin", 403)
    try:
        text = str((await request.json())["body"]).strip()
    except (KeyError, TypeError, ValueError):
        return err("Xabar bo'sh", 400)
    if not text or len(text) > 1000:
        return err("Xabar 1-1000 belgi bo'lishi kerak", 400)
    db.add_message(tg, other, "text", text, None, None, now())
    return web.json_response({"ok": True})


async def chat_send_media(request):
    tg = request["tg"]["id"]
    other = int(request.match_info["tg_id"])
    if not _are_friends(tg, other):
        return err("Faqat do'stlar bilan yozishish mumkin", 403)
    reader = await request.multipart()
    kind = None
    mime = None
    saved = None
    async for part in reader:
        if part.name == "kind":
            kind = (await part.text()).strip()
        elif part.name == "file":
            mime = part.headers.get("Content-Type", "application/octet-stream")
            if kind not in MEDIA_KINDS or not mime.startswith(MEDIA_KINDS[kind]):
                return err("Fayl turi mos emas", 400)
            os.makedirs(UPLOAD_DIR, exist_ok=True)
            name = uuid.uuid4().hex
            path = os.path.join(UPLOAD_DIR, name)
            size = 0
            with open(path, "wb") as f:
                while True:
                    chunk = await part.read_chunk()
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > MAX_UPLOAD:
                        f.close()
                        os.remove(path)
                        return err("Fayl juda katta (20 MB gacha)", 413)
                    f.write(chunk)
            saved = path
    if not saved or kind not in MEDIA_KINDS:
        return err("Fayl yuborilmadi", 400)
    db.add_message(tg, other, kind, None, saved, mime, now())
    return web.json_response({"ok": True})


async def media(request):
    tg = request["tg"]["id"]
    msg = db.get_message(int(request.match_info["msg_id"]))
    if not msg or tg not in (msg["from_id"], msg["to_id"]) or not msg["file_path"]:
        return err("Fayl topilmadi", 404)
    return web.FileResponse(msg["file_path"], headers={"Content-Type": msg["mime"] or "application/octet-stream"})


# ---- app -----------------------------------------------------------------

async def index(request):
    return web.FileResponse(INDEX_PATH)


def make_app(bot_token, bot=None, bot_username=""):
    db.init_db()
    db.ensure_bots([(v["id"], v["nick"], v["elo"]) for v in botai.LEVELS.values()])
    app = web.Application(middlewares=[auth_middleware], client_max_size=MAX_UPLOAD + 1024 * 1024)
    app["bot_token"] = bot_token
    app["bot"] = bot
    app["bot_username"] = bot_username
    r = app.router
    r.add_get("/", index)
    r.add_get("/api/state", get_state)
    r.add_post("/api/register", register)
    r.add_post("/api/daily", daily)
    r.add_post("/api/queue", join_queue)
    r.add_post("/api/bot", start_bot_game)
    r.add_delete("/api/queue", leave_queue)
    r.add_post("/api/move", move)
    r.add_post("/api/resign", resign)
    r.add_post("/api/rematch", rematch)
    r.add_post("/api/rematch/accept", rematch_accept)
    r.add_post("/api/rematch/decline", rematch_decline)
    r.add_get("/api/leaderboard", leaderboard)
    r.add_patch("/api/settings", settings)
    r.add_post("/api/avatar", set_avatar)
    r.add_post("/api/avatar/photo", upload_avatar)
    r.add_delete("/api/avatar/photo", delete_avatar)
    r.add_get("/api/avatar/{tg_id}", get_avatar)
    r.add_get("/api/shop", shop_catalog)
    r.add_post("/api/shop/buy", shop_buy)
    r.add_post("/api/shop/equip", shop_equip)
    r.add_get("/api/friends", friends)
    r.add_post("/api/friends/request", friend_request)
    r.add_post("/api/friends/accept", friend_accept)
    r.add_post("/api/friends/reject", friend_reject)
    r.add_post("/api/friends/remove", friend_remove)
    r.add_post("/api/block", block)
    r.add_post("/api/unblock", unblock)
    r.add_get("/api/profile/{tg_id}", profile)
    r.add_get("/api/chats", chats)
    r.add_get("/api/chat/{tg_id}", chat_history)
    r.add_post("/api/chat/{tg_id}/text", chat_send_text)
    r.add_post("/api/chat/{tg_id}/media", chat_send_media)
    r.add_get("/api/media/{msg_id}", media)
    return app
