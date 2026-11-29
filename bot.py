import json
import os
from pathlib import Path
from difflib import SequenceMatcher

import google.generativeai as genai
from telegram import Update, InputMediaPhoto
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
PHOTOS_JSON = Path(__file__).parent / "photos.json"

_catalog = None
_gemini_model = None


def load_catalog():
    global _catalog
    if _catalog is None:
        with open(PHOTOS_JSON, encoding="utf-8") as f:
            _catalog = json.load(f)
    return _catalog


def get_gemini_model():
    global _gemini_model
    if _gemini_model is None and GEMINI_API_KEY:
        genai.configure(api_key=GEMINI_API_KEY)
        _gemini_model = genai.GenerativeModel("gemini-1.5-flash")
    return _gemini_model


def build_catalog_description():
    catalog = load_catalog()
    by_category = {}
    for item in catalog.values():
        by_category.setdefault(item["category"], []).append(item["name"])
    lines = []
    for cat, items in sorted(by_category.items()):
        lines.append(f"\n{cat}:")
        for name in sorted(items):
            lines.append(f"  - {name}")
    return "\n".join(lines)


SYSTEM_PROMPT = """Ты — помощник продавца украшений магазина «АХ ЧУДЕСНО».
Ты знаешь весь ассортимент украшений и помогаешь с любыми вопросами:
- подбор украшений по образу, цвету, поводу
- описание украшений по названию
- советы по уходу и подаче
- помощь при фасовке и инвентаризации
- ответы на вопросы покупателей

Отвечай кратко, по-русски, дружелюбно. Если спрашивают о конкретном украшении — опиши его на основе названия.

Текущий каталог украшений:
{catalog}
"""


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


def looks_like_search(text: str) -> bool:
    """Определяет — это поиск украшения или вопрос к ИИ."""
    text_lower = text.lower().strip()
    # Явные признаки вопроса
    question_words = ["что ", "как ", "какой", "какая", "какие", "какое", "какого",
                      "подбери", "посоветуй", "помоги", "расскажи", "чем отличается",
                      "подойдет", "подойдёт", "можно", "почему", "зачем", "когда",
                      "сколько", "где", "?", "опиши", "что лучше", "совет"]
    for word in question_words:
        if word in text_lower:
            return False
    return True


async def ask_ai(text: str, history: list) -> str:
    model = get_gemini_model()
    if not model:
        return "ИИ-помощник не настроен. Добавь GEMINI_API_KEY в переменные Railway."
    try:
        catalog_desc = build_catalog_description()
        system = SYSTEM_PROMPT.format(catalog=catalog_desc)

        # Строим историю для мультиходового диалога
        chat_history = []
        for role, msg in history[-10:]:  # последние 10 сообщений
            chat_history.append({"role": role, "parts": [msg]})

        chat = model.start_chat(history=chat_history)
        response = await chat.send_message_async(f"{system}\n\nВопрос: {text}")
        return response.text
    except Exception as e:
        return f"Ошибка ИИ: {e}"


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


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["history"] = []
    await update.message.reply_text(
        "Привет! Я помогу найти украшения и отвечу на любые вопросы.\n\n"
        "Напиши название украшения — покажу фото.\n"
        "Или задай любой вопрос — подскажу!\n\n"
        "Примеры:\n"
        "- спектр\n"
        "- что подойдет к черному платью?\n"
        "- подбери что-то серебристое\n"
        "- расскажи про Мятое золото\n\n"
        "/list — все украшения\n"
        "/clear — очистить историю диалога"
    )


async def clear_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["history"] = []
    await update.message.reply_text("История диалога очищена.")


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


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if not text:
        return

    if "history" not in context.user_data:
        context.user_data["history"] = []

    # Выбор из списка совпадений
    pending = context.user_data.get("pending_matches")
    if pending and text.isdigit():
        idx = int(text) - 1
        if 0 <= idx < len(pending):
            item = pending[idx]
            context.user_data.pop("pending_matches", None)
            await send_photos(update, item)
            return

    # Пробуем найти украшение
    matches = find_best_matches(text)
    is_search = looks_like_search(text)

    # Если явный поиск И есть хорошее совпадение — показываем фото
    if is_search and matches and matches[0][0] >= 0.8:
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
            await send_photos(update, best_item)
        return

    # Иначе — спрашиваем ИИ
    await update.message.chat.send_action("typing")
    history = context.user_data["history"]
    answer = await ask_ai(text, history)

    # Сохраняем в историю
    history.append(("user", text))
    history.append(("model", answer))
    context.user_data["history"] = history[-20:]

    await update.message.reply_text(answer)

    # Если ИИ упомянул украшение — предлагаем показать фото
    if matches and matches[0][0] >= 0.6:
        name = matches[0][2]["name"]
        await update.message.reply_text(
            f"Кстати, показать фото «{name}»? Напиши его название."
        )


def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN не задан!")
    app = Application.builder().token(BOT_TOKEN).job_queue(None).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("list", list_all))
    app.add_handler(CommandHandler("clear", clear_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    print("Бот с ИИ запущен!")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
