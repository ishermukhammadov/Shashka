import asyncio, os, sys, tempfile, time, io
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp()
os.chdir(REPO)

import server, db, game
from aiohttp.test_utils import TestClient, TestServer
from test_rematch import init_data, register, call  # reuse helpers

async def main():
    app = server.make_app("123456:TEST_TOKEN", bot=None, bot_username="testbot")
    async with TestClient(TestServer(app)) as c:
        A, B, C = 2001, 2002, 2003
        for uid, nick in ((A, "chata"), (B, "chatb"), (C, "chatc")):
            await register(c, uid, nick)
        gid = db.create_game(A, B, 5, game.initial_board(), game.WHITE, time.time())
        # in an active game A and B can exchange text
        await call(c, "POST", f"/api/chat/{B}/text", A, {"body": "salom"})
        await call(c, "GET", f"/api/chat/{A}", B)
        print("OK text in game")
        # C is neither a friend nor in a game with A -> denied
        await call(c, "POST", f"/api/chat/{C}/text", A, {"body": "x"}, expect=403)
        print("OK stranger denied")
        # media is not allowed to a non-friend even during a game
        form_path = None
        hdr = {"X-Init-Data": init_data(A)}
        import aiohttp
        data = aiohttp.FormData()
        data.add_field("kind", "photo")
        data.add_field("file", io.BytesIO(b"\x89PNG"), filename="a.png", content_type="image/png")
        r = await c.post(f"/api/chat/{B}/media", data=data, headers=hdr)
        assert r.status == 403, r.status
        print("OK media denied in game")
        # bot games: no chat with the bot
        bot_id = server.botai.LEVELS["easy"]["id"]
        db.finish_game(gid, "w", "resign", 1200, 1200)
        bg = db.create_game(C, bot_id, 0, game.initial_board(), game.WHITE, time.time())
        await call(c, "POST", f"/api/chat/{bot_id}/text", C, {"body": "hi"}, expect=403)
        print("OK bot denied")
    print("ALL OK")

asyncio.run(main())
