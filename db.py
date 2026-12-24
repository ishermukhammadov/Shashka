"""SQLite storage: users, friends, chat, shop, matchmaking queue, games."""
import json
import os
import sqlite3

DB_PATH = os.environ.get("DB_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "shashka.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    tg_id INTEGER PRIMARY KEY,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    nick TEXT NOT NULL UNIQUE COLLATE NOCASE,
    region TEXT NOT NULL,
    district TEXT NOT NULL,
    birth_date TEXT NOT NULL,
    lang TEXT NOT NULL DEFAULT 'uz',
    theme TEXT NOT NULL DEFAULT 'day',
    sound INTEGER NOT NULL DEFAULT 1,
    private INTEGER NOT NULL DEFAULT 0,
    elo INTEGER NOT NULL DEFAULT 1200,
    diamonds INTEGER NOT NULL DEFAULT 0,
    last_bonus_date TEXT,
    avatar INTEGER NOT NULL DEFAULT 0,
    equipped_frame INTEGER NOT NULL DEFAULT 0,
    equipped_board INTEGER NOT NULL DEFAULT 1,
    equipped_piece INTEGER NOT NULL DEFAULT 1,
    last_seen REAL NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS pending_referrals (
    invited_id INTEGER PRIMARY KEY,
    inviter_id INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS relations (
    user_id INTEGER NOT NULL,
    other_id INTEGER NOT NULL,
    status TEXT NOT NULL,            -- out | in | friend | blocked
    created_at REAL NOT NULL,
    PRIMARY KEY (user_id, other_id)
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_id INTEGER NOT NULL,
    to_id INTEGER NOT NULL,
    kind TEXT NOT NULL,              -- text | photo | voice | video
    body TEXT,
    file_path TEXT,
    mime TEXT,
    created_at REAL NOT NULL,
    read_at REAL
);
CREATE TABLE IF NOT EXISTS owned (
    tg_id INTEGER NOT NULL,
    item_id TEXT NOT NULL,
    PRIMARY KEY (tg_id, item_id)
);
CREATE TABLE IF NOT EXISTS queue (
    tg_id INTEGER PRIMARY KEY,
    stake INTEGER NOT NULL,
    joined_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS games (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    white INTEGER NOT NULL,
    black INTEGER NOT NULL,
    stake INTEGER NOT NULL,
    board TEXT NOT NULL,
    to_move TEXT NOT NULL,
    quiet_plies INTEGER NOT NULL DEFAULT 0,
    last_move_at REAL NOT NULL,
    seen_white REAL NOT NULL DEFAULT 0,
    seen_black REAL NOT NULL DEFAULT 0,
    offline_color TEXT,
    offline_since REAL,
    status TEXT NOT NULL DEFAULT 'active',
    result TEXT,
    reason TEXT,
    elo_white INTEGER,
    elo_black INTEGER
);
"""

_conn = None


def conn():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)
        cols = [r[1] for r in _conn.execute("PRAGMA table_info(users)").fetchall()]
        if "avatar_path" not in cols:
            _conn.execute("ALTER TABLE users ADD COLUMN avatar_path TEXT")
            _conn.commit()
    return _conn


def init_db():
    conn()


def _one(sql, args=()):
    row = conn().execute(sql, args).fetchone()
    return dict(row) if row else None


def _all(sql, args=()):
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def _write(sql, args=()):
    cur = conn().execute(sql, args)
    conn().commit()
    return cur


# ---- users ---------------------------------------------------------------

def ensure_bots(bots):
    """Botlarni foydalanuvchi jadvaliga qo'shadi (bor bo'lsa tegmaydi). bots: (tg_id, nick, elo)."""
    for tg_id, nick, elo in bots:
        _write(
            "INSERT OR IGNORE INTO users (tg_id, first_name, last_name, nick, region, district, "
            "birth_date, lang, diamonds, elo, last_seen, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (tg_id, "Bot", "", nick, "Bot", "Bot", "", "uz", 0, elo, 0, 0),
        )


def get_user(tg_id):
    return _one("SELECT * FROM users WHERE tg_id = ?", (tg_id,))


def nick_taken(nick):
    return _one("SELECT 1 FROM users WHERE nick = ?", (nick,)) is not None


def create_user(tg_id, first, last, nick, region, district, birth, lang, now, diamonds):
    _write(
        "INSERT INTO users (tg_id, first_name, last_name, nick, region, district, birth_date, "
        "lang, theme, diamonds, last_seen, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (tg_id, first, last, nick, region, district, birth, lang, "day", diamonds, now, now),
    )


def update_user(tg_id, **fields):
    allowed = {"lang", "theme", "sound", "private", "avatar", "equipped_frame",
               "equipped_board", "equipped_piece", "last_seen", "avatar_path"}
    items = [(k, v) for k, v in fields.items() if k in allowed]
    if not items:
        return
    sets = ", ".join(f"{k} = ?" for k, _ in items)
    _write(f"UPDATE users SET {sets} WHERE tg_id = ?", [v for _, v in items] + [tg_id])


def add_olmos(tg_id, amount):
    _write("UPDATE users SET diamonds = diamonds + ? WHERE tg_id = ?", (amount, tg_id))


def claim_daily(tg_id, today, amount):
    cur = _write(
        "UPDATE users SET diamonds = diamonds + ?, last_bonus_date = ? "
        "WHERE tg_id = ? AND (last_bonus_date IS NULL OR last_bonus_date <> ?)",
        (amount, today, tg_id, today),
    )
    return cur.rowcount == 1


def set_elo(tg_id, elo):
    _write("UPDATE users SET elo = ? WHERE tg_id = ?", (elo, tg_id))


def rank(tg_id):
    return _one(
        "SELECT COUNT(*) + 1 AS r FROM users WHERE diamonds > "
        "(SELECT diamonds FROM users WHERE tg_id = ?)",
        (tg_id,),
    )["r"]


def leaderboard(limit=100):
    return _all(
        "SELECT tg_id, first_name, last_name, nick, diamonds, avatar, equipped_frame, avatar_path FROM users "
        "WHERE tg_id > 0 ORDER BY diamonds DESC, tg_id LIMIT ?",
        (limit,),
    )


def stats(online_after, today_start):
    """Admin statistikasi. Real foydalanuvchilar (tg_id > 0) bo'yicha."""
    users = _one("SELECT COUNT(*) AS n FROM users WHERE tg_id > 0")["n"]
    online = _one("SELECT COUNT(*) AS n FROM users WHERE tg_id > 0 AND last_seen >= ?", (online_after,))["n"]
    new_today = _one("SELECT COUNT(*) AS n FROM users WHERE tg_id > 0 AND created_at >= ?", (today_start,))["n"]
    active_today = _one("SELECT COUNT(*) AS n FROM users WHERE tg_id > 0 AND last_seen >= ?", (today_start,))["n"]
    queued = _one("SELECT COUNT(*) AS n FROM queue")["n"]
    # Faol o'yinlar: faqat real odamlar o'rtasidagi (bot o'yinlari hisobga olinmaydi)
    live = _all("SELECT white, black FROM games WHERE status = 'active' AND white > 0 AND black > 0")
    players = sum((g["white"] > 0) + (g["black"] > 0) for g in live)
    return {"users": users, "online": online, "playing": players, "games": len(live),
            "queued": queued, "new_today": new_today, "active_today": active_today}


def all_user_ids():
    """Barcha haqiqiy foydalanuvchilarning tg_id si (botlar, manfiy ID, kiradi emas)."""
    return [r["tg_id"] for r in _all("SELECT tg_id FROM users WHERE tg_id > 0")]


def user_by_tg(tg_id):
    return get_user(tg_id)


# ---- referrals -----------------------------------------------------------

def save_pending_referral(invited_id, inviter_id):
    _write("INSERT OR IGNORE INTO pending_referrals (invited_id, inviter_id) VALUES (?, ?)",
           (invited_id, inviter_id))


def pop_pending_referral(invited_id):
    row = _one("SELECT inviter_id FROM pending_referrals WHERE invited_id = ?", (invited_id,))
    if not row:
        return None
    _write("DELETE FROM pending_referrals WHERE invited_id = ?", (invited_id,))
    return row["inviter_id"]


# ---- relations (friends, requests, blocks) -------------------------------

def rel(a, b):
    row = _one("SELECT status FROM relations WHERE user_id = ? AND other_id = ?", (a, b))
    return row["status"] if row else None


def set_rel(a, b, status, now):
    _write("INSERT OR REPLACE INTO relations (user_id, other_id, status, created_at) VALUES (?,?,?,?)",
           (a, b, status, now))


def del_rel(a, b):
    _write("DELETE FROM relations WHERE user_id = ? AND other_id = ?", (a, b))


def relations_of(tg_id, status):
    return _all(
        "SELECT u.* FROM relations r JOIN users u ON u.tg_id = r.other_id "
        "WHERE r.user_id = ? AND r.status = ?",
        (tg_id, status),
    )


def blocked_either_way(tg_id):
    """Ids this user blocked, or who blocked this user."""
    rows = _all(
        "SELECT other_id AS id FROM relations WHERE user_id = ? AND status = 'blocked' "
        "UNION SELECT user_id AS id FROM relations WHERE other_id = ? AND status = 'blocked'",
        (tg_id, tg_id),
    )
    return {r["id"] for r in rows}


# ---- chat ----------------------------------------------------------------

def add_message(from_id, to_id, kind, body, file_path, mime, now):
    cur = _write(
        "INSERT INTO messages (from_id, to_id, kind, body, file_path, mime, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (from_id, to_id, kind, body, file_path, mime, now),
    )
    return cur.lastrowid


def get_message(msg_id):
    return _one("SELECT * FROM messages WHERE id = ?", (msg_id,))


def conversation(a, b, limit=100):
    return _all(
        "SELECT * FROM (SELECT * FROM messages WHERE (from_id = ? AND to_id = ?) OR (from_id = ? AND to_id = ?) "
        "ORDER BY id DESC LIMIT ?) ORDER BY id",
        (a, b, b, a, limit),
    )


def last_message(a, b):
    return _one(
        "SELECT * FROM messages WHERE (from_id = ? AND to_id = ?) OR (from_id = ? AND to_id = ?) "
        "ORDER BY id DESC LIMIT 1",
        (a, b, b, a),
    )


def mark_read(reader, sender, now):
    _write("UPDATE messages SET read_at = ? WHERE from_id = ? AND to_id = ? AND read_at IS NULL",
           (now, sender, reader))


def unread_from(reader, sender):
    return _one("SELECT COUNT(*) AS n FROM messages WHERE from_id = ? AND to_id = ? AND read_at IS NULL",
                (sender, reader))["n"]


def unread_total(reader):
    return _one("SELECT COUNT(*) AS n FROM messages WHERE to_id = ? AND read_at IS NULL", (reader,))["n"]


# ---- shop ----------------------------------------------------------------

def owned_items(tg_id):
    return {r["item_id"] for r in _all("SELECT item_id FROM owned WHERE tg_id = ?", (tg_id,))}


def add_owned(tg_id, item_id):
    _write("INSERT OR IGNORE INTO owned (tg_id, item_id) VALUES (?, ?)", (tg_id, item_id))


# ---- matchmaking queue ---------------------------------------------------

def join_queue(tg_id, stake, now):
    _write("INSERT OR REPLACE INTO queue (tg_id, stake, joined_at) VALUES (?, ?, ?)", (tg_id, stake, now))


def leave_queue(tg_id):
    _write("DELETE FROM queue WHERE tg_id = ?", (tg_id,))


def get_queue(tg_id):
    return _one("SELECT * FROM queue WHERE tg_id = ?", (tg_id,))


def pop_opponent(stake, tg_id, skip_ids):
    rows = _all("SELECT tg_id FROM queue WHERE stake = ? AND tg_id <> ? ORDER BY joined_at",
                (stake, tg_id))
    for r in rows:
        if r["tg_id"] in skip_ids:
            continue
        _write("DELETE FROM queue WHERE tg_id = ?", (r["tg_id"],))
        return r["tg_id"]
    return None


# ---- games ---------------------------------------------------------------

def create_game(white, black, stake, board, to_move, now):
    cur = _write(
        "INSERT INTO games (white, black, stake, board, to_move, last_move_at, seen_white, seen_black) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (white, black, stake, json.dumps(board), to_move, now, now, now),
    )
    return cur.lastrowid


def get_game(game_id):
    return _one("SELECT * FROM games WHERE id = ?", (game_id,))


def active_game(tg_id):
    return _one(
        "SELECT * FROM games WHERE status = 'active' AND (white = ? OR black = ?) ORDER BY id DESC LIMIT 1",
        (tg_id, tg_id),
    )


def save_game(game_id, board, to_move, quiet_plies, last_move_at):
    _write(
        "UPDATE games SET board = ?, to_move = ?, quiet_plies = ?, last_move_at = ? WHERE id = ?",
        (json.dumps(board), to_move, quiet_plies, last_move_at, game_id),
    )


def set_presence(game_id, column, now):
    _write(f"UPDATE games SET {column} = ? WHERE id = ?", (now, game_id))


def set_offline(game_id, color, since):
    _write("UPDATE games SET offline_color = ?, offline_since = ? WHERE id = ?", (color, since, game_id))


def finish_game(game_id, result, reason, elo_white, elo_black):
    _write(
        "UPDATE games SET status = 'finished', result = ?, reason = ?, elo_white = ?, elo_black = ? WHERE id = ?",
        (result, reason, elo_white, elo_black, game_id),
    )


def finished_games(tg_id, limit=20):
    return _all(
        # Botga qarshi o'yinlar tarix va statistikaga kirmaydi (botlar ID si manfiy)
        "SELECT * FROM games WHERE status = 'finished' AND white > 0 AND black > 0 "
        "AND (white = ? OR black = ?) ORDER BY id DESC LIMIT ?",
        (tg_id, tg_id, limit),
    )
