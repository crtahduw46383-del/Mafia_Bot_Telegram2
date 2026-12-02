"""Обработчики личных сообщений."""
from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery

import database
from game.manager import game_manager
from keyboards.inline import shop_keyboard, confirm_purchase_keyboard
from services.shop import SHOP_ITEMS, get_item
from config import REWARD_DAILY

router = Router()
router.message.filter(F.chat.type == "private")
router.callback_query.filter(F.message.chat.type == "private")


@router.message(Command("start"))
async def cmd_start(message: Message):
    await database.ensure_user(message.from_user.id, message.from_user.username or message.from_user.full_name)
    await message.answer(
        "👋 <b>Добро пожаловать в Мафию!</b>\n\n"
        "Добавьте меня в группу, дайте права администратора "
        "(удаление сообщений) и введите /mafia — начнём игру!\n\n"
        "Все роли и голосования приходят сюда, в личные сообщения."
    )


@router.message(Command("balance"))
async def cmd_balance(message: Message):
    await database.ensure_user(message.from_user.id, message.from_user.username or "")
    u = await database.get_user(message.from_user.id)
    await message.answer(f"💰 Ваш баланс: <b>{u['balance']}</b> монет.")


@router.message(Command("profile"))
async def cmd_profile(message: Message):
    await database.ensure_user(message.from_user.id, message.from_user.username or "")
    u = await database.get_user(message.from_user.id)
    inv = await database.get_inventory(message.from_user.id)
    inv_text = "\n".join(f"• {get_item(i['item_id'])['name']} × {i['quantity']}"
                         for i in inv if get_item(i['item_id'])) or "<i>пусто</i>"
    await message.answer(
        f"👤 <b>Профиль {u['username']}</b>\n\n"
        f"💰 Баланс: <b>{u['balance']}</b>\n"
        f"⭐ Уровень: <b>{u['level']}</b> (XP: {u['experience']})\n"
        f"🎮 Сыграно игр: <b>{u['games_played']}</b>\n"
        f"🏆 Побед: <b>{u['wins']}</b>\n"
        f"❌ Поражений: <b>{u['losses']}</b>\n"
        f"💚 Выживаний: <b>{u['survival_count']}</b>\n\n"
        f"🎒 <b>Инвентарь:</b>\n{inv_text}"
    )


@router.message(Command("top"))
async def cmd_top(message: Message):
    rows = await database.get_top(10)
    lines = ["🏆 <b>Топ игроков</b>", ""]
    for i, r in enumerate(rows, 1):
        lines.append(f"{i}. {r['username']} — {r['balance']} 💰 (ур. {r['level']})")
    await message.answer("\n".join(lines) if rows else "Пока никого нет.")


@router.message(Command("daily"))
async def cmd_daily(message: Message):
    await database.ensure_user(message.from_user.id, message.from_user.username or "")
    ok = await database.try_daily(message.from_user.id)
    if ok:
        await message.answer(f"🎁 Ежедневная награда: <b>+{REWARD_DAILY}</b> монет!")
    else:
        await message.answer("⏳ Вы уже получали награду. Попробуйте позже.")


@router.message(Command("shop"))
async def cmd_shop(message: Message):
    await message.answer(
        "🛒 <b>МАГАЗИН</b>\n\nВыберите предмет:",
        reply_markup=shop_keyboard(),
    )


@router.callback_query(F.data.startswith("buy:"))
async def cb_buy(cb: CallbackQuery):
    item_id = cb.data.split(":", 1)[1]
    item = get_item(item_id)
    if not item:
        await cb.answer("Неизвестный предмет", show_alert=True)
        return
    await cb.message.edit_text(
        f"{item['emoji']} <b>{item['name']}</b>\n\n{item['description']}\n\n"
        f"Цена: <b>{item['price']}</b> 💰",
        reply_markup=confirm_purchase_keyboard(item_id),
    )
    await cb.answer()


@router.callback_query(F.data == "buycancel")
async def cb_buy_cancel(cb: CallbackQuery):
    await cb.message.edit_text("🛒 <b>МАГАЗИН</b>\n\nВыберите предмет:", reply_markup=shop_keyboard())
    await cb.answer("Отменено")


@router.callback_query(F.data.startswith("buyok:"))
async def cb_buy_ok(cb: CallbackQuery):
    item_id = cb.data.split(":", 1)[1]
    item = get_item(item_id)
    if not item:
        await cb.answer("Неизвестный предмет", show_alert=True)
        return
    await database.ensure_user(cb.from_user.id, cb.from_user.username or "")
    u = await database.get_user(cb.from_user.id)
    if u["balance"] < item["price"]:
        await cb.answer("❌ Недостаточно монет", show_alert=True)
        return
    await database.add_balance(cb.from_user.id, -item["price"])
    await database.add_item(cb.from_user.id, item_id, 1)
    await cb.message.edit_text(f"✅ Куплено: {item['emoji']} <b>{item['name']}</b>")
    await cb.answer("Покупка успешна")


@router.message(Command("inventory"))
async def cmd_inv(message: Message):
    await database.ensure_user(message.from_user.id, message.from_user.username or "")
    inv = await database.get_inventory(message.from_user.id)
    if not inv:
        await message.answer("🎒 Инвентарь пуст.")
        return
    lines = ["🎒 <b>Инвентарь</b>", ""]
    for i in inv:
        item = get_item(i["item_id"])
        if item:
            lines.append(f"{item['emoji']} {item['name']} × {i['quantity']}")
    await message.answer("\n".join(lines))


# ---------- Игровые действия ----------

@router.callback_query(F.data.startswith("na:"))
async def cb_night_action(cb: CallbackQuery, bot: Bot):
    _, chat_id_s, target_s = cb.data.split(":")
    chat_id = int(chat_id_s)
    target_id = int(target_s)
    room = game_manager.get_room(chat_id)
    if not room:
        await cb.answer("Игра не найдена", show_alert=True)
        return
    ok, msg = await room.handle_night_choice(cb.from_user.id, target_id)
    if not ok:
        await cb.answer(msg, show_alert=True)
        return
    try:
        await cb.message.edit_text(f"✅ Выбор сохранён: {msg}", reply_markup=None)
    except Exception:
        pass
    await cb.answer(msg)


@router.callback_query(F.data.startswith("vt:"))
async def cb_vote(cb: CallbackQuery, bot: Bot):
    _, chat_id_s, target_s = cb.data.split(":")
    chat_id = int(chat_id_s)
    target_id = int(target_s)
    room = game_manager.get_room(chat_id)
    if not room:
        await cb.answer("Игра не найдена", show_alert=True)
        return
    ok, msg = await room.handle_vote(cb.from_user.id, target_id)
    if not ok:
        await cb.answer(msg, show_alert=True)
        return
    try:
        await cb.message.edit_text("✅ Голос учтён. Можно изменить до конца голосования.", reply_markup=None)
    except Exception:
        pass
    await cb.answer(msg)


@router.callback_query(F.data.startswith("km:"))
async def cb_kamikaze(cb: CallbackQuery, bot: Bot):
    _, chat_id_s, target_s = cb.data.split(":")
    chat_id = int(chat_id_s)
    target_id = int(target_s)
    room = game_manager.get_room(chat_id)
    if not room:
        await cb.answer("Игра не найдена", show_alert=True)
        return
    ok, msg = await room.handle_kamikaze(cb.from_user.id, target_id)
    if not ok:
        await cb.answer(msg, show_alert=True)
        return
    try:
        await cb.message.edit_text("💥 Выбор сохранён.", reply_markup=None)
    except Exception:
        pass
    await cb.answer(msg)


@router.callback_query(F.data.startswith("gv:"))
async def cb_group_vote_prompt(cb: CallbackQuery, bot: Bot):
    # Кнопка в группе — просто перенаправляем в ЛС
    chat_id = int(cb.data.split(":")[1])
    room = game_manager.get_room(chat_id)
    if not room:
        await cb.answer("Игра не найдена", show_alert=True)
        return
    p = room.players.get(cb.from_user.id)
    if not p or not p.alive:
        await cb.answer("Вы не участвуете или выбыли", show_alert=True)
        return
    from game.room import Phase
    if room.phase != Phase.VOTING:
        await cb.answer("Голосование ещё не началось", show_alert=True)
        return
    try:
        await bot.send_message(
            cb.from_user.id,
            "🗳 Голосование идёт. Проверьте личные сообщения от бота.",
        )
        await cb.answer("Отправил список в ЛС")
    except Exception:
        await cb.answer("Сначала откройте ЛС с ботом и нажмите /start", show_alert=True)


@router.message(Command("stats"))
async def cmd_stats(message: Message):
    u = await database.get_user(message.from_user.id)
    if not u:
        await message.answer("Сначала /start в ЛС.")
        return
    await message.answer(
        f"📊 {u['username']}: побед {u['wins']}, поражений {u['losses']}, "
        f"игр {u['games_played']}, баланс {u['balance']} 💰"
    )