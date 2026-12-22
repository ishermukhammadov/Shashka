"""Shashka botlari: uch daraja (oson, o'rta, qiyin).

Botlar oddiy foydalanuvchi kabi saqlanadi, lekin tg_id ları manfiy.
Oson daraja tasodifiy yuradi. O'rta va qiyin darajalar minimax (alfa-beta) bilan
qidiradi: o'rta 2 yarim yurish, qiyin 3 yarim yurish oldinga qaraydi.
"""
import random

import game

LEVELS = {
    "easy":   {"id": -1, "nick": "Bot_Oson",  "elo": 800,  "plies": 0, "title": "Oson"},
    "medium": {"id": -2, "nick": "Bot_Orta",  "elo": 1100, "plies": 2, "title": "O'rta"},
    "hard":   {"id": -3, "nick": "Bot_Qiyin", "elo": 1400, "plies": 3, "title": "Qiyin"},
}
BY_ID = {v["id"]: (k, v) for k, v in LEVELS.items()}
INF = 10 ** 9


def _evaluate(board, root):
    score = 0
    for r in range(game.SIZE):
        for c in range(game.SIZE):
            p = board[r][c]
            if not p:
                continue
            owner = game.owner(p)
            if game.is_dama(p):
                v = 160
            else:
                progress = (game.SIZE - 1 - r) if owner == game.WHITE else r
                v = 100 + progress * 4
            if 2 <= c <= 5:
                v += 3
            score += v if owner == root else -v
    return score


def _search(board, to_move, plies, alpha, beta, root):
    moves = game.legal_moves(board, to_move)
    if not moves:
        # Yurish qila olmagan tomon yutqazadi
        return -(INF - plies) if to_move == root else (INF - plies)
    if plies == 0:
        return _evaluate(board, root)
    enemy = game.opponent(to_move)
    if to_move == root:
        best = -INF
        for m in moves:
            v = _search(game.apply_move(board, m), enemy, plies - 1, alpha, beta, root)
            best = max(best, v)
            alpha = max(alpha, v)
            if alpha >= beta:
                break
        return best
    best = INF
    for m in moves:
        v = _search(game.apply_move(board, m), enemy, plies - 1, alpha, beta, root)
        best = min(best, v)
        beta = min(beta, v)
        if alpha >= beta:
            break
    return best


def choose_move(board, color, level):
    """Bot yurishini tanlaydi. Yurish yo'q bo'lsa None qaytaradi."""
    moves = game.legal_moves(board, color)
    if not moves:
        return None
    plies = LEVELS[level]["plies"]
    if plies == 0:
        return random.choice(moves)
    random.shuffle(moves)  # teng baholangan yurishlar orasida tasodifiy tanlash
    best, best_v = moves[0], -INF
    for m in moves:
        v = _search(game.apply_move(board, m), game.opponent(color), plies - 1, -INF, INF, color)
        if v > best_v:
            best, best_v = m, v
    return best
