"""Менеджер игровых комнат."""
from typing import Optional
from game.room import GameRoom, Phase


class GameManager:
    def __init__(self):
        self.rooms: dict[int, GameRoom] = {}

    def get_room(self, chat_id: int) -> Optional[GameRoom]:
        return self.rooms.get(chat_id)

    def add_room(self, room: GameRoom):
        self.rooms[room.chat_id] = room

    def remove_room(self, chat_id: int):
        self.rooms.pop(chat_id, None)

    def has_active(self, chat_id: int) -> bool:
        room = self.rooms.get(chat_id)
        return room is not None and room.phase != Phase.ENDED


game_manager = GameManager()