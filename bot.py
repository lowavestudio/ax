import json
import os
from pathlib import Path
from difflib import SequenceMatcher

import httpx
from telegram import Update, InputMediaPhoto
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
AGENT_ROUTER_API_KEY = os.environ.get("AGENT_ROUTER_API_KEY", "")
AI_API_KEY = os.environ.get("AI_API_KEY", "") or AGENT_ROUTER_API_KEY or GROQ_API_KEY
AI_BASE_URL = os.environ.get(
    "AI_BASE_URL",
    "https://agentrouter.org/v1" if AGENT_ROUTER_API_KEY else "https://api.groq.com/openai/v1",
).rstrip("/")
AI_MODEL = os.environ.get("AI_MODEL", "llama-3.1-8b-instant")
PHOTOS_JSON = Path(__file__).parent / "photos.json"

_catalog = None


def load_catalog():
    global _catalog
    if _catalog is None:
        with open(PHOTOS_JSON, encoding="utf-8") as f:
            _catalog = json.load(f)
    return _catalog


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
- создание готовых текстов для Instagram
- советы по уходу и подаче
- помощь при фасовке и инвентаризации
- ответы на вопросы покупателей

Отвечай кратко, по-русски, дружелюбно. Если спрашивают о конкретном украшении — используй контекст выбранного товара.
Не выдумывай цену, материал, размеры, наличие или свойства, которых нет в контексте.
Если точных характеристик нет, описывай только визуальное настроение и образ, который можно создать с украшением, и не выдавай это за факт.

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


def find_product_in_request(text):
    """Ищет товар, если пользователь написал его внутри длинной фразы."""
    query = text.lower().strip()
    catalog = load_catalog()
    direct = []
    for key, item in catalog.items():
        name = item["name"].lower()
        if name in query:
            direct.append((2.0 + len(name) / 1000, key, item))
            continue
        words = name.split(maxsplit=1)
        short_name = words[1] if len(words) == 2 else name
        if len(short_name) >= 5 and short_name in query:
            direct.append((1.5 + len(short_name) / 1000, key, item))
    if direct:
        direct.sort(key=lambda match: match[0], reverse=True)
        return direct[:5]
    return find_best_matches(text)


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


def product_context(matches):
    if not matches:
        return "Товар из каталога не определён. Не приписывай ответ конкретному товару."
    _, _, item = matches[0]
    return (
        f"Выбранный товар: {item['name']}\n"
        f"Категория: {item['category']}\n"
        f"Фотографий в каталоге: {len(item.get('file_ids', []))}\n"
        "Другие характеристики товара в базе не указаны."
    )


def offline_content(matches, task):
    """Полезный fallback: работает даже до добавления ключа внешнего ИИ."""
    if task == "hashtags":
        if not matches:
            return "#украшения #аксессуары #стиль #мода #образ #подарок #ахчудесно"
        _, _, item = matches[0]
        name = item["name"].lower().replace(" ", "")
        category = item["category"].lower().replace(" ", "")
        return (
            f"#{name} #{category} #украшения #аксессуары #стиль "
            "#мода #образ #подарок #ахчудесно"
        )
    if task == "translate":
        return (
            "Для перевода на английский нужен GROQ_API_KEY. "
            "Добавь бесплатный ключ в Railway Variables — после этого команда /en будет работать."
        )
    if not matches:
        return (
            "Чтобы создать текст по товару, напиши его название из каталога.\n"
            "Например: /describe Мятое золото"
        )
    _, _, item = matches[0]
    name = item["name"]
    category = item["category"].lower()
    if task == "instagram":
        return (
            f"{name}\n\n"
            f"Украшение, которое добавляет образу характер и завершающий акцент. "
            f"Выбирайте {category} под настроение, сочетайте с любимыми вещами "
            "и создавайте свой особенный образ.\n\n"
            "Напишите нам, чтобы узнать подробности и посмотреть фото.\n\n"
            "#украшения #аксессуары #стиль #образ #ахчудесно"
        )
    return (
        f"{name} — выразительное украшение из категории «{category}».\n\n"
        "Оно поможет расставить акценты в образе и подчеркнуть индивидуальный стиль. "
        "Точные характеристики, цену и наличие можно уточнить у продавца."
    )


async def ask_ai(text: str, history: list, matches=None, task="general") -> str:
    if not AI_API_KEY:
        return offline_content(matches, task)
    try:
        catalog_desc = build_catalog_description()
        task_instructions = {
            "description": (
                "Подготовь продающее описание товара: заголовок, 2 коротких абзаца "
                "и аккуратный призыв к действию. Не добавляй неподтверждённые характеристики."
            ),
            "instagram": (
                "Подготовь готовый текст поста для Instagram: цепляющий заголовок, "
                "основной текст до 1200 знаков, призыв к действию и 5–8 уместных хэштегов. "
                "Не используй Markdown и не выдумывай цену или состав."
            ),
            "hashtags": (
                "Создай 15 релевантных хэштегов для продвижения товара. "
                "Выведи только хэштеги через пробел, без пояснений. "
                "Используй русский язык, название товара и тематику украшений."
            ),
            "translate": (
                "Переведи текст пользователя на естественный английский язык. "
                "Сохрани рекламный стиль, название товара и смысл. "
                "Не добавляй новых характеристик и верни только перевод."
            ),
            "general": "Ответь на вопрос по существу и предложи практичный следующий шаг.",
        }
        system = (
            SYSTEM_PROMPT.format(catalog=catalog_desc)
            + "\n\nКонтекст выбранного товара:\n"
            + product_context(matches or [])
            + "\n\nЗадача:\n"
            + task_instructions.get(task, task_instructions["general"])
        )

        messages = [{"role": "system", "content": system}]
        for role, msg in history[-10:]:
            messages.append({"role": "assistant" if role == "model" else role, "content": msg})
        messages.append({"role": "user", "content": text})

        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(
                f"{AI_BASE_URL}/chat/completions",
                headers={
                    "Authorization": f"Bearer {AI_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": AI_MODEL,
                    "messages": messages,
                    "max_tokens": 512,
                    "temperature": 0.7,
                },
            )
            response.raise_for_status()
            data = response.json()
        return data["choices"][0]["message"]["content"]
    except Exception as e:
        return "Не удалось связаться с ИИ. Попробуй ещё раз позже.\n\n" + offline_content(matches, task)


async def content_command(update: Update, context: ContextTypes.DEFAULT_TYPE, task: str):
    argument = " ".join(context.args).strip()
    command = {
        "description": "/describe",
        "instagram": "/instagram",
        "hashtags": "/hashtags",
    }.get(task, "/describe")
    if not argument:
        await update.message.reply_text(
            f"Напиши название товара после команды, например:\n{command} Мятое золото"
        )
        return
    matches = find_product_in_request(argument)
    if not matches or matches[0][0] < 0.6:
        await update.message.reply_text(
            "Не нашла такой товар в каталоге. Проверь название или используй /list."
        )
        return
    await update.message.chat.send_action("typing")
    await update.message.reply_text(await ask_ai(argument, [], matches=matches, task=task))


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
        "/describe Товар — описание товара\n"
        "/instagram Товар — пост для Instagram\n"
        "/hashtags Товар — хэштеги\n"
        "/en Текст — перевод на английский\n"
        "/clear — очистить историю диалога"
    )


async def clear_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["history"] = []
    await update.message.reply_text("История диалога очищена.")


async def describe_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await content_command(update, context, "description")


async def instagram_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await content_command(update, context, "instagram")


async def hashtags_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await content_command(update, context, "hashtags")


async def translate_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = " ".join(context.args).strip()
    if not text:
        await update.message.reply_text(
            "Напиши текст после команды, например:\n"
            "/en Нежные серьги для особенного образа"
        )
        return
    matches = find_product_in_request(text)
    if not matches or matches[0][0] < 1.5:
        matches = []
    await update.message.chat.send_action("typing")
    await update.message.reply_text(
        await ask_ai(text, [], matches=matches, task="translate")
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
    matches = find_product_in_request(text)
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
    lower_text = text.lower()
    task = "translate" if any(word in lower_text for word in (
        "переведи", "перевод", "на английский", "английский", "translate"
    )) else "hashtags" if any(word in lower_text for word in (
        "хэштег", "хештег", "hashtags"
    )) else "instagram" if any(word in lower_text for word in (
        "instagram", "инстаграм", "инсту", "пост", "публикац"
    )) else "description" if any(word in lower_text for word in (
        "описание", "опиши товар", "карточк"
    )) else "general"
    if task == "translate" and (not matches or matches[0][0] < 1.5):
        matches = []
    answer = await ask_ai(text, history, matches=matches, task=task)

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
    app.add_handler(CommandHandler("describe", describe_cmd))
    app.add_handler(CommandHandler("instagram", instagram_cmd))
    app.add_handler(CommandHandler("hashtags", hashtags_cmd))
    app.add_handler(CommandHandler("en", translate_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    print("Бот с ИИ запущен!")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
