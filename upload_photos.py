"""
Скрипт для одноразовой загрузки всех фото в Telegram.
Запусти один раз — он сохранит все file_id в photos.json.
"""

import json
import asyncio
from pathlib import Path
from telegram import Bot, InputMediaPhoto

BOT_TOKEN = "9128598004:AAFRI9K7-RkiNHvMCPgHZki6CokNlWl2HTU"
PHOTOS_ROOT = Path("C:/Users/Lowav/OneDrive/Desktop/АХ ЧУДЕСНО")
OUTPUT_FILE = Path("C:/Users/Lowav/Projects/ax_deploy/photos.json")
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}

# Укажи свой Telegram user_id (чтобы узнать — напиши боту /start и посмотри в логах,
# или найди через @userinfobot). Фото будут отправлены тебе в личку и удалены.
# Временный чат для загрузки — можно указать свой chat_id или создать приватный канал.
UPLOAD_CHAT_ID = 6835854313


async def get_chat_id(bot: Bot) -> int:
    updates = await bot.get_updates(limit=10)
    for u in reversed(updates):
        if u.message:
            return u.message.chat_id
    raise RuntimeError("Не найден chat_id. Напиши боту /start в Telegram и запусти скрипт снова.")


async def main():
    bot = Bot(token=BOT_TOKEN)
    
    chat_id = UPLOAD_CHAT_ID

    result = {}
    
    categories = sorted([d for d in PHOTOS_ROOT.iterdir() if d.is_dir()])
    total_folders = sum(1 for c in categories for d in c.iterdir() if d.is_dir())
    done = 0

    for category in categories:
        for item_folder in sorted(category.iterdir()):
            if not item_folder.is_dir():
                continue
            
            done += 1
            images = [
                f for f in item_folder.iterdir()
                if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS
            ]
            if not images:
                print(f"[{done}/{total_folders}] {item_folder.name} — нет фото, пропускаю")
                continue

            print(f"[{done}/{total_folders}] Загружаю: {item_folder.name} ({len(images)} фото)...")
            
            file_ids = []
            try:
                if len(images) == 1:
                    with open(images[0], "rb") as f:
                        msg = await bot.send_photo(chat_id=chat_id, photo=f)
                    file_ids.append(msg.photo[-1].file_id)
                else:
                    media = []
                    for img in images:
                        with open(img, "rb") as f:
                            media.append(InputMediaPhoto(media=f.read()))
                    msgs = await bot.send_media_group(chat_id=chat_id, media=media)
                    for m in msgs:
                        if m.photo:
                            file_ids.append(m.photo[-1].file_id)
                
                key = f"{category.name}/{item_folder.name}"
                result[key] = {
                    "name": item_folder.name,
                    "category": category.name,
                    "file_ids": file_ids
                }
                await asyncio.sleep(0.5)  # чтобы не получить flood limit
            except Exception as e:
                print(f"  ОШИБКА: {e}")
                await asyncio.sleep(2)

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    
    print(f"\nГотово! Загружено {len(result)} украшений.")
    print(f"Сохранено в: {OUTPUT_FILE}")


if __name__ == "__main__":
    asyncio.run(main())
