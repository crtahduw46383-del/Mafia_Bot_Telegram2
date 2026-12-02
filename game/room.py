"""Игровая комната — вся логика одной игры."""
import asyncio
import random
import time
from enum import Enum
from typing import Optional

from aiogram import Bot
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.exceptions import TelegramBadRequest

from config import (
    MIN_PLAYERS, MAX_PLAYERS_CAP, DEFAULT_MAX_PLAYERS,
    DEFAULT_REGISTRATION_TIME, DEFAULT_NIGHT_TIME,
    DEFAULT_DAY_TIME, DEFAULT_VOTING_TIME, REVEAL_ROLE_ON_DEATH,
    REWARD_PARTICIPATION, REWARD_SURVIVAL,
    REWARD_WIN_CIVILIAN, REWARD_WIN_MAFIA, REWARD_WIN_NEUTRAL,
)
from game.roles import ROLES, Team, build_role_distribution
import database


class Phase(str, Enum):
    REGISTRATION = "registration"
    NIGHT = "night"
    DAY = "day"
    VOTING = "voting"
    ENDED = "ended"


class Player:
    def __init__(self, tg_id: int, username: str):
        self.tg_id = tg_id
        self.username = username
        self.role: Optional[str] = None
        self.alive = True
        self.voted_for: Optional[int] = None
        self.night_choice: Optional[int] = None
        self.last_healed: Optional[int] = None
        self.nurse_used = False

    @property
    def role_info(self):
        return ROLES[self.role]


class GameRoom:
    def __init__(self, bot: Bot, chat_id: int, host_id: int):
        self.bot = bot
        self.chat_id = chat_id
        self.host_id = host_id
        self.phase = Phase.REGISTRATION
        self.players: dict[int, Player] = {}
        self.settings = {
            "max_players": DEFAULT_MAX_PLAYERS,
            "registration_time": DEFAULT_REGISTRATION_TIME,
            "night_time": DEFAULT_NIGHT_TIME,
            "day_time": DEFAULT_DAY_TIME,
            "voting_time": DEFAULT_VOTING_TIME,
            "reveal_roles": REVEAL_ROLE_ON_DEATH,
        }

        self.registration_msg_id: Optional[int] = None
        self.registration_deadline: float = 0.0
        self.started_at: Optional[float] = None
        self.ended_at: Optional[float] = None
        self.night_count = 0
        self.vote_count = 0
        self.game_id: Optional[int] = None
        self.winner: Optional[str] = None

        # Синхронизация фаз
        self.night_event = asyncio.Event()
        self.vote_event = asyncio.Event()
        self.kamikaze_event = asyncio.Event()
        self.kamikaze_target: Optional[int] = None

        self.task: Optional[asyncio.Task] = None

    # ---------- Регистрация ----------

    def add_player(self, tg_id: int, username: str) -> bool:
        if tg_id in self.players:
            return False
        if len(self.players) >= self.settings["max_players"]:
            return False
        self.players[tg_id] = Player(tg_id, username)
        return True

    def remove_player(self, tg_id: int) -> bool:
        if tg_id in self.players:
            del self.players[tg_id]
            return True
        return False

    def build_registration_text(self) -> str:
        remaining = max(0, int(self.registration_deadline - time.time()))
        m, s = divmod(remaining, 60)
        lines = [
            "🎭 <b>МАФИЯ — РЕГИСТРАЦИЯ</b>",
            "",
            f"👥 Игроки: <b>{len(self.players)}/{self.settings['max_players']}</b>",
            "",
        ]
        if self.players:
            for i, p in enumerate(self.players.values(), 1):
                lines.append(f"{i}. {p.username}")
        else:
            lines.append("<i>Пока никто не присоединился</i>")
        lines += ["", f"⏱ До конца регистрации: <b>{m}:{s:02d}</b>"]
        return "\n".join(lines)

    def registration_keyboard(self) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Присоединиться", callback_data=f"join:{self.chat_id}")],
            [InlineKeyboardButton(text="➖ Покинуть игру", callback_data=f"leave:{self.chat_id}")],
            [InlineKeyboardButton(text="🔒 Начать игру", callback_data=f"start:{self.chat_id}")],
        ])

    # ---------- Старт ----------

    async def start_game(self):
        if self.phase != Phase.REGISTRATION:
            return
        if len(self.players) < MIN_PLAYERS:
            await self.bot.send_message(
                self.chat_id,
                f"❌ Нужно минимум {MIN_PLAYERS} игроков. Сейчас: {len(self.players)}.",
            )
            return

        # Раздача ролей
        roster = list(self.players.values())
        random.shuffle(roster)
        role_list = build_role_distribution(len(roster))
        random.shuffle(role_list)

        unreachable = []
        for player, role_key in zip(roster, role_list):
            role = ROLES[role_key]
            try:
                await self.bot.send_message(
                    player.tg_id,
                    f"{role.emoji} <b>Ваша роль: {role.name}</b>\n\n{role.description}",
                )
            except Exception:
                unreachable.append(player)

        # Убираем недоступных игроков
        for p in unreachable:
            del self.players[p.tg_id]
            try:
                await self.bot.send_message(
                    self.chat_id,
                    f"⚠️ {p.username} не открыл(а) личку бота — исключён(а) из игры.",
                )
            except Exception:
                pass

        if len(self.players) < MIN_PLAYERS:
            await self.bot.send_message(self.chat_id, "❌ Недостаточно активных игроков.")
            self.phase = Phase.ENDED
            return

        # Переназначаем роли с учётом новой численности
        roster = list(self.players.values())
        role_list = build_role_distribution(len(roster))
        random.shuffle(role_list)
        for player, role_key in zip(roster, role_list):
            player.role = role_key
            player.alive = True

        self.phase = Phase.NIGHT
        self.started_at = time.time()
        self.game_id = await database.create_game(self.chat_id, self.started_at)
        for p in self.players.values():
            await database.add_game_player(self.game_id, p.tg_id, p.role, p.role_info.team.value)

        # Информация мафии друг о друге
        mafia_members = [p for p in self.players.values() if p.role_info.team == Team.MAFIA]
        if len(mafia_members) > 1:
            names = "\n".join(f"• {p.username}" for p in mafia_members)
            for p in mafia_members:
                try:
                    await self.bot.send_message(
                        p.tg_id, f"🔴 <b>Ваша команда мафии:</b>\n{names}",
                    )
                except Exception:
                    pass

        # Запускаем игровой цикл
        self.task = asyncio.create_task(self._game_loop())

    # ---------- Игровой цикл ----------

    async def _game_loop(self):
        try:
            while self.phase not in (Phase.ENDED,):
                if self.phase == Phase.NIGHT:
                    await self._night_phase()
                elif self.phase == Phase.DAY:
                    await self._day_phase()
                elif self.phase == Phase.VOTING:
                    await self._voting_phase()
                else:
                    await asyncio.sleep(1)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            import traceback
            traceback.print_exc()
            try:
                await self.bot.send_message(self.chat_id, f"⚠️ Ошибка игры: {e}")
            except Exception:
                pass
            self.phase = Phase.ENDED

    # ---------- Ночь ----------

    async def _night_phase(self):
        self.night_count += 1
        self.night_event = asyncio.Event()
        for p in self.players.values():
            p.night_choice = None

        try:
            await self.bot.send_message(
                self.chat_id,
                f"🌙 <b>Наступила ночь {self.night_count}.</b>\nГород засыпает...",
            )
        except Exception:
            pass

        # Рассылка действий ролям
        alive = [p for p in self.players.values() if p.alive]
        for p in alive:
            if p.role_info.has_night_action:
                await self._send_night_prompt(p, alive)

        # Ждём до таймаута или пока все не сделают ход
        try:
            await asyncio.wait_for(
                self.night_event.wait(), timeout=self.settings["night_time"],
            )
        except asyncio.TimeoutError:
            pass

        await self._resolve_night()

    async def _send_night_prompt(self, player: Player, alive: list[Player]):
        targets = [p for p in alive if p.tg_id != player.tg_id]
        if player.role in ("doctor", "nurse"):
            targets = alive  # можно выбрать себя

        rows = []
        row = []
        for t in targets:
            row.append(InlineKeyboardButton(
                text=t.username, callback_data=f"na:{self.chat_id}:{t.tg_id}",
            ))
            if len(row) == 3:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows.append([InlineKeyboardButton(
            text="⏭ Пропустить", callback_data=f"na:{self.chat_id}:0",
        )])

        text = f"{player.role_info.emoji} <b>{player.role_info.name}</b>\n\n" \
               f"{player.role_info.description}\n\nВыберите цель:"

        try:
            await self.bot.send_message(
                player.tg_id, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            )
        except Exception:
            pass

    def _check_all_acted(self):
        expected = {p.tg_id for p in self.players.values()
                    if p.alive and p.role_info.has_night_action}
        got = {p.tg_id for p in self.players.values()
               if p.alive and p.night_choice is not None}
        if expected.issubset(got):
            self.night_event.set()

    async def _resolve_night(self):
        # Собираем действия
        doctor_target = None
        nurse_save = None
        mafia_votes: dict[int, int] = {}
        maniac_target = None
        investigate: list[tuple[Player, int, str]] = []  # (актор, цель, тип)

        for p in self.players.values():
            if not p.alive or p.night_choice is None:
                continue
            tgt = p.night_choice
            if tgt == 0:
                continue
            if p.role == "doctor":
                if p.last_healed == tgt:
                    continue  # нельзя лечить дважды подряд
                doctor_target = tgt
                p.last_healed = tgt
            elif p.role == "nurse" and not p.nurse_used:
                nurse_save = tgt
                p.nurse_used = True
            elif p.role in ("mafia", "don"):
                mafia_votes[tgt] = mafia_votes.get(tgt, 0) + 1
            elif p.role == "maniac":
                maniac_target = tgt
            elif p.role == "detective":
                investigate.append((p, tgt, "detective"))
            elif p.role == "don":
                pass
            elif p.role == "sergeant":
                investigate.append((p, tgt, "sergeant"))

        # Дон отдельно проверяет
        for p in self.players.values():
            if p.alive and p.role == "don" and p.night_choice and p.night_choice != 0:
                # Дон уже проголосовал за килл; отдельно проверку сделаем в resolve_kill
                pass

        # Определяем цель мафии
        mafia_target = None
        if mafia_votes:
            mafia_target = max(mafia_votes.items(), key=lambda kv: kv[1])[0]

        killed: set[int] = set()
        if mafia_target and mafia_target != doctor_target and mafia_target != nurse_save:
            killed.add(mafia_target)
        if maniac_target and maniac_target != doctor_target and maniac_target != nurse_save \
                and maniac_target not in killed:
            killed.add(maniac_target)

        # Убийства
        dead_names = []
        for pid in killed:
            p = self.players.get(pid)
            if p and p.alive:
                p.alive = False
                dead_names.append(p.username)
                if self.game_id:
                    await database.set_player_dead(self.game_id, pid)

        # Результаты проверок
        for actor, tgt, kind in investigate:
            target = self.players.get(tgt)
            if not target:
                continue
            if kind == "detective":
                is_mafia = target.role_info.team == Team.MAFIA
                msg = "мафия 🔴" if is_mafia else "не мафия 🟢"
                await self._safe_dm(actor.tg_id, f"🕵️ {target.username} — {msg}")
            elif kind == "sergeant":
                is_don = target.role == "don"
                msg = "Дон 🎩" if is_don else "не Дон"
                await self._safe_dm(actor.tg_id, f"🎖 {target.username} — {msg}")

        # Сообщение в группу
        if dead_names:
            text = "☀️ <b>Утро.</b>\n\n"
            text += "💀 Ночью погибли:\n" + "\n".join(f"• {n}" for n in dead_names)
        else:
            text = "☀️ <b>Утро.</b>\n\n💚 Ночью никто не погиб."

        try:
            await self.bot.send_message(self.chat_id, text)
        except Exception:
            pass

        # Проверка победы
        if await self._check_win():
            return

        self.phase = Phase.DAY

    # ---------- День ----------

    async def _day_phase(self):
        self.vote_count += 0
        alive = [p for p in self.players.values() if p.alive]
        dead = [p for p in self.players.values() if not p.alive]

        lines = [
            "☀️ <b>НАСТУПИЛ ДЕНЬ</b>",
            "",
            f"👥 Живых: {len(alive)}/{len(self.players)}",
            "",
            "🟢 <b>Живые:</b>",
        ]
        for p in alive:
            lines.append(f"• {p.username}")
        if dead:
            lines.append("")
            lines.append("💀 <b>Выбывшие:</b>")
            for p in dead:
                if self.settings["reveal_roles"]:
                    lines.append(f"• {p.username} — {p.role_info.emoji} {p.role_info.name}")
                else:
                    lines.append(f"• {p.username}")

        lines += ["", f"⏱ Обсуждение: {self.settings['day_time']} сек."]

        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🗳 Голосовать", callback_data=f"gv:{self.chat_id}")],
        ])

        try:
            await self.bot.send_message(self.chat_id, "\n".join(lines), reply_markup=kb)
        except Exception:
            pass

        await asyncio.sleep(self.settings["day_time"])

        if await self._check_win():
            return

        self.phase = Phase.VOTING

    # ---------- Голосование ----------

    async def _voting_phase(self):
        self.vote_event = asyncio.Event()
        for p in self.players.values():
            p.voted_for = None

        alive = [p for p in self.players.values() if p.alive]
        for p in alive:
            await self._send_vote_prompt(p, alive)

        try:
            await asyncio.wait_for(
                self.vote_event.wait(), timeout=self.settings["voting_time"],
            )
        except asyncio.TimeoutError:
            pass

        await self._resolve_voting()

    async def _send_vote_prompt(self, player: Player, alive: list[Player]):
        rows = []
        for t in alive:
            if t.tg_id == player.tg_id:
                continue
            rows.append([InlineKeyboardButton(
                text=t.username, callback_data=f"vt:{self.chat_id}:{t.tg_id}",
            )])
        rows.append([InlineKeyboardButton(
            text="⏭ Пропустить", callback_data=f"vt:{self.chat_id}:0",
        )])
        try:
            await self.bot.send_message(
                player.tg_id,
                "🗳 <b>Голосование</b>\n\nКого подозреваете?",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            )
        except Exception:
            pass

    def _check_all_voted(self):
        expected = {p.tg_id for p in self.players.values() if p.alive}
        got = {p.tg_id for p in self.players.values() if p.alive and p.voted_for is not None}
        if expected.issubset(got):
            self.vote_event.set()

    async def _resolve_voting(self):
        votes: dict[int, list[int]] = {}
        for p in self.players.values():
            if not p.alive or p.voted_for is None:
                continue
            if p.voted_for == 0:
                continue
            votes.setdefault(p.voted_for, []).append(p.tg_id)

        lines = ["🗳 <b>РЕЗУЛЬТАТЫ ГОЛОСОВАНИЯ</b>", ""]
        max_votes = 0
        eliminated = None
        tie = False
        for tgt_id, voters in sorted(votes.items(), key=lambda kv: -len(kv[1])):
            target = self.players.get(tgt_id)
            if not target:
                continue
            lines.append(f"• {target.username} — {len(voters)} голос(ов)")
            if len(voters) > max_votes:
                max_votes = len(voters)
                eliminated = tgt_id
                tie = False
            elif len(voters) == max_votes:
                tie = True

        if not votes:
            lines.append("Никто не проголосовал.")
        elif tie:
            lines.append("\n⚖️ Голоса разделились — никто не выбывает.")
            eliminated = None
        elif eliminated:
            p = self.players[eliminated]
            lines.append(f"\n➡️ <b>{p.username}</b> выбывает из игры.")
            if self.settings["reveal_roles"]:
                lines.append(f"Роль: {p.role_info.emoji} {p.role_info.name}")

        try:
            await self.bot.send_message(self.chat_id, "\n".join(lines))
        except Exception:
            pass

        if eliminated:
            victim = self.players[eliminated]
            victim.alive = False
            if self.game_id:
                await database.set_player_dead(self.game_id, eliminated)

            # Джокер — победа
            if victim.role == "joker":
                await self._end_game(Team.NEUTRAL.value, reason="joker")
                return

            # Камикадзе — забирает с собой
            if victim.role == "kamikaze":
                await self._trigger_kamikaze(victim)

        if await self._check_win():
            return

        self.phase = Phase.NIGHT

    async def _trigger_kamikaze(self, victim: Player):
        self.kamikaze_event = asyncio.Event()
        self.kamikaze_target = None
        alive = [p for p in self.players.values() if p.alive]
        if not alive:
            return
        rows = [[InlineKeyboardButton(
            text=p.username, callback_data=f"km:{self.chat_id}:{p.tg_id}",
        )] for p in alive]
        rows.append([InlineKeyboardButton(
            text="⏭ Не выбирать", callback_data=f"km:{self.chat_id}:0",
        )])
        try:
            await self.bot.send_message(
                victim.tg_id,
                "💥 <b>Вы были изгнаны!</b>\nВыберите игрока, которого заберёте с собой:",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            )
        except Exception:
            return
        try:
            await asyncio.wait_for(self.kamikaze_event.wait(), timeout=30)
        except asyncio.TimeoutError:
            return
        tgt = self.kamikaze_target
        if tgt and tgt in self.players and self.players[tgt].alive:
            p = self.players[tgt]
            p.alive = False
            if self.game_id:
                await database.set_player_dead(self.game_id, tgt)
            try:
                await self.bot.send_message(
                    self.chat_id, f"💥 Камикадзе забирает с собой <b>{p.username}</b>!",
                )
            except Exception:
                pass

    # ---------- Проверка победы и завершение ----------

    async def _check_win(self) -> bool:
        alive = [p for p in self.players.values() if p.alive]
        mafia = sum(1 for p in alive if p.role_info.team == Team.MAFIA)
        civ = sum(1 for p in alive if p.role_info.team == Team.CIVILIAN)
        neutral = sum(1 for p in alive if p.role_info.team == Team.NEUTRAL)
        total = len(alive)

        if total == 0:
            await self._end_game("draw")
            return True

        # Маньяк один
        if neutral == 1 and total == 1 and alive[0].role == "maniac":
            await self._end_game(Team.NEUTRAL.value)
            return True

        if mafia == 0 and neutral == 0:
            await self._end_game(Team.CIVILIAN.value)
            return True

        if mafia == 0 and civ == 0 and neutral > 0:
            await self._end_game(Team.NEUTRAL.value)
            return True

        if mafia >= total - mafia:
            await self._end_game(Team.MAFIA.value)
            return True

        return False

    async def _end_game(self, winner: str, reason: str = ""):
        if self.phase == Phase.ENDED:
            return
        self.phase = Phase.ENDED
        self.winner = winner
        self.ended_at = time.time()

        if self.game_id:
            await database.finish_game(self.game_id, self.ended_at, winner)

        duration = int(self.ended_at - (self.started_at or self.ended_at))
        mins, secs = divmod(duration, 60)

        if winner == Team.MAFIA.value:
            header = "🔴 <b>ПОБЕДИЛА МАФИЯ!</b>"
        elif winner == Team.CIVILIAN.value:
            header = "🏆 <b>ПОБЕДИЛИ МИРНЫЕ ЖИТЕЛИ!</b>"
        elif winner == Team.NEUTRAL.value:
            header = "🃏 <b>ПОБЕДИЛ НЕЙТРАЛ!</b>"
        else:
            header = "🤝 <b>НИЧЬЯ</b>"

        lines = [header, "", "🎭 <b>РЕЗУЛЬТАТЫ ИГРЫ</b>", ""]
        rewards_lines = []
        for i, p in enumerate(self.players.values(), 1):
            mark = "🟢" if p.role_info.team == Team.CIVILIAN else \
                   "🔴" if p.role_info.team == Team.MAFIA else "🟡"
            status = "" if p.alive else " 💀"
            lines.append(f"{i}. {p.username} — {p.role_info.emoji} {p.role_info.name}{mark}{status}")

            # Награда
            won = p.role_info.team.value == winner
            reward = REWARD_PARTICIPATION
            if won:
                if winner == Team.MAFIA.value:
                    reward = REWARD_WIN_MAFIA
                elif winner == Team.CIVILIAN.value:
                    reward = REWARD_WIN_CIVILIAN
                else:
                    reward = REWARD_WIN_NEUTRAL
                if p.alive:
                    reward += REWARD_SURVIVAL

            if self.game_id:
                granted = await database.claim_reward(self.game_id, p.tg_id, reward)
                if granted:
                    await database.update_stats(p.tg_id, won, p.alive)
                    await database.add_experience(p.tg_id, 10 + (25 if won else 0))
            rewards_lines.append(f"• {p.username}: +{reward} 💰")

        lines += [
            "",
            f"⏱ Время игры: <b>{mins} мин {secs} сек</b>",
            f"🌙 Ночей: {self.night_count}",
            f"🗳 Голосований: {self.vote_count or 1}",
            "",
            "💰 <b>Награды:</b>",
            *rewards_lines,
        ]

        try:
            await self.bot.send_message(self.chat_id, "\n".join(lines))
        except Exception:
            pass

        # Убираем комнату
        from game.manager import game_manager
        await asyncio.sleep(5)
        game_manager.remove_room(self.chat_id)

    async def _safe_dm(self, tg_id: int, text: str):
        try:
            await self.bot.send_message(tg_id, text)
        except Exception:
            pass

    # ---------- Обработчики callback ----------

    async def handle_night_choice(self, user_id: int, target_id: int) -> tuple[bool, str]:
        if self.phase != Phase.NIGHT:
            return False, "Сейчас не ночь"
        p = self.players.get(user_id)
        if not p or not p.alive:
            return False, "Вы не в игре"
        if not p.role_info.has_night_action:
            return False, "У вас нет ночных действий"
        p.night_choice = target_id
        self._check_all_acted()
        return True, "✅ Выбор сохранён"

    async def handle_vote(self, user_id: int, target_id: int) -> tuple[bool, str]:
        if self.phase != Phase.VOTING:
            return False, "Голосование не идёт"
        p = self.players.get(user_id)
        if not p or not p.alive:
            return False, "Вы не в игре"
        if target_id == user_id:
            return False, "Нельзя голосовать за себя"
        if target_id != 0 and target_id not in self.players:
            return False, "Неверная цель"
        p.voted_for = target_id
        self._check_all_voted()
        return True, "✅ Голос учтён"

    async def handle_kamikaze(self, user_id: int, target_id: int) -> tuple[bool, str]:
        if self.kamikaze_event.is_set():
            return False, "Уже поздно"
        p = self.players.get(user_id)
        if not p or p.role != "kamikaze":
            return False, "Только Камикадзе"
        self.kamikaze_target = target_id
        self.kamikaze_event.set()
        return True, "💥 Выбор сохранён"