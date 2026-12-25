from asyncio import run
from aiogram import Bot
import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")


#  --- код для тестирования работы aiogram / telegramAPI. При успехе - пришлет юзернейм бота

async def main():
    bot = Bot(token=BOT_TOKEN)

    try:
        me = await bot.get_me()
        print(me.username)

    finally:
        await bot.session.close()


if __name__ == "__main__":
    run(main())
