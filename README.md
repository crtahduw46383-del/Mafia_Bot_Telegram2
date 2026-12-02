# Мафия Bot

Telegram-бот для игры в Мафию. См. инструкции в основной части.

## Быстрый старт

```bash
python -m venv venv
source venv/bin/activate     # Linux/macOS
# venv\Scripts\activate      # Windows
pip install -r requirements.txt
cp .env.example .env
# отредактируйте .env — вставьте BOT_TOKEN
python main.py