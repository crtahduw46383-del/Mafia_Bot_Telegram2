"""Асинхронная обёртка над SQLite."""
import aiosqlite
from typing import Optional
from config import DB_PATH

_conn: Optional[aiosqlite.Connection] = None


async def init():
    global _conn
    _conn = await aiosqlite.connect(DB_PATH)
    _conn.row_factory = aiosqlite.Row
    await _conn.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        telegram_id INTEGER PRIMARY KEY,
        username TEXT,
        balance INTEGER NOT NULL DEFAULT 0,
        experience INTEGER NOT NULL DEFAULT 0,
        level INTEGER NOT NULL DEFAULT 1,
        games_played INTEGER NOT NULL DEFAULT 0,
        wins INTEGER NOT NULL DEFAULT 0,
        losses INTEGER NOT NULL DEFAULT 0,
        survival_count INTEGER NOT NULL DEFAULT 0,
        last_daily INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS inventory (
        telegram_id INTEGER NOT NULL,
        item_id TEXT NOT NULL,
        quantity INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (telegram_id, item_id)
    );
    CREATE TABLE IF NOT EXISTS games (
        game_id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL,
        start_time REAL NOT NULL,
        end_time REAL,
        status TEXT NOT NULL,
        winner TEXT
    );
    CREATE TABLE IF NOT EXISTS game_players (
        game_id INTEGER NOT NULL,
        telegram_id INTEGER NOT NULL,
        role TEXT NOT NULL,
        team TEXT NOT NULL,
        alive INTEGER NOT NULL DEFAULT 1,
        reward INTEGER NOT NULL DEFAULT 0,
        rewarded INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (game_id, telegram_id)
    );
    CREATE INDEX IF NOT EXISTS idx_users_balance ON users(balance DESC);
    CREATE INDEX IF NOT EXISTS idx_game_players_game ON game_players(game_id);
    """)
    await _conn.commit()


async def close():
    if _conn:
        await _conn.close()


async def ensure_user(tg_id: int, username: str):
    await _conn.execute(
        "INSERT INTO users (telegram_id, username) VALUES (?, ?) "
        "ON CONFLICT(telegram_id) DO UPDATE SET username=excluded.username",
        (tg_id, username or str(tg_id)),
    )
    await _conn.commit()


async def get_user(tg_id: int) -> Optional[dict]:
    async with _conn.execute("SELECT * FROM users WHERE telegram_id=?", (tg_id,)) as cur:
        row = await cur.fetchone()
        return dict(row) if row else None


async def get_top(limit: int = 10):
    async with _conn.execute(
        "SELECT username, balance, wins, level FROM users ORDER BY balance DESC LIMIT ?",
        (limit,),
    ) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def add_balance(tg_id: int, amount: int):
    await _conn.execute(
        "UPDATE users SET balance = balance + ? WHERE telegram_id=?", (amount, tg_id)
    )
    await _conn.commit()


async def add_experience(tg_id: int, amount: int):
    async with _conn.execute("SELECT experience, level FROM users WHERE telegram_id=?", (tg_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        return
    exp = row["experience"] + amount
    level = row["level"]
    from config import XP_PER_LEVEL
    while exp >= level * XP_PER_LEVEL:
        exp -= level * XP_PER_LEVEL
        level += 1
    await _conn.execute(
        "UPDATE users SET experience=?, level=? WHERE telegram_id=?",
        (exp, level, tg_id),
    )
    await _conn.commit()


async def update_stats(tg_id: int, won: bool, survived: bool):
    await _conn.execute(
        "UPDATE users SET games_played=games_played+1, "
        "wins=wins+?, losses=losses+?, "
        "survival_count=survival_count+? WHERE telegram_id=?",
        (1 if won else 0, 0 if won else 1, 1 if survived else 0, tg_id),
    )
    await _conn.commit()


async def try_daily(tg_id: int) -> bool:
    import time
    now = int(time.time())
    async with _conn.execute("SELECT last_daily FROM users WHERE telegram_id=?", (tg_id,)) as cur:
        row = await cur.fetchone()
    if not row:
        return False
    if now - row["last_daily"] < 86400:
        return False
    await _conn.execute("UPDATE users SET last_daily=?, balance=balance+? WHERE telegram_id=?",
                        (now, 100, tg_id))
    await _conn.commit()
    return True


# ---------- Инвентарь ----------

async def add_item(tg_id: int, item_id: str, qty: int = 1):
    await _conn.execute(
        "INSERT INTO inventory (telegram_id, item_id, quantity) VALUES (?, ?, ?) "
        "ON CONFLICT(telegram_id, item_id) DO UPDATE SET quantity=quantity+?",
        (tg_id, item_id, qty, qty),
    )
    await _conn.commit()


async def get_inventory(tg_id: int):
    async with _conn.execute("SELECT item_id, quantity FROM inventory WHERE telegram_id=?", (tg_id,)) as cur:
        return [dict(r) for r in await cur.fetchall()]


# ---------- Игры ----------

async def create_game(chat_id: int, start_time: float) -> int:
    cur = await _conn.execute(
        "INSERT INTO games (chat_id, start_time, status) VALUES (?, ?, 'active')",
        (chat_id, start_time),
    )
    await _conn.commit()
    return cur.lastrowid


async def finish_game(game_id: int, end_time: float, winner: str):
    await _conn.execute(
        "UPDATE games SET end_time=?, status='finished', winner=? WHERE game_id=?",
        (end_time, winner, game_id),
    )
    await _conn.commit()


async def add_game_player(game_id: int, tg_id: int, role: str, team: str):
    await _conn.execute(
        "INSERT OR IGNORE INTO game_players (game_id, telegram_id, role, team) VALUES (?,?,?,?)",
        (game_id, tg_id, role, team),
    )
    await _conn.commit()


async def set_player_dead(game_id: int, tg_id: int):
    await _conn.execute(
        "UPDATE game_players SET alive=0 WHERE game_id=? AND telegram_id=?",
        (game_id, tg_id),
    )
    await _conn.commit()


async def claim_reward(game_id: int, tg_id: int, reward: int) -> bool:
    """Идемпотентное начисление награды."""
    async with _conn.execute(
        "SELECT rewarded FROM game_players WHERE game_id=? AND telegram_id=?",
        (game_id, tg_id),
    ) as cur:
        row = await cur.fetchone()
    if not row or row["rewarded"]:
        return False
    await _conn.execute(
        "UPDATE game_players SET reward=?, rewarded=1 WHERE game_id=? AND telegram_id=?",
        (reward, game_id, tg_id),
    )
    await _conn.execute("UPDATE users SET balance=balance+? WHERE telegram_id=?", (reward, tg_id))
    await _conn.commit()
    return True