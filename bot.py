import os
import threading
from datetime import datetime, timedelta
from flask import Flask
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes
)

# --- Токен бота ---
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "ВСТАВЬТЕ_СЮДА_ВАШ_ТОКЕН")

# --- Инструкции ---
INSTRUCTIONS = {
    "yandex_plus": {
        "name": "Яндекс Плюс",
        "text": (
            "📌 <b>Яндекс Плюс</b>\n\n"
            "1. Зайдите на сайт plus.yandex.ru и авторизуйтесь.\n"
            "2. Нажмите «Меню» → «Управление Плюсом».\n"
            "3. Найдите активную подписку и нажмите «Отключить».\n"
            "4. Подтвердите отмену — дойдите до экрана «Вы отменили подписку».\n\n"
            "💡 Если подписка оформлена через App Store, отменяйте её в настройках Apple ID → Подписки."
        ),
    },
    "kinopoisk": {
        "name": "Кинопоиск",
        "text": (
            "📌 <b>Кинопоиск</b>\n\n"
            "1. Войдите в личный профиль на сайте Кинопоиска.\n"
            "2. Перейдите в «Настройки» → «Управление подпиской».\n"
            "3. Найдите свою подписку и нажмите «Отключить опцию».\n\n"
            "💡 Также можно зайти в passport.yandex.ru/profile/subscriptions и отменить автопродление там."
        ),
    },
    "ivi": {
        "name": "Иви (ivi)",
        "text": (
            "📌 <b>Иви</b>\n\n"
            "1. Откройте приложение Иви или зайдите в личный кабинет.\n"
            "2. Перейдите в раздел «Профиль» → «Подписки».\n"
            "3. Нажмите «Все подписки» → «Управлять».\n"
            "4. Выберите «Выйти из подписки» и отключите автопродление.\n\n"
            "💡 Если кнопки нет в приложении, зайдите через браузер на компьютере."
        ),
    },
    "okko": {
        "name": "Okko",
        "text": (
            "📌 <b>Okko</b>\n\n"
            "1. Зайдите в личный кабинет Okko через браузер.\n"
            "2. Найдите раздел «Мои подписки».\n"
            "3. Отключите автопродление.\n\n"
            "💡 Если оплата привязана к карте напрямую, проверьте регулярные платежи в банковском приложении."
        ),
    },
    "wink": {
        "name": "Wink",
        "text": (
            "📌 <b>Wink</b>\n\n"
            "1. Зайдите в личный кабинет Wink через браузер.\n"
            "2. Найдите раздел «Подписки» или «Аккаунт».\n"
            "3. Отключите автопродление.\n\n"
            "💡 Управление также может быть в настройках аккаунта магазина приложений (Samsung Account, LG Account)."
        ),
    },
    "sberprime": {
        "name": "СберПрайм",
        "text": (
            "📌 <b>СберПрайм</b>\n\n"
            "1. Откройте приложение «Сбербанк Онлайн».\n"
            "2. Перейдите в «Сервисы» → «Подписки».\n"
            "3. Выберите «Отключить после окончания пробного периода» или «Не продлевать».\n\n"
            "💡 Также можно в приложении СберПрайм нажать на имя → «Управление подпиской» → отключить автопродление."
        ),
    },
}

# --- Flask-заглушка для Render ---
app = Flask(__name__)

@app.route("/")
def home():
    return "Bot is running."

def run_flask():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

# --- Клавиатуры ---
def main_menu_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Яндекс Плюс", callback_data="yandex_plus")],
        [InlineKeyboardButton("Кинопоиск", callback_data="kinopoisk")],
        [InlineKeyboardButton("Иви", callback_data="ivi")],
        [InlineKeyboardButton("Okko", callback_data="okko")],
        [InlineKeyboardButton("Wink", callback_data="wink")],
        [InlineKeyboardButton("СберПрайм", callback_data="sberprime")],
    ])

def back_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("◀️ Назад к списку", callback_data="back")]])

def instruction_keyboard(service):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⏰ Напомнить мне", callback_data=f"remind:{service}")],
        [InlineKeyboardButton("◀️ Назад к списку", callback_data="back")],
    ])

def remind_time_keyboard(service):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Через 1 день", callback_data=f"remindset:{service}:1")],
        [InlineKeyboardButton("Через 3 дня", callback_data=f"remindset:{service}:3")],
        [InlineKeyboardButton("Через 7 дней", callback_data=f"remindset:{service}:7")],
        [InlineKeyboardButton("Через 30 дней", callback_data=f"remindset:{service}:30")],
        [InlineKeyboardButton("📅 Своя дата", callback_data=f"remindcustom:{service}")],
        [InlineKeyboardButton("◀️ Назад", callback_data=f"open:{service}")],
    ])

# --- Отправка напоминания ---
async def send_reminder(context: ContextTypes.DEFAULT_TYPE):
    job = context.job
    service = job.data["service"]
    name = INSTRUCTIONS[service]["name"]
    text = (
        f"⏰ <b>Напоминание!</b>\n\n"
        f"Вы хотели отменить подписку на <b>{name}</b>.\n\n"
        + INSTRUCTIONS[service]["text"]
    )
    await context.bot.send_message(
        chat_id=job.chat_id,
        text=text,
        parse_mode="HTML",
        reply_markup=instruction_keyboard(service),
    )

# --- Команды ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("awaiting_date", None)
    await update.message.reply_text(
        "Привет! Я помогу отменить подписку. Выберите сервис:",
        reply_markup=main_menu_keyboard(),
    )

async def myreminders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    jobs = [
        j for j in context.job_queue.jobs()
        if j.data and j.data.get("user_id") == user_id
    ]
    if not jobs:
        await update.message.reply_text(
            "📭 У вас нет активных напоминаний.\n\n"
            "Выберите сервис и нажмите «Напомнить мне».",
            reply_markup=back_keyboard(),
        )
        return

    lines = ["📋 <b>Ваши активные напоминания:</b>\n"]
    keyboard = []
    for job in jobs:
        service = job.data["service"]
        name = INSTRUCTIONS[service]["name"]
        when = getattr(job, "next_t", None)
        when_str = when.strftime("%d.%m.%Y в %H:%M") if when else "скоро"
        lines.append(f"• <b>{name}</b> — {when_str}")
        keyboard.append([InlineKeyboardButton(
            f"❌ Отменить «{name}»",
            callback_data=f"cancel:{service}",
        )])
    keyboard.append([InlineKeyboardButton("◀️ Назад к списку", callback_data="back")])

    await update.message.reply_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )

async def cancel_await(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("awaiting_date", None)
    await update.message.reply_text("Отменено.", reply_markup=back_keyboard())

# --- Обработчик кнопок ---
async def button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    # Любая кнопка сбрасывает ожидание ввода даты
    context.user_data.pop("awaiting_date", None)

    if data == "back":
        await query.edit_message_text("Выберите сервис:", reply_markup=main_menu_keyboard())
        return

    if data.startswith("open:"):
        service = data.split(":", 1)[1]
        await query.edit_message_text(
            INSTRUCTIONS[service]["text"],
            parse_mode="HTML",
            reply_markup=instruction_keyboard(service),
        )
        return

    if data in INSTRUCTIONS:
        await query.edit_message_text(
            INSTRUCTIONS[data]["text"],
            parse_mode="HTML",
            reply_markup=instruction_keyboard(data),
        )
        return

    if data.startswith("remind:"):
        service = data.split(":", 1)[1]
        await query.edit_message_text(
            f"Когда напомнить про <b>{INSTRUCTIONS[service]['name']}</b>?",
            parse_mode="HTML",
            reply_markup=remind_time_keyboard(service),
        )
        return

    if data.startswith("remindset:"):
        _, service, days_str = data.split(":")
        days = int(days_str)
        user_id = query.from_user.id
        job_name = f"remind_{user_id}_{service}"
        for old in context.job_queue.get_jobs_by_name(job_name):
            old.schedule_removal()
        context.job_queue.run_once(
            send_reminder,
            when=timedelta(days=days),
            data={"service": service, "user_id": user_id},
            chat_id=query.message.chat_id,
            name=job_name,
        )
        await query.edit_message_text(
            f"✅ Хорошо! Напомню про <b>{INSTRUCTIONS[service]['name']}</b> через {days} дн.\n\n"
            f"Список напоминаний — /myreminders",
            parse_mode="HTML",
            reply_markup=back_keyboard(),
        )
        return

    if data.startswith("remindcustom:"):
        service = data.split(":", 1)[1]
        context.user_data["awaiting_date"] = {"service": service}
        await query.edit_message_text(
            f"📅 Введите дату для напоминания про <b>{INSTRUCTIONS[service]['name']}</b>.\n\n"
            f"Формат: <code>ДД.ММ.ГГГГ</code>\n"
            f"Пример: <code>15.03.2026</code>\n\n"
            f"Напоминание придёт в 10:00 указанного дня.\n"
            f"Для отмены введите /cancel.",
            parse_mode="HTML",
        )
        return

    if data.startswith("cancel:"):
        service = data.split(":", 1)[1]
        user_id = query.from_user.id
        job_name = f"remind_{user_id}_{service}"
        for job in context.job_queue.get_jobs_by_name(job_name):
            job.schedule_removal()
        await query.edit_message_text(
            f"✅ Напоминание про <b>{INSTRUCTIONS[service]['name']}</b> отменено.\n\n"
            f"Список активных напоминаний — /myreminders",
            parse_mode="HTML",
            reply_markup=back_keyboard(),
        )
        return

    await query.edit_message_text("Не понял команду. Нажмите /start.")

# --- Обработчик текстового ввода даты ---
async def handle_date_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    awaiting = context.user_data.get("awaiting_date")
    if not awaiting:
        return

    text = update.message.text.strip()
    parsed = None
    for fmt in ("%d.%m.%Y", "%d.%m.%y", "%d/%m/%Y"):
        try:
            parsed = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue

    if parsed is None:
        await update.message.reply_text(
            "❌ Не могу разобрать дату.\n"
            "Введите в формате <code>ДД.ММ.ГГГГ</code>, например: <code>15.03.2026</code>\n"
            "Или введите /cancel для отмены.",
            parse_mode="HTML",
        )
        return

    now = datetime.now()
    reminder_dt = parsed.replace(hour=10, minute=0, second=0, microsecond=0)

    if reminder_dt <= now:
        if parsed.date() == now.date():
            # Сегодня, но 10:00 уже прошло — напомним через час
            reminder_dt = now + timedelta(hours=1)
        else:
            await update.message.reply_text(
                "❌ Эта дата уже прошла. Введите дату в будущем или /cancel.",
            )
            return

    service = awaiting["service"]
    user_id = update.effective_user.id
    delta = reminder_dt - now

    job_name = f"remind_{user_id}_{service}"
    for old in context.job_queue.get_jobs_by_name(job_name):
        old.schedule_removal()

    context.job_queue.run_once(
        send_reminder,
        when=delta,
        data={"service": service, "user_id": user_id},
        chat_id=update.effective_chat.id,
        name=job_name,
    )

    context.user_data.pop("awaiting_date", None)

    await update.message.reply_text(
        f"✅ Напомню про <b>{INSTRUCTIONS[service]['name']}</b> "
        f"{reminder_dt.strftime('%d.%m.%Y в %H:%M')}.\n\n"
        f"Список напоминаний — /myreminders",
        parse_mode="HTML",
        reply_markup=back_keyboard(),
    )

# --- Запуск ---
def main():
    threading.Thread(target=run_flask, daemon=True).start()
    application = Application.builder().token(TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("myreminders", myreminders))
    application.add_handler(CommandHandler("cancel", cancel_await))
    application.add_handler(CallbackQueryHandler(button))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_date_input))
    application.run_polling()

if __name__ == "__main__":
    main()
