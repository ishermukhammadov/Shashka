"""Shop catalogue: avatar frames, board designs, piece designs, and the private profile.

Prices follow one step ladder per category. Items with price 0 are free and owned
from the start. Premium frames (the last two) also need a minimum ELO.
"""

PRICE_LADDER = [0, 5, 10, 20, 35, 50, 100, 150, 200, 350]   # 10 variants per category
PREMIUM_ELO = 3000
PRIVATE_PROFILE_PRICE = 500

FRAME_NAMES = ["Oddiy", "Oltin", "Kumush", "Zumrad", "Yoqut", "Safsar", "Olov", "Muz", "Ajdar", "Qirol"]
BOARD_NAMES = ["Klassik", "Yog'och", "Okean", "Sahro", "Bahor", "Kech kuz", "Tun", "Muz", "Anor", "Imperator"]
PIECE_NAMES = ["Oq-qora", "Qizil-oq", "Yashil", "Ko'k", "Oltin", "Kumush", "Binafsha", "Jigarrang", "Olmos", "Shoh"]

BOARD_PALETTES = [
    ("#f0d9b5", "#b58863"), ("#e8d0a9", "#8b5a2b"), ("#dde7f0", "#5b84b1"), ("#f5e6c8", "#c8a26b"),
    ("#e9f5e1", "#6aa84f"), ("#fbe3d6", "#c97b63"), ("#6d7b96", "#34415c"), ("#e6eef2", "#9fb7c4"),
    ("#fff1f0", "#d8a2a5"), ("#2b2b2b", "#555555"),
]
PIECE_PALETTES = [
    ("#ffffff", "#111111"), ("#ff8a80", "#f5f5f5"), ("#a5d6a7", "#2e7d32"), ("#90caf9", "#0d47a1"),
    ("#ffe082", "#8d6e00"), ("#cfd8dc", "#455a64"), ("#ce93d8", "#4a148c"), ("#bcaaa4", "#4e342e"),
    ("#80deea", "#006064"), ("#ffcc80", "#e65100"),
]


def _items():
    catalog = {"frames": [], "boards": [], "pieces": [], "profile": []}
    for i in range(10):
        price = PRICE_LADDER[i]
        catalog["frames"].append({
            "id": f"frame:{i + 1}", "index": i + 1, "name": FRAME_NAMES[i], "price": price,
            "min_elo": PREMIUM_ELO if i >= 8 else 0,
        })
        light, dark = BOARD_PALETTES[i]
        catalog["boards"].append({
            "id": f"board:{i + 1}", "index": i + 1, "name": BOARD_NAMES[i], "price": price,
            "min_elo": 0, "colors": [light, dark],
        })
        white, black = PIECE_PALETTES[i]
        catalog["pieces"].append({
            "id": f"piece:{i + 1}", "index": i + 1, "name": PIECE_NAMES[i], "price": price,
            "min_elo": 0, "colors": [white, black],
        })
    catalog["profile"].append({
        "id": "profile:private", "index": 1, "name": "Yopiq profil",
        "price": PRIVATE_PROFILE_PRICE, "min_elo": 0,
    })
    return catalog


CATALOG = _items()
BY_ID = {item["id"]: item for group in CATALOG.values() for item in group}
FREE_ITEMS = {item["id"] for group in CATALOG.values() for item in group if item["price"] == 0}
EQUIP_COLUMN = {"frame": "equipped_frame", "board": "equipped_board", "piece": "equipped_piece"}

# Free avatars chosen at the start and changeable any time.
AVATARS = ["🙂", "😎", "🦁", "🐯", "🦊", "🐼", "🐸", "🦉", "🐲", "🤖", "👑", "🎯"]


def palette(kind, index):
    """(light, dark) colours for boards, (light, dark) for pieces. Index is 1-based."""
    table = BOARD_PALETTES if kind == "board" else PIECE_PALETTES
    return table[(index - 1) % len(table)]
