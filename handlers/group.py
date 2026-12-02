"""Обработчики для групп."""
from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery

from game.manager import game_manager
from game.room import GameRoom, Phase
from game.roles import ROLES
from config import MIN_PLAYERS

router = Router()
router.message.filter(F.chat.type.in_({"group", "supergroup"}))
router.callback_query.filter(F.message.chat.type.in_({"group", "supergroup"}))


async def _is_admin(bot: Bot, chat_id: int, user_id: int) -> bool:
    try:
        m = await bot.get_chat_member(chat_id, user_id)
        return m.status in ("administrator", "creator")
    except Exception:
        return False


@router.message(Command("mafia"))
async def cmd_mafia(message: Message, bot: Bot):
    chat_id = message.chat.id
    if game_manager.has_active(chat_id):
        await message.answer("⚠️ Игра уже идёт в этом чате.")
        return
    if not await _is_admin(bot, chat_id, message.from_user.id):
        await message.answer("❌ Только администраторы могут начать игру.")
        return

    game_manager.remove_room(chat_id)
    room = GameRoom(bot, chat_id, message.from_user.id)
    import time as _t
    room.registration_deadline = _t.time() + room.settings["registration_time"]
    game_manager.add_room(room)

    msg = await message.answer(
        room.build_registration_text(), reply_markup=room.registration_keyboard(),
    )
    room.registration_msg_id = msg.message_id
    import asyncio
    asyncio.create_task(_registration_ticker(room))


async def _registration_ticker(room: GameRoom):
    import asyncio, time as _t
    from aiogram.exceptions import TelegramBadRequest
    try:
        while room.phase == Phase.REGISTRATION:
            await asyncio.sleep(5)
            if room.phase != Phase.REGISTRATION:
                break
            remaining = int(room.registration_deadline - _t.time())
            if remaining <= 0:
                if len(room.players) >= MIN_PLAYERS:
                    await room.start_game()
                else:
                    await room.bot.send_message(
                        room.chat_id,
                        "⏰ Время регистрации истекло. Недостаточно игроков.",
                    )
                    room.phase = Phase.ENDED
                    game_manager.remove_room(room.chat_id)
                break
            try:
                await room.bot.edit_message_text(
                    chat_id=room.chat_id, message_id=room.registration_msg_id,
                    text=room.build_registration_text(),
                    reply_markup=room.registration_keyboard(),
                )
            except TelegramBadRequest:
                pass
    except asyncio.CancelledError:
        pass


@router.callback_query(F.data.startswith("join:"))
async def on_join(cb: CallbackQuery, bot: Bot):
    chat_id = int(cb.data.split(":")[1])
    room = game_manager.get_room(chat_id)
    if not room or room.phase != Phase.REGISTRATION:
        await cb.answer("Регистрация закрыта", show_alert=True)
        return
    if cb.from_user.id in room.players:
        await cb.answer("Вы уже в игре", show_alert=True)
        return
    # Проверяем доступность ЛС
    try:
        await bot.send_message(cb.from_user.id, "✅ Вы присоединились к игре «Мафия»!")
    except Exception:
        await cb.answer(
            "❌ Сначала откройте личный чат с ботом и нажмите /start!",
            show_alert=True,
        )
        return
    name = cb.from_user.username or cb.from_user.full_name
    if not room.add_player(cb.from_user.id, name):
        await cb.answer("Игра заполнена", show_alert=True)
        return
    await cb.answer("Вы присоединились!")
    try:
        await bot.edit_message_text(
            chat_id=chat_id, message_id=room.registration_msg_id,
            text=room.build_registration_text(),
            reply_markup=room.registration_keyboard(),
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("leave:"))
async def on_leave(cb: CallbackQuery, bot: Bot):
    chat_id = int(cb.data.split(":")[1])
    room = game_manager.get_room(chat_id)
    if not room or room.phase != Phase.REGISTRATION:
        await cb.answer("Регистрация закрыта", show_alert=True)
        return
    if room.remove_player(cb.from_user.id):
        await cb.answer("Вы покинули игру")
    else:
        await cb.answer("Вас нет в игре", show_alert=True)
        return
    try:
        await bot.edit_message_text(
            chat_id=chat_id, message_id=room.registration_msg_id,
            text=room.build_registration_text(),
            reply_markup=room.registration_keyboard(),
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("start:"))
async def on_start(cb: CallbackQuery, bot: Bot):
    chat_id = int(cb.data.split(":")[1])
    room = game_manager.get_room(chat_id)
    if not room or room.phase != Phase.REGISTRATION:
        await cb.answer("Игра уже начата", show_alert=True)
        return
    is_host = cb.from_user.id == room.host_id
    is_admin = await _is_admin(bot, chat_id, cb.from_user.id)
    if not (is_host or is_admin):
        await cb.answer("Только организатор или админ", show_alert=True)
        return
    if len(room.players) < MIN_PLAYERS:
        await cb.answer(f"Нужно минимум {MIN_PLAYERS} игроков", show_alert=True)
        return
    await cb.answer("Запускаем...")
    await room.start_game()


@router.message(Command("stopgame"))
async def cmd_stop(message: Message, bot: Bot):
    if not await _is_admin(bot, message.chat.id, message.from_user.id):
        await message.answer("❌ Только администратор.")
        return
    room = game_manager.get_room(message.chat.id)
    if not room:
        await message.answer("Активной игры нет.")
        return
    room.phase = Phase.ENDED
    game_manager.remove_room(message.chat.id)
    await message.answer("🛑 Игра остановлена.")


@router.message(Command("roles"))
async def cmd_roles(message: Message):
    lines = ["🎭 <b>Роли в игре</b>", ""]
    for r in ROLES.values():
        lines.append(f"{r.emoji} <b>{r.name}</b> — {r.description}")
        lines.append("")
    await message.answer("\n".join(lines))


@router.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(
        "🎭 <b>Мафия — помощь</b>\n\n"
        "<b>Команды группы:</b>\n"
        "/mafia — создать игру\n"
        "/stopgame — остановить игру\n"
        "/roles — список ролей\n"
        "/stats — ваша статистика\n"
        "/help — помощь\n\n"
        "<b>Команды в ЛС с ботом:</b>\n"
        "/start — регистрация в боте\n"
        "/balance — баланс\n"
        "/profile — профиль\n"
        "/daily — ежедневная награда\n"
        "/top — рейтинг\n"
        "/shop — магазин\n"
        "/inventory — инвентарь\n\n"
        "⚠️ Чтобы получать роли в ЛС, откройте личный чат с ботом и нажмите /start."
    )


# Удаление сообщений во время ночи
@router.message()
async def night_filter(message: Message, bot: Bot):
    room = game_manager.get_room(message.chat.id)
    if not room or room.phase != Phase.NIGHT:
        return
    if not message.from_user:
        return
    if await _is_admin(bot, message.chat.id, message.from_user.id):
        return
    try:
        await message.delete()
    except Exception:
        return
    try:
        await bot.send_message(
            message.from_user.id,
            "🌙 Ночь — в группе запрещено писать. Пожалуйста, соблюдайте тишину.",
        )
    except Exception:
        pass