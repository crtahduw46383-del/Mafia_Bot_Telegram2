"""Конфигурация бота."""
import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
DB_PATH = os.getenv("DB_PATH", "mafia.db")

if not BOT_TOKEN:
    raise SystemExit("BOT_TOKEN не задан в .env")

# Игра
MIN_PLAYERS = 5
MAX_PLAYERS_CAP = 20
DEFAULT_MAX_PLAYERS = 15

# Тайминги (секунды)
DEFAULT_REGISTRATION_TIME = 180
DEFAULT_NIGHT_TIME = 60
DEFAULT_DAY_TIME = 120
DEFAULT_VOTING_TIME = 45

REVEAL_ROLE_ON_DEATH = True

# Награды (монеты)
REWARD_WIN_MAFIA = 120
REWARD_WIN_CIVILIAN = 100
REWARD_WIN_NEUTRAL = 150
REWARD_SURVIVAL = 30
REWARD_PARTICIPATION = 20
REWARD_DAILY = 100

# Опыт
XP_PER_GAME = 10
XP_PER_WIN = 25
XP_PER_LEVEL = 100