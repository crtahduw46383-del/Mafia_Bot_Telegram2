"""Определения ролей и функция распределения."""
from enum import Enum
from dataclasses import dataclass


class Team(str, Enum):
    MAFIA = "mafia"
    CIVILIAN = "civilian"
    NEUTRAL = "neutral"


@dataclass
class Role:
    key: str
    name: str
    emoji: str
    team: Team
    description: str
    has_night_action: bool = False
    night_priority: int = 0  # выше = раньше


ROLES: dict[str, Role] = {
    "citizen": Role(
        "citizen", "Мирный житель", "👤", Team.CIVILIAN,
        "У вас нет ночных действий. Днём обсуждайте и голосуйте, чтобы вычислить мафию.",
    ),
    "mafia": Role(
        "mafia", "Мафия", "🔴", Team.MAFIA,
        "Вы мафия. Ночью вместе с командой выбираете жертву. Побеждаете, когда мафии не меньше, чем мирных.",
        True, 90,
    ),
    "don": Role(
        "don", "Дон", "🎩", Team.MAFIA,
        "Глава мафии. Ночью выбираете жертву и можете проверить игрока — детектив ли он.",
        True, 95,
    ),
    "doctor": Role(
        "doctor", "Доктор", "🩺", Team.CIVILIAN,
        "Ночью лечите одного игрока. Если мафия выбрала его целью — он выживает. Нельзя лечить одного и того же игрока две ночи подряд.",
        True, 100,
    ),
    "detective": Role(
        "detective", "Детектив", "🕵️", Team.CIVILIAN,
        "Ночью проверяете одного игрока. Узнаёте, принадлежит ли он к мафии.",
        True, 80,
    ),
    "sergeant": Role(
        "sergeant", "Сержант", "🎖", Team.CIVILIAN,
        "Помощник детектива. Ночью проверяете игрока на роль Дона.",
        True, 75,
    ),
    "nurse": Role(
        "nurse", "Медсестра", "💉", Team.CIVILIAN,
        "Один раз за игру можете спасти игрока от ночного убийства (можно себя).",
        True, 85,
    ),
    "kamikaze": Role(
        "kamikaze", "Камикадзе", "💥", Team.CIVILIAN,
        "Если вас выгоняют днём, вы забираете с собой одного игрока.",
    ),
    "maniac": Role(
        "maniac", "Маньяк", "🔪", Team.NEUTRAL,
        "Нейтральный убийца. Каждую ночь убиваете одного игрока. Побеждаете, если остаётесь последним.",
        True, 88,
    ),
    "joker": Role(
        "joker", "Джокер", "🃏", Team.NEUTRAL,
        "Нейтральная роль. Побеждаете, если вас выгонят на дневном голосовании.",
    ),
}


def build_role_distribution(n: int) -> list[str]:
    """Возвращает список ролей длиной n, сбалансированный для N игроков."""
    if n <= 6:
        mafia_count = 1
    elif n <= 11:
        mafia_count = 2
    elif n <= 16:
        mafia_count = 3
    else:
        mafia_count = 4

    roles = ["mafia"] * mafia_count
    if mafia_count >= 2:
        roles.append("don")
    roles.append("doctor")
    roles.append("detective")
    if n >= 8:
        roles.append("sergeant")
    if n >= 10:
        roles.append("nurse")
    if n >= 12:
        roles.append("kamikaze")

    remaining = n - len(roles)
    roles.extend(["citizen"] * remaining)
    return roles