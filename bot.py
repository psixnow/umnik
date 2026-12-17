import os
import threading
from flask import Flask
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

# --- Токен бота (получите у @BotFather) ---
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "7512851904:AAHSuA5vDG1uNiFSFcOe0pYV2BW9urYFF0w")

# --- Инструкции по отмене подписок (без reference-меток) ---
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
    keyboard = [
        [InlineKeyboardButton("Яндекс Плюс", callback_data="yandex_plus")],
        [InlineKeyboardButton("Кинопоиск", callback_data="kinopoisk")],
        [InlineKeyboardButton("Иви", callback_data="ivi")],
        [InlineKeyboardButton("Okko", callback_data="okko")],
        [InlineKeyboardButton("Wink", callback_data="wink")],
        [InlineKeyboardButton("СберПрайм", callback_data="sberprime")],
    ]
    return InlineKeyboardMarkup(keyboard)

def back_keyboard():
    keyboard = [[InlineKeyboardButton("◀️ Назад к списку", callback_data="back")]]
    return InlineKeyboardMarkup(keyboard)

# --- Обработчики ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Привет! Я помогу отменить подписку. Выберите сервис:",
        reply_markup=main_menu_keyboard(),
    )

async def button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "back":
        await query.edit_message_text(
            "Выберите сервис:",
            reply_markup=main_menu_keyboard(),
        )
        return

    if query.data in INSTRUCTIONS:
        await query.edit_message_text(
            INSTRUCTIONS[query.data]["text"],
            parse_mode="HTML",
            reply_markup=back_keyboard(),
        )
    else:
        await query.edit_message_text("Инструкция для этого сервиса пока не готова.")

def main():
    threading.Thread(target=run_flask, daemon=True).start()
    application = Application.builder().token(TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(button))
    application.run_polling()

if __name__ == "__main__":
    main()