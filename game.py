"""Rus shashkasi (Russian draughts) rules: move generation and application.

Board: 8x8 list of lists, indexed board[row][col]. Row 0 is black's back rank,
row 7 is white's. Pieces: 'w'/'b' are men, 'W'/'B' are damas (queens).
Playable squares are those where (row + col) is odd.
"""

SIZE = 8
WHITE, BLACK = "w", "b"
DIRS = ((-1, -1), (-1, 1), (1, -1), (1, 1))


def initial_board():
    board = [[None] * SIZE for _ in range(SIZE)]
    for r in range(SIZE):
        for c in range(SIZE):
            if (r + c) % 2 == 1:
                if r < 3:
                    board[r][c] = BLACK
                elif r > 4:
                    board[r][c] = WHITE
    return board


def owner(piece):
    return piece.lower()


def is_dama(piece):
    return piece.isupper()


def opponent(player):
    return BLACK if player == WHITE else WHITE


def _inside(r, c):
    return 0 <= r < SIZE and 0 <= c < SIZE


def _capture_sequences(board, r, c, dama, enemy):
    """All complete capture sequences for a piece standing on (r, c).

    `board` must already have the moving piece removed. Captured pieces stay on
    the board until the move is applied, so they block, but they cannot be
    jumped twice.
    """
    results = []

    def continuations(r, c, captured):
        for dr, dc in DIRS:
            if dama:
                rr, cc = r + dr, c + dc
                while _inside(rr, cc) and board[rr][cc] is None:
                    rr, cc = rr + dr, cc + dc
                if not _inside(rr, cc):
                    continue
                piece = board[rr][cc]
                if piece is None or owner(piece) != enemy or (rr, cc) in captured:
                    continue
                lr, lc = rr + dr, cc + dc
                while _inside(lr, lc) and board[lr][lc] is None:
                    yield (lr, lc), (rr, cc)
                    lr, lc = lr + dr, lc + dc
            else:
                mr, mc = r + dr, c + dc
                lr, lc = r + 2 * dr, c + 2 * dc
                if not _inside(lr, lc) or board[lr][lc] is not None:
                    continue
                piece = board[mr][mc]
                if piece is not None and owner(piece) == enemy and (mr, mc) not in captured:
                    yield (lr, lc), (mr, mc)

    def dfs(r, c, captured, path):
        found = False
        for landing, victim in continuations(r, c, captured):
            found = True
            dfs(landing[0], landing[1], captured | {victim}, path + [landing])
        if not found and captured:
            results.append((path, captured))

    dfs(r, c, frozenset(), [])
    return results


def legal_moves(board, player):
    """Legal moves for `player`. Each move is a dict with keys:
    from (row, col), path (list of landing squares), captured (list of squares).

    Capture is mandatory. When captures exist, only the sequences that take the
    maximum number of pieces are allowed (Russian rule).
    """
    enemy = opponent(player)
    captures, simple = [], []
    for r in range(SIZE):
        for c in range(SIZE):
            piece = board[r][c]
            if piece is None or owner(piece) != player:
                continue
            dama = is_dama(piece)
            work = [row[:] for row in board]
            work[r][c] = None
            for path, captured in _capture_sequences(work, r, c, dama, enemy):
                captures.append({"from": (r, c), "path": path, "captured": sorted(captured)})
            if dama:
                for dr, dc in DIRS:
                    rr, cc = r + dr, c + dc
                    while _inside(rr, cc) and board[rr][cc] is None:
                        simple.append({"from": (r, c), "path": [(rr, cc)], "captured": []})
                        rr, cc = rr + dr, cc + dc
            else:
                forward = -1 if player == WHITE else 1
                for dc in (-1, 1):
                    rr, cc = r + forward, c + dc
                    if _inside(rr, cc) and board[rr][cc] is None:
                        simple.append({"from": (r, c), "path": [(rr, cc)], "captured": []})

    if captures:
        longest = max(len(m["captured"]) for m in captures)
        return [m for m in captures if len(m["captured"]) == longest]
    return simple


def find_move(board, player, origin, path):
    origin = tuple(origin)
    path = [tuple(p) for p in path]
    for m in legal_moves(board, player):
        if m["from"] == origin and m["path"] == path:
            return m
    return None


def apply_move(board, move):
    new = [row[:] for row in board]
    r, c = move["from"]
    piece = new[r][c]
    new[r][c] = None
    for vr, vc in move["captured"]:
        new[vr][vc] = None
    er, ec = move["path"][-1]
    if (piece == WHITE and er == 0) or (piece == BLACK and er == SIZE - 1):
        piece = piece.upper()
    new[er][ec] = piece
    return new


def outcome(board, to_move):
    """None while the game goes on. Otherwise the winning colour.

    A player with no legal moves loses.
    """
    if legal_moves(board, to_move):
        return None
    return opponent(to_move)
