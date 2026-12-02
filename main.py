"""Точка входа."""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, BotCommandScopeDefault

from config import BOT_TOKEN
import database
from handlers import group, private


async def set_commands(bot: Bot):
    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Регистрация"),
            BotCommand(command="mafia", description="Начать игру (в группе)"),
            BotCommand(command="profile", description="Профиль"),
            BotCommand(command="balance", description="Баланс"),
            BotCommand(command="daily", description="Ежедневная награда"),
            BotCommand(command="shop", description="Магазин"),
            BotCommand(command="top", description="Топ игроков"),
            BotCommand(command="help", description="Помощь"),
        ],
        scope=BotCommandScopeDefault(),
    )


async def main():
    logging.basicConfig(level=logging.INFO)
    await database.init()
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.include_router(private.router)
    dp.include_router(group.router)
    await set_commands(bot)
    print("🤖 Бот запущен")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await database.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())