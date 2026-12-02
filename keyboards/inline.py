"""Клавиатуры."""
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from services.shop import SHOP_ITEMS


def shop_keyboard() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(
        text=f"{it['emoji']} {it['name']} — {it['price']} 💰",
        callback_data=f"buy:{it['id']}",
    )] for it in SHOP_ITEMS]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def confirm_purchase_keyboard(item_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Купить", callback_data=f"buyok:{item_id}")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="buycancel")],
    ])