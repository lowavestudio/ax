"""
Дозагружает пропущенные украшения (с проблемными фото).
Проблемные фото отправляет как документы вместо фото.
"""

import json
import asyncio
from pathlib import Path
from telegram import Bot, InputMediaPhoto, InputMediaDocument

BOT_TOKEN = "9128598004:AAFRI9K7-RkiNHvMCPgHZki6CokNlWl2HTU"
PHOTOS_ROOT = Path("C:/Users/Lowav/OneDrive/Desktop/АХ ЧУДЕСНО")
OUTPUT_FILE = Path("C:/Users/Lowav/Projects/ax_deploy/photos.json")
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
UPLOAD_CHAT_ID = 6835854313


def get_all_folders():
    folders = []
    for category in PHOTOS_ROOT.iterdir():
        if category.is_dir():
            for item in category.iterdir():
                if item.is_dir():
                    folders.append((category.name, item))
    return folders


async def send_photo_safe(bot, chat_id, img_path):
    """Отправляет фото, при ошибке размеров — как документ."""
    try:
        with open(img_path, "rb") as f:
            msg = await bot.send_photo(chat_id=chat_id, photo=f)
        return msg.photo[-1].file_id
    except Exception:
        with open(img_path, "rb") as f:
            msg = await bot.send_document(chat_id=chat_id, document=f)
        return msg.document.file_id


async def send_group_safe(bot, chat_id, images):
    """Отправляет группу фото, при ошибке — по одному."""
    file_ids = []
    try:
        media = []
        for img in images:
            with open(img, "rb") as f:
                media.append(InputMediaPhoto(media=f.read()))
        msgs = await bot.send_media_group(chat_id=chat_id, media=media)
        for m in msgs:
            if m.photo:
                file_ids.append(m.photo[-1].file_id)
        return file_ids
    except Exception:
        # Шлём по одному
        for img in images:
            fid = await send_photo_safe(bot, chat_id, img)
            file_ids.append(fid)
            await asyncio.sleep(0.3)
        return file_ids


async def main():
    # Загружаем уже готовый JSON
    with open(OUTPUT_FILE, encoding="utf-8") as f:
        result = json.load(f)

    already_loaded = set(v["name"] for v in result.values())

    bot = Bot(token=BOT_TOKEN)
    all_folders = get_all_folders()
    missing = [(cat, folder) for cat, folder in all_folders if folder.name not in already_loaded]

    print(f"Пропущено: {len(missing)} украшений")

    for i, (category, folder) in enumerate(missing, 1):
        images = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS]
        if not images:
            print(f"[{i}/{len(missing)}] {folder.name} — нет фото, пропускаю")
            continue

        print(f"[{i}/{len(missing)}] Загружаю: {folder.name} ({len(images)} фото)...")

        try:
            if len(images) == 1:
                file_ids = [await send_photo_safe(bot, UPLOAD_CHAT_ID, images[0])]
            else:
                file_ids = await send_group_safe(bot, UPLOAD_CHAT_ID, images)

            key = f"{category}/{folder.name}"
            result[key] = {
                "name": folder.name,
                "category": category,
                "file_ids": file_ids
            }
            print(f"  OK — {len(file_ids)} file_id сохранено")
            await asyncio.sleep(0.5)
        except Exception as e:
            print(f"  ОШИБКА: {e}")
            await asyncio.sleep(2)

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"\nГотово! Итого в каталоге: {len(result)} украшений.")


if __name__ == "__main__":
    asyncio.run(main())
