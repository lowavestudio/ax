import json
import os
from pathlib import Path
from difflib import SequenceMatcher

from telegram import Update, InputMediaPhoto
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
PHOTOS_JSON = Path(__file__).parent / "photos.json"

_catalog = None


def load_catalog():
    global _catalog
    if _catalog is None:
        with open(PHOTOS_JSON, encoding="utf-8") as f:
            _catalog = json.load(f)
    return _catalog


def similarity(a, b):
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def find_best_matches(query, top_n=5):
    catalog = load_catalog()
    query_lower = query.lower().strip()
    scored = []

    for key, item in catalog.items():
        name = item["name"].lower()
        clean_name = name
        for prefix in ["браслет ", "серьги ", "кольцо ", "кольца ", "подвеска ", "заколка ", "каафа ", "каафы "]:
            if clean_name.startswith(prefix):
                clean_name = clean_name[len(prefix):]
                break

        if query_lower in name or query_lower in clean_name:
            score = 1.0 + (1.0 if query_lower in (name, clean_name) else 0.5)
        else:
            score = max(similarity(query_lower, name), similarity(query_lower, clean_name))

        scored.append((score, key, item))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [(s, k, i) for s, k, i in scored if s > 0.3][:top_n]


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Привет! Напиши название украшения, и я покажу его фото.\n\n"
        "Например: Белый узелок или просто мятое золото\n\n"
        "/list — все украшения\n"
        "/help — помощь"
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Напиши название украшения (или его часть).\n\n"
        "Примеры:\n"
        "спектр -> Браслет Спектр\n"
        "мятое -> Серьги Мятое золото / серебро\n"
        "свобода -> Серьги Свобода серебро\n\n"
        "/list — полный список"
    )


async def list_all(update: Update, context: ContextTypes.DEFAULT_TYPE):
    catalog = load_catalog()
    by_category = {}
    for item in catalog.values():
        by_category.setdefault(item["category"], []).append(item["name"])

    text = "Все украшения:\n\n"
    for cat, items in sorted(by_category.items()):
        text += f"{cat}\n"
        for name in sorted(items):
            text += f"  - {name}\n"
        text += "\n"

    if len(text) > 4000:
        for i in range(0, len(text), 4000):
            await update.message.reply_text(text[i:i+4000])
    else:
        await update.message.reply_text(text)


async def send_photos(update, item):
    file_ids = item["file_ids"]
    name = item["name"]

    if not file_ids:
        await update.message.reply_text(f"Фото для {name} не найдены.")
        return

    await update.message.reply_text(f"{name} — {len(file_ids)} фото:")

    for i in range(0, len(file_ids), 10):
        batch = file_ids[i:i+10]
        if len(batch) == 1:
            await update.message.reply_photo(photo=batch[0])
        else:
            media = [InputMediaPhoto(media=fid) for fid in batch]
            await update.message.reply_media_group(media=media)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if not text:
        return

    pending = context.user_data.get("pending_matches")
    if pending and text.isdigit():
        idx = int(text) - 1
        if 0 <= idx < len(pending):
            item = pending[idx]
            context.user_data.pop("pending_matches", None)
            await send_photos(update, item)
            return

    matches = find_best_matches(text)

    if not matches:
        await update.message.reply_text(
            f"Не нашла '{text}'.\nПопробуй другое написание или /list"
        )
        return

    score, _, best_item = matches[0]

    if score >= 1.0:
        await send_photos(update, best_item)
        if len(matches) > 1:
            others = ", ".join(m[2]["name"] for m in matches[1:4])
            await update.message.reply_text(f"Также похожие: {others}")
    elif len(matches) > 1 and matches[1][0] > 0.5:
        lines = "\n".join(f"{i+1}. {m[2]['name']}" for i, m in enumerate(matches[:5]))
        await update.message.reply_text(
            f"Нашла несколько похожих:\n\n{lines}\n\nНапиши номер:"
        )
        context.user_data["pending_matches"] = [m[2] for m in matches[:5]]
    else:
        await update.message.reply_text(f"Нашла: {best_item['name']}")
        await send_photos(update, best_item)


def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN не задан!")

    app = Application.builder().token(BOT_TOKEN).job_queue(None).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("list", list_all))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    print("Бот запущен!")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
