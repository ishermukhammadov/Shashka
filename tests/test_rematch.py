import asyncio, hashlib, hmac, json, os, sys, tempfile, time
from urllib.parse import urlencode

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp()
os.chdir(REPO)

import server, db, game
from aiohttp.test_utils import TestClient, TestServer

TOKEN = "123456:TEST_TOKEN"

def init_data(uid, first="U"):
    pairs = {"auth_date": str(int(time.time())), "user": json.dumps({"id": uid, "first_name": first})}
    check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    pairs["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(pairs)

async def call(c, method, path, uid, body=None, expect=200):
    hdr = {"X-Init-Data": init_data(uid)}
    r = await c.request(method, path, json=body, headers=hdr)
    data = await r.json()
    assert r.status == expect, (method, path, r.status, data)
    return data

async def register(c, uid, nick):
    await call(c, "POST", "/api/register", uid, {
        "first_name": "F", "last_name": "L", "nick": nick, "region": "Toshkent shahri",
        "district": "Yunusobod", "birth_date": "1990-01-01", "lang": "uz"}, expect=200)

def finished_game(white, black, stake):
    gid = db.create_game(white, black, stake, game.initial_board(), game.WHITE, time.time())
    db.finish_game(gid, "w", "resign", 1200, 1200)
    return gid

async def main():
    app = server.make_app(TOKEN, bot=None, bot_username="testbot")
    async with TestClient(TestServer(app)) as c:
        A, B = 1001, 1002
        await register(c, A, "playera")
        await register(c, B, "playerb")
        db.add_olmos(A, 100); db.add_olmos(B, 100)

        # 1) human: request -> opponent sees it -> accept -> new game, stakes paid
        g1 = finished_game(A, B, 5)
        r = await call(c, "POST", "/api/rematch", A, {"game_id": g1})
        assert r["started"] is False
        st = await call(c, "GET", "/api/state", B)
        assert st["rematch_request"]["game_id"] == g1 and st["rematch_request"]["nick"] == "playera", st
        assert 0 < st["rematch_request"]["expires_in"] <= 15
        before_a, before_b = db.get_user(A)["diamonds"], db.get_user(B)["diamonds"]
        await call(c, "POST", "/api/rematch/accept", B, {"game_id": g1})
        assert db.get_user(A)["diamonds"] == before_a - 5 and db.get_user(B)["diamonds"] == before_b - 5, "stakes not paid"
        sa = await call(c, "GET", "/api/state", A)
        sb = await call(c, "GET", "/api/state", B)
        assert "game" in sa and "game" in sb, (sa.keys(), sb.keys())
        assert sa["game"]["id"] == sb["game"]["id"] and sa["game"]["stake"] == 5
        assert "rematch_request" not in sb
        print("OK accept path")

        # 2) decline -> requester gets rematch_declined notice once
        db.finish_game(sa["game"]["id"], "w", "resign", 1200, 1200)
        g2 = sa["game"]["id"]
        await call(c, "POST", "/api/rematch", A, {"game_id": g2})
        await call(c, "POST", "/api/rematch/decline", B, {"game_id": g2})
        sa = await call(c, "GET", "/api/state", A)
        assert sa.get("notice", {}).get("kind") == "rematch_declined", sa
        sa2 = await call(c, "GET", "/api/state", A)
        assert "notice" not in sa2, "declined notice should be shown once"
        print("OK decline path")

        # 3) expired request cannot be accepted
        g3 = finished_game(A, B, 5)
        await call(c, "POST", "/api/rematch", A, {"game_id": g3})
        server.REMATCH[g3]["until"] = time.time() - 1
        await call(c, "POST", "/api/rematch/accept", B, {"game_id": g3}, expect=410)
        sb = await call(c, "GET", "/api/state", B)
        assert "rematch_request" not in sb
        print("OK expiry path")

        # 4) bot game -> rematch starts immediately
        bot_id = server.botai.LEVELS["medium"]["id"]
        gb = db.create_game(A, bot_id, 0, game.initial_board(), game.WHITE, time.time())
        db.finish_game(gb, "b", "resign", 1200, 1100)
        r = await call(c, "POST", "/api/rematch", A, {"game_id": gb})
        assert r["started"] is True
        sa = await call(c, "GET", "/api/state", A)
        assert "game" in sa and sa["game"]["opponent"]["tg_id"] == bot_id, sa.get("game", {}).get("opponent")
        print("OK bot path")

        # 5) cannot rematch someone else's game or while in an active game
        await call(c, "POST", "/api/rematch", 9999, {"game_id": g3}, expect=404)
        await call(c, "POST", "/api/rematch", A, {"game_id": g3}, expect=409)
        print("OK guard path")
    print("ALL OK")

if __name__ == "__main__":
    asyncio.run(main())
