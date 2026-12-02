"""Магазин предметов."""
SHOP_ITEMS = [
    {
        "id": "shield",
        "emoji": "🛡",
        "name": "Защита",
        "description": "Одноразовый щит в игре (пассивный).",
        "price": 200,
    },
    {
        "id": "avatar",
        "emoji": "🎭",
        "name": "Смена аватара",
        "description": "Косметическая смена игрового стиля.",
        "price": 150,
    },
    {
        "id": "color_nick",
        "emoji": "🎨",
        "name": "Цветной ник",
        "description": "Ваш ник будет отображаться цветом.",
        "price": 250,
    },
    {
        "id": "vip",
        "emoji": "💎",
        "name": "VIP-статус",
        "description": "Отдельный статус в профиле.",
        "price": 1000,
    },
]


def get_item(item_id: str):
    for it in SHOP_ITEMS:
        if it["id"] == item_id:
            return it
    return None