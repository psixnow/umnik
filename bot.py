import os
import io
import csv
import asyncio
import sqlite3
import threading
from datetime import datetime, timedelta, date, time, timezone
from zoneinfo import ZoneInfo
from flask import Flask
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    LabeledPrice, InputFile
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, PreCheckoutQueryHandler, filters, ContextTypes
)

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "ВСТАВЬТЕ_СЮДА_ВАШ_ТОКЕН")
DB_PATH = "subscriptions.db"

ADMIN_IDS = [
    int(x.strip())
    for x in os.environ.get("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
]

# --- Лимиты бесплатной версии ---
FREE_MAX_SUBS = 3
FREE_MAX_REMINDERS = 1

# --- Цены в Telegram Stars (XTR) ---
PRICE_MONTH_STARS = 100
PRICE_YEAR_STARS = 800

# --- Часовые пояса (Россия + популярные) ---
TZ_PRESETS = {
    "Europe/Kaliningrad": "Калининград (UTC+2)",
    "Europe/Moscow": "Москва (UTC+3)",
    "Europe/Samara": "Самара (UTC+4)",
    "Asia/Yekaterinburg": "Екатеринбург (UTC+5)",
    "Asia/Omsk": "Омск (UTC+6)",
    "Asia/Krasnoyarsk": "Красноярск (UTC+7)",
    "Asia/Irkutsk": "Иркутск (UTC+8)",
    "Asia/Yakutsk": "Якутск (UTC+9)",
    "Asia/Vladivostok": "Владивосток (UTC+10)",
    "Asia/Magadan": "Магадан (UTC+11)",
    "Asia/Kamchatka": "Камчатка (UTC+12)",
}
DEFAULT_TZ = "Europe/Moscow"

# --- Категории для аналитики ---
CATEGORIES = {
    "yandex_plus": "🎬 Кино и медиа",
    "kinopoisk": "🎬 Кино и медиа",
    "ivi": "🎬 Кино и медиа",
    "okko": "🎬 Кино и медиа",
    "wink": "🎬 Кино и медиа",
    "sberprime": "💳 Банковские сервисы",
}

# --- Инструкции ---
INSTRUCTIONS = {
    "yandex_plus": {
        "name": "Яндекс Плюс",
        "text": (
            "📌 <b>Яндекс Плюс</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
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
            "📌 <b>Кинопоиск</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "1. Войдите в личный профиль на сайте Кинопоиска.\n"
            "2. Перейдите в «Настройки» → «Управление подпиской».\n"
            "3. Найдите свою подписку и нажмите «Отключить опцию».\n\n"
            "💡 Также можно зайти в passport.yandex.ru/profile/subscriptions и отменить автопродление там."
        ),
    },
    "ivi": {
        "name": "Иви (ivi)",
        "text": (
            "📌 <b>Иви</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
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
            "📌 <b>Okko</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "1. Зайдите в личный кабинет Okko через браузер.\n"
            "2. Найдите раздел «Мои подписки».\n"
            "3. Отключите автопродление.\n\n"
            "💡 Если оплата привязана к карте напрямую, проверьте регулярные платежи в банковском приложении."
        ),
    },
    "wink": {
        "name": "Wink",
        "text": (
            "📌 <b>Wink</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "1. Зайдите в личный кабинет Wink через браузер.\n"
            "2. Найдите раздел «Подписки» или «Аккаунт».\n"
            "3. Отключите автопродление.\n\n"
            "💡 Управление также может быть в настройках аккаунта магазина приложений (Samsung Account, LG Account)."
        ),
    },
    "sberprime": {
        "name": "СберПрайм",
        "text": (
            "📌 <b>СберПрайм</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "1. Откройте приложение «Сбербанк Онлайн».\n"
            "2. Перейдите в «Сервисы» → «Подписки».\n"
            "3. Выберите «Отключить после окончания пробного периода» или «Не продлевать».\n\n"
            "💡 Также можно в приложении СберПрайм нажать на имя → «Управление подпиской» → отключить автопродление."
        ),
    },
}

# --- Утилиты ---
def now_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)

def monthly_cost(cost, cycle_days):
    if cycle_days == 30:
        return cost
    if cycle_days == 365:
        return cost / 12
    return cost * (30 / cycle_days)

def guess_category(service_key, name):
    if service_key and service_key in CATEGORIES:
        return CATEGORIES[service_key]
    n = name.lower()
    if any(w in n for w in ("кино", "ivi", "okko", "wink", "плюс", "видео", "netflix")):
        return "🎬 Кино и медиа"
    if any(w in n for w in ("музык", "spotify", "apple music", "яндекс музыка")):
        return "🎵 Музыка"
    if any(w in n for w in ("облак", "диск", "drive", "dropbox")):
        return "☁️ Облако и хранение"
    if any(w in n for w in ("доставк", "еда", "самокат", "такси")):
        return "🚕 Доставка и транспорт"
    return "📦 Другое"

# --- SQLite ---
def db_init():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS subs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            service_key TEXT,
            name TEXT NOT NULL,
            cost REAL NOT NULL,
            cycle_days INTEGER NOT NULL,
            next_date TEXT NOT NULL,
            created_at TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            pro_until TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS user_profiles (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_seen TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS admins (
            user_id INTEGER PRIMARY KEY
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS user_settings (
            user_id INTEGER PRIMARY KEY,
            tz TEXT NOT NULL DEFAULT 'Europe/Moscow'
        )
    """)
    conn.commit()
    conn.close()

def db_register_user(user):
    if not user:
        return
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO user_profiles (user_id, username, first_name, last_seen) "
        "VALUES (?, ?, ?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET "
        "username = excluded.username, first_name = excluded.first_name, last_seen = excluded.last_seen",
        (user.id, user.username, user.first_name, now_naive().isoformat()),
    )
    conn.commit()
    conn.close()

def db_get_tz(user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT tz FROM user_settings WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    conn.close()
    if row and row[0] in TZ_PRESETS:
        return row[0]
    return DEFAULT_TZ

def db_set_tz(user_id, tz):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO user_settings (user_id, tz) VALUES (?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET tz = excluded.tz",
        (user_id, tz),
    )
    conn.commit()
    conn.close()

def get_user_tz(user_id):
    tz_name = db_get_tz(user_id)
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return ZoneInfo(DEFAULT_TZ)

def get_user_today(user_id):
    return datetime.now(get_user_tz(user_id)).date()

def db_is_admin(user_id):
    if user_id in ADMIN_IDS:
        return True
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM admins WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return row is not None

def db_admins_count():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM admins")
    c = cur.fetchone()[0]
    conn.close()
    return c

def db_add_admin(user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (user_id,))
    conn.commit()
    conn.close()

def db_get_pro_until(user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT pro_until FROM users WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    conn.close()
    if row and row[0]:
        return datetime.fromisoformat(row[0])
    return None

def db_is_pro(user_id):
    until = db_get_pro_until(user_id)
    return until is not None and until > now_naive()

def db_set_pro(user_id, until_dt):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO users (user_id, pro_until) VALUES (?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET pro_until = excluded.pro_until",
        (user_id, until_dt.isoformat()),
    )
    conn.commit()
    conn.close()

def db_revoke_pro(user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("UPDATE users SET pro_until = NULL WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def db_add_sub(user_id, service_key, name, cost, cycle_days, next_date_iso):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO subs (user_id, service_key, name, cost, cycle_days, next_date, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, service_key, name, cost, cycle_days, next_date_iso, now_naive().isoformat()),
    )
    conn.commit()
    conn.close()

def db_get_subs(user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT id, service_key, name, cost, cycle_days, next_date FROM subs "
        "WHERE user_id = ? ORDER BY next_date",
        (user_id,),
    )
    rows = cur.fetchall()
    conn.close()
    return rows

def db_get_all_subs():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT id, user_id, service_key, name, cost, cycle_days, next_date FROM subs")
    rows = cur.fetchall()
    conn.close()
    return rows

def db_delete_sub(sub_id, user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("DELETE FROM subs WHERE id = ? AND user_id = ?", (sub_id, user_id))
    conn.commit()
    conn.close()

def db_update_next_date(sub_id, next_date_iso):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("UPDATE subs SET next_date = ? WHERE id = ?", (next_date_iso, sub_id))
    conn.commit()
    conn.close()

def db_get_user_profile(user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT user_id, username, first_name, last_seen FROM user_profiles WHERE user_id = ?",
        (user_id,),
    )
    row = cur.fetchone()
    conn.close()
    return row

def db_get_recent_users(limit=15):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT user_id, username, first_name, last_seen FROM user_profiles "
        "ORDER BY last_seen DESC LIMIT ?",
        (limit,),
    )
    rows = cur.fetchall()
    conn.close()
    return rows

def db_get_all_user_ids():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT user_id FROM user_profiles")
    ids = {r[0] for r in cur.fetchall()}
    cur.execute("SELECT user_id FROM users")
    ids.update(r[0] for r in cur.fetchall())
    cur.execute("SELECT DISTINCT user_id FROM subs")
    ids.update(r[0] for r in cur.fetchall())
    conn.close()
    return sorted(ids)

def db_get_subs_count(user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM subs WHERE user_id = ?", (user_id,))
    c = cur.fetchone()[0]
    conn.close()
    return c

def db_get_stats():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM user_profiles")
    total_users = cur.fetchone()[0]

    now_iso = now_naive().isoformat()
    cur.execute("SELECT COUNT(*) FROM users WHERE pro_until IS NOT NULL AND pro_until > ?", (now_iso,))
    active_pro = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM subs")
    total_subs = cur.fetchone()[0]

    cur.execute("SELECT COUNT(DISTINCT user_id) FROM subs")
    users_with_subs = cur.fetchone()[0]
    conn.close()
    return total_users, active_pro, total_subs, users_with_subs

# --- Flask ---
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
        [InlineKeyboardButton("📊 Мои расходы", callback_data="tracker")],
        [InlineKeyboardButton("➕ Добавить подписку", callback_data="addsub_start")],
        [InlineKeyboardButton("⏰ Напоминания", callback_data="reminders_menu")],
        [InlineKeyboardButton("📖 Как отменить", callback_data="instructions_menu")],
        [InlineKeyboardButton("🌍 Часовой пояс", callback_data="tz_menu")],
        [InlineKeyboardButton("💎 Премиум", callback_data="premium_menu")],
    ])

def back_keyboard():
    return InlineKeyboardMarkup([[InlineKeyboardButton("◀️ В главное меню", callback_data="back")]])

def tz_menu_keyboard():
    rows = []
    for tz_name, label in TZ_PRESETS.items():
        rows.append([InlineKeyboardButton(label, callback_data=f"tz_set:{tz_name}")])
    rows.append([InlineKeyboardButton("◀️ В главное меню", callback_data="back")])
    return InlineKeyboardMarkup(rows)

def instructions_menu_keyboard():
    rows = []
    for key, val in INSTRUCTIONS.items():
        rows.append([InlineKeyboardButton(val["name"], callback_data=f"open:{key}")])
    rows.append([InlineKeyboardButton("◀️ В главное меню", callback_data="back")])
    return InlineKeyboardMarkup(rows)

def instruction_keyboard(service):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("⏰ Напомнить мне", callback_data=f"remind:{service}")],
        [InlineKeyboardButton("◀️ К списку сервисов", callback_data="instructions_menu")],
        [InlineKeyboardButton("🏠 В главное меню", callback_data="back")],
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

def addsub_preset_keyboard():
    rows = [[InlineKeyboardButton("✏️ Другой сервис", callback_data="addsub_custom")]]
    for key, val in INSTRUCTIONS.items():
        rows.append([InlineKeyboardButton(val["name"], callback_data=f"addsub_preset:{key}")])
    rows.append([InlineKeyboardButton("◀️ Отмена", callback_data="back")])
    return InlineKeyboardMarkup(rows)

def addsub_cycle_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Ежемесячно (30 дней)", callback_data="addsub_cycle:30")],
        [InlineKeyboardButton("Ежегодно (365 дней)", callback_data="addsub_cycle:365")],
        [InlineKeyboardButton("✏️ Своё кол-во дней", callback_data="addsub_cycle_custom")],
        [InlineKeyboardButton("◀️ Отмена", callback_data="back")],
    ])

def premium_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"⭐ 30 дней — {PRICE_MONTH_STARS} Stars", callback_data="buy:month")],
        [InlineKeyboardButton(f"⭐ 365 дней — {PRICE_YEAR_STARS} Stars", callback_data="buy:year")],
        [InlineKeyboardButton("◀️ В главное меню", callback_data="back")],
    ])

def upsell_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💎 Оформить Премиум", callback_data="premium_menu")],
        [InlineKeyboardButton("◀️ В главное меню", callback_data="back")],
    ])

def admin_menu_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 Статистика", callback_data="adm_stats")],
        [InlineKeyboardButton("👥 Пользователи", callback_data="adm_users")],
        [InlineKeyboardButton("🎁 Выдать Премиум", callback_data="adm_grant")],
        [InlineKeyboardButton("👑 Премиум себе (365 дн)", callback_data="adm_self_pro")],
        [InlineKeyboardButton("📢 Рассылка", callback_data="adm_broadcast")],
        [InlineKeyboardButton("🔄 Проверить списания", callback_data="adm_check_billing")],
        [InlineKeyboardButton("◀️ В главное меню", callback_data="back")],
    ])

# --- Тексты / Сводки ---
def build_main_menu(user_id):
    subs = db_get_subs(user_id)
    is_pro = db_is_pro(user_id)
    status = "💎 <b>Премиум активен</b>" if is_pro else "🆓 Бесплатный тариф"
    tz_name = db_get_tz(user_id)
    tz_label = TZ_PRESETS.get(tz_name, tz_name)

    if subs:
        total_monthly = sum(monthly_cost(sub[3], sub[4]) for sub in subs)
        summary = (
            f"📊 Подписок в трекере: <b>{len(subs)}</b>\n"
            f"💰 Расходы: <b>~{total_monthly:.0f} ₽/мес</b> (~{total_monthly * 12:.0f} ₽/год)"
        )
    else:
        summary = "📊 В трекере пока нет подписок."

    return (
        "👋 <b>Умник — помощник по подпискам</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"{summary}\n"
        f"Статус: {status}\n"
        f"🌍 Часовой пояс: <b>{tz_label}</b>\n\n"
        "Выберите действие:"
    )

def build_subs_summary(user_id):
    subs = db_get_subs(user_id)
    if not subs:
        return (
            "📭 <b>В трекере пока нет подписок.</b>\n\n"
            "Нажмите «➕ Добавить подписку», чтобы начать учитывать расходы.",
            [[InlineKeyboardButton("➕ Добавить подписку", callback_data="addsub_start")]],
            0.0,
        )

    lines = [
        "📊 <b>Ваши подписки</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    monthly_total = 0.0
    keyboard = []
    today = get_user_today(user_id)

    for sub in subs:
        sub_id, service_key, name, cost, cycle_days, next_date_str = sub
        next_date = date.fromisoformat(next_date_str)
        days_left = (next_date - today).days
        monthly = monthly_cost(cost, cycle_days)
        if cycle_days == 30:
            cycle_text = "мес"
        elif cycle_days == 365:
            cycle_text = "год"
        else:
            cycle_text = f"{cycle_days} дн"

        monthly_total += monthly
        lines.append(
            f"• <b>{name}</b> — {cost:.0f} ₽/{cycle_text}\n"
            f"  📅 {next_date.strftime('%d.%m.%Y')} (через {days_left} дн.)"
        )
        keyboard.append([InlineKeyboardButton(
            f"❌ Удалить «{name}»",
            callback_data=f"delsub:{sub_id}",
        )])

    yearly_total = monthly_total * 12
    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"💰 <b>В месяц:</b> ~{monthly_total:.0f} ₽")
    lines.append(f"💰 <b>В год:</b> ~{yearly_total:.0f} ₽")

    keyboard.append([InlineKeyboardButton("📈 Расширенная аналитика", callback_data="analytics")])
    keyboard.append([InlineKeyboardButton("➕ Добавить подписку", callback_data="addsub_start")])
    keyboard.append([InlineKeyboardButton("🏠 В главное меню", callback_data="back")])
    return "\n".join(lines), keyboard, monthly_total

def build_analytics(user_id):
    subs = db_get_subs(user_id)
    if not subs:
        return "📭 Нет подписок для анализа. Сначала добавьте хотя бы одну.", None

    today = get_user_today(user_id)
    by_cat = {}
    total_monthly = 0.0
    max_sub = None
    cycle_monthly = 0.0
    cycle_yearly = 0.0
    next_30_days = 0.0
    media_count = 0

    for sub_id, service_key, name, cost, cycle_days, next_date_str in subs:
        m = monthly_cost(cost, cycle_days)
        total_monthly += m
        cat = guess_category(service_key, name)
        by_cat[cat] = by_cat.get(cat, 0.0) + m
        if "Кино" in cat:
            media_count += 1
        if max_sub is None or m > max_sub[1]:
            max_sub = (name, m)
        if cycle_days == 30:
            cycle_monthly += m
        elif cycle_days == 365:
            cycle_yearly += m

        next_date = date.fromisoformat(next_date_str)
        d = next_date
        while d <= today + timedelta(days=30):
            next_30_days += cost
            d += timedelta(days=cycle_days)

    avg = total_monthly / len(subs) if subs else 0

    lines = [
        "📈 <b>Расширенная аналитика</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"📅 Прогноз списаний на 30 дней: <b>~{next_30_days:.0f} ₽</b>",
        f"📊 Средний чек: <b>~{avg:.0f} ₽/мес</b>",
    ]
    if max_sub:
        lines.append(f"💸 Самая дорогая: <b>{max_sub[0]}</b> (~{max_sub[1]:.0f} ₽/мес)")

    lines.append("\n<b>По категориям:</b>")
    for cat, val in sorted(by_cat.items(), key=lambda x: -x[1]):
        pct = (val / total_monthly * 100) if total_monthly else 0
        lines.append(f"• {cat}: {val:.0f} ₽ ({pct:.0f}%)")

    lines.append("\n<b>По типу оплаты:</b>")
    lines.append(f"• Ежемесячные: {cycle_monthly:.0f} ₽/мес")
    lines.append(f"• Годовые: {cycle_yearly:.0f} ₽/мес (в пересчёте)")

    if media_count >= 2:
        lines.append(f"\n⚠️ У вас <b>{media_count}</b> видеосервиса. Возможно, один можно отключить.")

    lines.append("\n━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"💰 Всего: <b>~{total_monthly:.0f} ₽/мес</b> (~{total_monthly * 12:.0f} ₽/год)")

    kb = [[InlineKeyboardButton("📤 Экспорт в CSV", callback_data="export_csv")]]
    kb.append([InlineKeyboardButton("🏠 В главное меню", callback_data="back")])
    return "\n".join(lines), InlineKeyboardMarkup(kb)

# --- Напоминания и списания ---
async def send_reminder(context: ContextTypes.DEFAULT_TYPE):
    job = context.job
    service = job.data["service"]
    name = INSTRUCTIONS[service]["name"]
    text = (
        "⏰ <b>Напоминание!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"Вы хотели отменить подписку на <b>{name}</b>.\n\n"
        + INSTRUCTIONS[service]["text"]
    )
    await context.bot.send_message(
        chat_id=job.chat_id,
        text=text,
        parse_mode="HTML",
        reply_markup=instruction_keyboard(service),
    )

async def check_billing(context: ContextTypes.DEFAULT_TYPE, force_all=False, only_user_id=None):
    subs = db_get_all_subs()
    for sub in subs:
        sub_id, user_id, service_key, name, cost, cycle_days, next_date_str = sub
        if only_user_id and user_id != only_user_id:
            continue
        try:
            next_date = date.fromisoformat(next_date_str)
        except Exception:
            continue

        today = get_user_today(user_id)
        days_left = (next_date - today).days
        is_pro = db_is_pro(user_id)
        allowed_days = (3, 1, 0) if is_pro else (1,)

        if force_all or days_left in allowed_days:
            if force_all:
                when_text = f"(тест) дата списания: {next_date.strftime('%d.%m.%Y')}"
            elif days_left == 0:
                when_text = "сегодня"
            elif days_left == 1:
                when_text = "завтра"
            else:
                when_text = f"через {days_left} дня"

            text = (
                "⚠️ <b>Предупреждение о списании!</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                f"Сервис: <b>{name}</b>\n"
                f"Сумма: <b>{cost:.0f} ₽</b>\n"
                f"Списание: <b>{when_text}</b> ({next_date.strftime('%d.%m.%Y')})\n\n"
                "Если не планируете продлевать — самое время отменить подписку."
            )
            kb = []
            if service_key and service_key in INSTRUCTIONS:
                kb.append([InlineKeyboardButton("📖 Как отменить", callback_data=f"open:{service_key}")])
            kb.append([InlineKeyboardButton("📊 Мои расходы", callback_data="tracker")])
            if not is_pro:
                kb.append([InlineKeyboardButton("💎 Больше предупреждений в Премиуме", callback_data="premium_menu")])
            try:
                await context.bot.send_message(
                    chat_id=user_id,
                    text=text,
                    parse_mode="HTML",
                    reply_markup=InlineKeyboardMarkup(kb),
                )
            except Exception:
                pass

        if days_left <= 0:
            new_date = next_date
            while new_date <= today:
                new_date += timedelta(days=cycle_days)
            db_update_next_date(sub_id, new_date.isoformat())

async def daily_billing_job(context: ContextTypes.DEFAULT_TYPE):
    await check_billing(context)

# --- Команды ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db_register_user(update.effective_user)
    context.user_data.pop("state", None)
    context.user_data.pop("awaiting_date", None)
    context.user_data.pop("admin_state", None)
    user_id = update.effective_user.id
    await update.message.reply_text(
        build_main_menu(user_id),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )

async def myid_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db_register_user(update.effective_user)
    await update.message.reply_text(
        f"Ваш Telegram ID: <code>{update.effective_user.id}</code>\n\n"
        "Скопируйте его, если нужно вписать в ADMIN_IDS.",
        parse_mode="HTML",
    )

async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db_register_user(update.effective_user)
    user_id = update.effective_user.id

    if not db_is_admin(user_id):
        if db_admins_count() == 0 and not ADMIN_IDS:
            db_add_admin(user_id)
        else:
            await update.message.reply_text("⛔ У вас нет доступа к админ-панели.")
            return

    context.user_data.pop("state", None)
    context.user_data.pop("awaiting_date", None)
    context.user_data.pop("admin_state", None)

    await update.message.reply_text(
        "🛠 <b>Админ-панель</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Выберите действие:",
        parse_mode="HTML",
        reply_markup=admin_menu_keyboard(),
    )

async def mysubs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db_register_user(update.effective_user)
    user_id = update.effective_user.id
    text, kb, _ = build_subs_summary(user_id)
    await update.message.reply_text(
        text,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(kb),
    )

async def myreminders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db_register_user(update.effective_user)
    user_id = update.effective_user.id
    jobs = [
        j for j in context.job_queue.jobs()
        if j.data and j.data.get("user_id") == user_id
    ]
    if not jobs:
        await update.message.reply_text(
            "📭 <b>У вас нет активных напоминаний.</b>\n\n"
            "Откройте «📖 Как отменить» → выберите сервис → «⏰ Напомнить мне».",
            parse_mode="HTML",
            reply_markup=back_keyboard(),
        )
        return

    lines = [
        "📋 <b>Ваши активные напоминания</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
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
    keyboard.append([InlineKeyboardButton("🏠 В главное меню", callback_data="back")])

    await update.message.reply_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )

async def checkbilling_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db_register_user(update.effective_user)
    await check_billing(context, force_all=True, only_user_id=update.effective_user.id)
    await update.message.reply_text("🔔 Тестовая проверка списаний выполнена.")

async def cancel_await(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("state", None)
    context.user_data.pop("awaiting_date", None)
    context.user_data.pop("admin_state", None)
    await update.message.reply_text("Отменено.", reply_markup=back_keyboard())

# --- Платежи ---
async def send_star_invoice(chat_id, context, plan):
    if plan == "month":
        title = "Премиум на 30 дней"
        desc = "Безлимитные подписки и напоминания, ранние предупреждения и аналитика."
        amount = PRICE_MONTH_STARS
        payload = "pro_month"
    else:
        title = "Премиум на 365 дней"
        desc = "Год без ограничений: все подписки, напоминания, предупреждения и аналитика."
        amount = PRICE_YEAR_STARS
        payload = "pro_year"

    await context.bot.send_invoice(
        chat_id=chat_id,
        title=title,
        description=desc,
        payload=payload,
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=title, amount=amount)],
    )

async def precheckout_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.pre_checkout_query.answer(ok=True)

async def successful_payment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db_register_user(update.effective_user)
    payment = update.message.successful_payment
    payload = payment.invoice_payload
    user_id = update.effective_user.id

    days = 30 if payload == "pro_month" else 365
    current = db_get_pro_until(user_id)
    base = current if current and current > now_naive() else now_naive()
    new_until = base + timedelta(days=days)
    db_set_pro(user_id, new_until)

    await update.message.reply_text(
        "🎉 <b>Оплата прошла успешно!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"Премиум активен до <b>{new_until.strftime('%d.%m.%Y')}</b>.\n\n"
        "Теперь вам доступны безлимитные подписки, напоминания и аналитика.",
        parse_mode="HTML",
        reply_markup=back_keyboard(),
    )

# --- Экспорт CSV ---
async def export_csv(query, context, user_id):
    subs = db_get_subs(user_id)
    if not subs:
        await query.edit_message_text("Нет данных для экспорта.", reply_markup=back_keyboard())
        return
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Сервис", "Стоимость", "Период (дней)", "Следующее списание"])
    for _, _, name, cost, cycle_days, next_date_str in subs:
        writer.writerow([name, f"{cost:.0f}", cycle_days, next_date_str])
    data = buf.getvalue().encode("utf-8-sig")
    file = InputFile(data, filename="subscriptions.csv")
    await context.bot.send_document(chat_id=query.message.chat_id, document=file)
    await query.edit_message_text(
        "📤 Файл с вашими подписками отправлен выше.",
        reply_markup=back_keyboard(),
    )

# --- Админские экраны ---
async def adm_show_stats(query, context):
    total_users, active_pro, total_subs, users_with_subs = db_get_stats()
    all_subs = db_get_all_subs()
    total_monthly_volume = sum(monthly_cost(s[4], s[5]) for s in all_subs)
    reminders_count = len([
        j for j in context.job_queue.jobs()
        if j.name and j.name.startswith("remind_")
    ])

    text = (
        "📊 <b>Статистика бота</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 Пользователей всего: <b>{total_users}</b>\n"
        f"💎 Активных Премиумов: <b>{active_pro}</b>\n"
        f"📋 Подписок в трекере: <b>{total_subs}</b>\n"
        f"👤 Пользуются трекером: <b>{users_with_subs}</b>\n"
        f"⏰ Активных напоминаний: <b>{reminders_count}</b>\n"
        f"💰 Суммарный оборот подписок: <b>~{total_monthly_volume:.0f} ₽/мес</b>\n"
        f"   (~{total_monthly_volume * 12:.0f} ₽/год)\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"💵 Цены: {PRICE_MONTH_STARS} Stars/мес, {PRICE_YEAR_STARS} Stars/год"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 Обновить", callback_data="adm_stats")],
        [InlineKeyboardButton("◀️ В админ-меню", callback_data="adm_back")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)

async def adm_show_users(query, context):
    users = db_get_recent_users(15)
    if not users:
        await query.edit_message_text(
            "👥 Пользователей пока нет.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("◀️ В админ-меню", callback_data="adm_back")],
            ]),
        )
        return
    lines = [
        "👥 <b>Последние пользователи (до 15)</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    keyboard = []
    for uid, username, first_name, last_seen in users:
        uname = f"@{username}" if username else (first_name or "—")
        pro_until = db_get_pro_until(uid)
        if pro_until and pro_until > now_naive():
            status = f"💎 до {pro_until.strftime('%d.%m.%Y')}"
        else:
            status = "🆓 free"
        subs_count = db_get_subs_count(uid)
        tz_label = TZ_PRESETS.get(db_get_tz(uid), db_get_tz(uid))
        lines.append(f"• <code>{uid}</code> — {uname} | {status} | подписок: {subs_count} | {tz_label}")
        keyboard.append([InlineKeyboardButton(
            f"👤 Открыть {uid}",
            callback_data=f"adm_user:{uid}",
        )])
    keyboard.append([InlineKeyboardButton("◀️ В админ-меню", callback_data="adm_back")])
    await query.edit_message_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )

async def adm_show_user_card(query, context, uid):
    profile = db_get_user_profile(uid)
    pro_until = db_get_pro_until(uid)
    subs = db_get_subs(uid)
    if not profile and not pro_until and not subs:
        await query.edit_message_text(
            "Пользователь не найден в базе.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("◀️ К списку", callback_data="adm_users")],
            ]),
        )
        return

    username = profile[1] if profile and profile[1] else None
    first_name = profile[2] if profile and profile[2] else None
    uname = f"@{username}" if username else (first_name or "—")
    if pro_until and pro_until > now_naive():
        status = f"💎 Премиум до <b>{pro_until.strftime('%d.%m.%Y %H:%M')}</b>"
    else:
        status = "🆓 Бесплатный тариф"

    subs_monthly = sum(monthly_cost(s[3], s[4]) for s in subs)
    tz_name = db_get_tz(uid)
    tz_label = TZ_PRESETS.get(tz_name, tz_name)
    text = (
        f"👤 <b>Пользователь {uid}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"Имя: <b>{uname}</b>\n"
        f"Статус: {status}\n"
        f"🌍 Часовой пояс: <b>{tz_label}</b>\n"
        f"Подписок в трекере: <b>{len(subs)}</b>\n"
        f"Расходы: <b>~{subs_monthly:.0f} ₽/мес</b>"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎁 +30 дней", callback_data=f"adm_addpro:{uid}:30"),
            InlineKeyboardButton("🎁 +365 дней", callback_data=f"adm_addpro:{uid}:365"),
        ],
        [InlineKeyboardButton("❌ Снять Премиум", callback_data=f"adm_revokepro:{uid}")],
        [InlineKeyboardButton("🔄 Обновить карточку", callback_data=f"adm_user:{uid}")],
        [InlineKeyboardButton("◀️ К списку", callback_data="adm_users")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)

# --- Обработчик кнопок ---
async def button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    db_register_user(query.from_user)
    context.user_data.pop("awaiting_date", None)
    context.user_data.pop("admin_state", None)
    user_id = query.from_user.id

    # --- Админские кнопки ---
    if data.startswith("adm_"):
        if not db_is_admin(user_id):
            await query.edit_message_text("⛔ Доступ запрещён.")
            return

        if data == "adm_back":
            await query.edit_message_text(
                "🛠 <b>Админ-панель</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "Выберите действие:",
                parse_mode="HTML",
                reply_markup=admin_menu_keyboard(),
            )
            return

        if data == "adm_stats":
            await adm_show_stats(query, context)
            return

        if data == "adm_users":
            await adm_show_users(query, context)
            return

        if data.startswith("adm_user:"):
            uid = int(data.split(":", 1)[1])
            await adm_show_user_card(query, context, uid)
            return

        if data.startswith("adm_addpro:"):
            _, uid_str, days_str = data.split(":")
            uid = int(uid_str)
            days = int(days_str)
            current = db_get_pro_until(uid)
            base = current if current and current > now_naive() else now_naive()
            new_until = base + timedelta(days=days)
            db_set_pro(uid, new_until)
            await query.edit_message_text(
                f"✅ Пользователю <code>{uid}</code> выдан Премиум на {days} дн.\n"
                f"Действует до: <b>{new_until.strftime('%d.%m.%Y %H:%M')}</b>",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("◀️ К карточке", callback_data=f"adm_user:{uid}")],
                    [InlineKeyboardButton("◀️ В админ-меню", callback_data="adm_back")],
                ]),
            )
            return

        if data.startswith("adm_revokepro:"):
            uid = int(data.split(":", 1)[1])
            db_revoke_pro(uid)
            await query.edit_message_text(
                f"✅ С пользователя <code>{uid}</code> снят Премиум.",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("◀️ К карточке", callback_data=f"adm_user:{uid}")],
                    [InlineKeyboardButton("◀️ В админ-меню", callback_data="adm_back")],
                ]),
            )
            return

        if data == "adm_grant":
            context.user_data["admin_state"] = {"type": "grant"}
            await query.edit_message_text(
                "🎁 <b>Выдать Премиум вручную</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "Введите ID пользователя и количество дней через пробел.\n"
                "Пример: <code>123456789 30</code>\n\n"
                "Для отмены введите /cancel.",
                parse_mode="HTML",
            )
            return

        if data == "adm_self_pro":
            current = db_get_pro_until(user_id)
            base = current if current and current > now_naive() else now_naive()
            new_until = base + timedelta(days=365)
            db_set_pro(user_id, new_until)
            await query.edit_message_text(
                "👑 <b>Готово!</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                f"Вам активирован Премиум на 365 дней.\n"
                f"Действует до: <b>{new_until.strftime('%d.%m.%Y %H:%M')}</b>",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("◀️ В админ-меню", callback_data="adm_back")],
                    [InlineKeyboardButton("🏠 В главное меню", callback_data="back")],
                ]),
            )
            return

        if data == "adm_broadcast":
            context.user_data["admin_state"] = {"type": "broadcast"}
            await query.edit_message_text(
                "📢 <b>Рассылка всем пользователям</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "Отправьте текст сообщения (можно с HTML-разметкой).\n"
                "Он будет отправлен всем известным пользователям бота.\n\n"
                "Для отмены введите /cancel.",
                parse_mode="HTML",
            )
            return

        if data == "adm_check_billing":
            await check_billing(context, force_all=True)
            await query.edit_message_text(
                "🔄 Проверка списаний выполнена для всех пользователей.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("◀️ В админ-меню", callback_data="adm_back")],
                ]),
            )
            return

    # --- Часовой пояс ---
    if data == "tz_menu":
        current_tz = db_get_tz(user_id)
        await query.edit_message_text(
            "🌍 <b>Выберите ваш часовой пояс</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"Сейчас выбран: <b>{TZ_PRESETS.get(current_tz, current_tz)}</b>\n\n"
            "Напоминания будут приходить в 10:00 по выбранному времени.",
            parse_mode="HTML",
            reply_markup=tz_menu_keyboard(),
        )
        return

    if data.startswith("tz_set:"):
        tz_name = data.split(":", 1)[1]
        if tz_name not in TZ_PRESETS:
            await query.edit_message_text("Неизвестный часовой пояс.")
            return
        db_set_tz(user_id, tz_name)
        await query.edit_message_text(
            f"✅ Часовой пояс установлен: <b>{TZ_PRESETS[tz_name]}</b>\n\n"
            "Теперь все напоминания и даты списаний считаются по вашему местному времени.",
            parse_mode="HTML",
            reply_markup=back_keyboard(),
        )
        return

    # --- Обычные кнопки ---
    if data == "back":
        context.user_data.pop("state", None)
        await query.edit_message_text(
            build_main_menu(user_id),
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
        return

    if data == "instructions_menu":
        await query.edit_message_text(
            "📖 <b>Как отменить подписку</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "Выберите сервис:",
            parse_mode="HTML",
            reply_markup=instructions_menu_keyboard(),
        )
        return

    if data == "reminders_menu":
        jobs = [
            j for j in context.job_queue.jobs()
            if j.data and j.data.get("user_id") == user_id
        ]
        if not jobs:
            await query.edit_message_text(
                "📭 <b>У вас нет активных напоминаний.</b>\n\n"
                "Откройте «📖 Как отменить» → выберите сервис → «⏰ Напомнить мне».",
                parse_mode="HTML",
                reply_markup=back_keyboard(),
            )
            return
        lines = [
            "📋 <b>Ваши активные напоминания</b>",
            "━━━━━━━━━━━━━━━━━━━━",
        ]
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
        keyboard.append([InlineKeyboardButton("🏠 В главное меню", callback_data="back")])
        await query.edit_message_text(
            "\n".join(lines),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
        return

    if data == "tracker":
        text, kb, _ = build_subs_summary(user_id)
        await query.edit_message_text(
            text,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(kb),
        )
        return

    if data == "analytics":
        if not db_is_pro(user_id):
            await query.edit_message_text(
                "🔒 <b>Расширенная аналитика доступна в Премиуме</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "Оформите Премиум, чтобы видеть разбивку по категориям, прогноз списаний на 30 дней, поиск дублей и экспорт в CSV.",
                parse_mode="HTML",
                reply_markup=upsell_keyboard(),
            )
            return
        text, kb = build_analytics(user_id)
        await query.edit_message_text(
            text,
            parse_mode="HTML",
            reply_markup=kb if kb else back_keyboard(),
        )
        return

    if data == "export_csv":
        if not db_is_pro(user_id):
            await query.answer("Экспорт доступен только в Премиуме", show_alert=True)
            return
        await export_csv(query, context, user_id)
        return

    if data == "premium_menu":
        is_pro = db_is_pro(user_id)
        until = db_get_pro_until(user_id)
        status = (
            f"💎 Премиум активен до <b>{until.strftime('%d.%m.%Y')}</b>"
            if is_pro and until else
            "🆓 У вас бесплатный тариф"
        )
        text = (
            "💎 <b>Премиум-подписка Умник</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"{status}\n\n"
            "Что даёт Премиум:\n"
            "• ♾ Безлимитные подписки в трекере\n"
            "• ♾ Безлимитные напоминания\n"
            "• ⚠️ Предупреждения о списаниях за 3 дня, 1 день и в день оплаты\n"
            "• 📈 Расширенная аналитика и экспорт CSV\n\n"
            f"Стоимость: {PRICE_MONTH_STARS} Stars / 30 дней или {PRICE_YEAR_STARS} Stars / год.\n"
            "Оплата проходит прямо в Telegram."
        )
        await query.edit_message_text(
            text,
            parse_mode="HTML",
            reply_markup=premium_keyboard(),
        )
        return

    if data.startswith("buy:"):
        plan = data.split(":", 1)[1]
        await send_star_invoice(query.message.chat_id, context, plan)
        return

    if data == "addsub_start":
        subs = db_get_subs(user_id)
        if len(subs) >= FREE_MAX_SUBS and not db_is_pro(user_id):
            await query.edit_message_text(
                "🔒 <b>Достигнут лимит бесплатной версии</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                f"В бесплатном тарифе можно хранить до {FREE_MAX_SUBS} подписок.\n\n"
                "Оформите Премиум, чтобы добавлять подписки без ограничений.",
                parse_mode="HTML",
                reply_markup=upsell_keyboard(),
            )
            return
        context.user_data["state"] = {"type": "addsub_choose"}
        await query.edit_message_text(
            "Выберите сервис для добавления в трекер:",
            reply_markup=addsub_preset_keyboard(),
        )
        return

    if data.startswith("addsub_preset:"):
        key = data.split(":", 1)[1]
        context.user_data["state"] = {
            "type": "addsub_cost",
            "service_key": key,
            "name": INSTRUCTIONS[key]["name"],
        }
        await query.edit_message_text(
            f"Введите стоимость подписки <b>{INSTRUCTIONS[key]['name']}</b> в рублях.\n"
            f"Например: <code>399</code>",
            parse_mode="HTML",
        )
        return

    if data == "addsub_custom":
        context.user_data["state"] = {"type": "addsub_name"}
        await query.edit_message_text(
            "Введите название сервиса (например: <code>Netflix</code> или <code>Облако</code>):",
            parse_mode="HTML",
        )
        return

    if data.startswith("addsub_cycle:"):
        cycle = int(data.split(":", 1)[1])
        state = context.user_data.get("state")
        if state:
            state["cycle_days"] = cycle
            state["type"] = "addsub_date"
            await query.edit_message_text(
                "Введите дату <b>следующего списания</b> в формате <code>ДД.ММ.ГГГГ</code>.\n"
                "Пример: <code>15.03.2026</code>",
                parse_mode="HTML",
            )
        return

    if data == "addsub_cycle_custom":
        state = context.user_data.get("state")
        if state:
            state["type"] = "addsub_cycle_custom"
        await query.edit_message_text(
            "Введите период списания в днях (например, <code>90</code>):",
            parse_mode="HTML",
        )
        return

    if data.startswith("delsub:"):
        sub_id = int(data.split(":", 1)[1])
        db_delete_sub(sub_id, user_id)
        text, kb, _ = build_subs_summary(user_id)
        await query.edit_message_text(
            "✅ Подписка удалена.\n\n" + text,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(kb),
        )
        return

    if data.startswith("open:"):
        service = data.split(":", 1)[1]
        await query.edit_message_text(
            INSTRUCTIONS[service]["text"],
            parse_mode="HTML",
            reply_markup=instruction_keyboard(service),
        )
        return

    if data.startswith("remind:"):
        service = data.split(":", 1)[1]
        jobs = [
            j for j in context.job_queue.jobs()
            if j.data and j.data.get("user_id") == user_id
        ]
        existing_services = {j.data.get("service") for j in jobs}
        if (
            len(jobs) >= FREE_MAX_REMINDERS
            and service not in existing_services
            and not db_is_pro(user_id)
        ):
            await query.edit_message_text(
                "🔒 <b>Достигнут лимит бесплатных напоминаний</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                f"В бесплатном тарифе можно иметь до {FREE_MAX_REMINDERS} активного напоминания.\n\n"
                "Оформите Премиум, чтобы ставить напоминания без ограничений.",
                parse_mode="HTML",
                reply_markup=upsell_keyboard(),
            )
            return
        tz_label = TZ_PRESETS.get(db_get_tz(user_id), db_get_tz(user_id))
        await query.edit_message_text(
            f"Когда напомнить про <b>{INSTRUCTIONS[service]['name']}</b>?\n"
            f"🌍 Ваш пояс: {tz_label}",
            parse_mode="HTML",
            reply_markup=remind_time_keyboard(service),
        )
        return

    if data.startswith("remindset:"):
        _, service, days_str = data.split(":")
        days = int(days_str)
        tz = get_user_tz(user_id)
        now_local = datetime.now(tz)
        target_date = now_local.date() + timedelta(days=days)
        reminder_dt_local = datetime(
            target_date.year, target_date.month, target_date.day,
            10, 0, tzinfo=tz
        )
        if reminder_dt_local <= now_local:
            reminder_dt_local = now_local + timedelta(days=days)
        delta = reminder_dt_local - now_local

        job_name = f"remind_{user_id}_{service}"
        for old in context.job_queue.get_jobs_by_name(job_name):
            old.schedule_removal()
        context.job_queue.run_once(
            send_reminder,
            when=delta,
            data={"service": service, "user_id": user_id},
            chat_id=query.message.chat_id,
            name=job_name,
        )
        await query.edit_message_text(
            f"✅ Хорошо! Напомню про <b>{INSTRUCTIONS[service]['name']}</b> "
            f"{reminder_dt_local.strftime('%d.%m.%Y в 10:00')}.\n\n"
            "Список напоминаний — /myreminders",
            parse_mode="HTML",
            reply_markup=back_keyboard(),
        )
        return

    if data.startswith("remindcustom:"):
        service = data.split(":", 1)[1]
        context.user_data["awaiting_date"] = {"service": service}
        tz_label = TZ_PRESETS.get(db_get_tz(user_id), db_get_tz(user_id))
        await query.edit_message_text(
            f"📅 Введите дату для напоминания про <b>{INSTRUCTIONS[service]['name']}</b>.\n\n"
            "Формат: <code>ДД.ММ.ГГГГ</code>\n"
            "Пример: <code>15.03.2026</code>\n\n"
            f"Напоминание придёт в 10:00 по вашему времени ({tz_label}).\n"
            "Для отмены введите /cancel.",
            parse_mode="HTML",
        )
        return

    if data.startswith("cancel:"):
        service = data.split(":", 1)[1]
        job_name = f"remind_{user_id}_{service}"
        for job in context.job_queue.get_jobs_by_name(job_name):
            job.schedule_removal()
        await query.edit_message_text(
            f"✅ Напоминание про <b>{INSTRUCTIONS[service]['name']}</b> отменено.\n\n"
            "Список активных напоминаний — /myreminders",
            parse_mode="HTML",
            reply_markup=back_keyboard(),
        )
        return

    await query.edit_message_text("Не понял команду. Нажмите /start.")

# --- Ввод текста ---
async def handle_text_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    db_register_user(update.effective_user)
    text = update.message.text.strip()
    user_id = update.effective_user.id

    # 0) Админские состояния
    admin_state = context.user_data.get("admin_state")
    if admin_state:
        if not db_is_admin(user_id):
            context.user_data.pop("admin_state", None)
            return

        if admin_state.get("type") == "grant":
            parts = text.split()
            if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
                await update.message.reply_text(
                    "❌ Неверный формат. Введите: <code>ID дней</code>\n"
                    "Пример: <code>123456789 30</code>\n"
                    "Или /cancel для отмены.",
                    parse_mode="HTML",
                )
                return
            target_uid = int(parts[0])
            days = int(parts[1])
            if days <= 0 or days > 3650:
                await update.message.reply_text("❌ Количество дней должно быть от 1 до 3650.")
                return
            current = db_get_pro_until(target_uid)
            base = current if current and current > now_naive() else now_naive()
            new_until = base + timedelta(days=days)
            db_set_pro(target_uid, new_until)
            context.user_data.pop("admin_state", None)
            await update.message.reply_text(
                f"✅ Пользователю <code>{target_uid}</code> выдан Премиум на {days} дн.\n"
                f"Действует до: <b>{new_until.strftime('%d.%m.%Y %H:%M')}</b>",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("◀️ В админ-меню", callback_data="adm_back")],
                ]),
            )
            return

        if admin_state.get("type") == "broadcast":
            all_ids = db_get_all_user_ids()
            context.user_data.pop("admin_state", None)
            sent = 0
            failed = 0
            status_msg = await update.message.reply_text("📢 Начинаю рассылку...")
            for uid in all_ids:
                try:
                    await context.bot.send_message(
                        chat_id=uid,
                        text=text,
                        parse_mode="HTML",
                    )
                    sent += 1
                except Exception:
                    failed += 1
                await asyncio.sleep(0.05)
            await status_msg.edit_text(
                "📢 <b>Рассылка завершена</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                f"✅ Доставлено: <b>{sent}</b>\n"
                f"❌ Не доставлено: <b>{failed}</b>",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("◀️ В админ-меню", callback_data="adm_back")],
                ]),
            )
            return

        context.user_data.pop("admin_state", None)

    # 1) Ручное напоминание (своя дата)
    awaiting = context.user_data.get("awaiting_date")
    if awaiting:
        parsed = None
        for fmt in ("%d.%m.%Y", "%d.%m.%y", "%d/%m/%Y"):
            try:
                parsed = datetime.strptime(text, fmt).date()
                break
            except ValueError:
                continue
        if parsed is None:
            await update.message.reply_text(
                "❌ Не могу разобрать дату.\nВведите в формате <code>ДД.ММ.ГГГГ</code>, например: <code>15.03.2026</code>\n"
                "Или /cancel для отмены.",
                parse_mode="HTML",
            )
            return

        tz = get_user_tz(user_id)
        now_local = datetime.now(tz)
        reminder_dt_local = datetime(
            parsed.year, parsed.month, parsed.day,
            10, 0, tzinfo=tz
        )
        if reminder_dt_local <= now_local:
            if parsed == now_local.date():
                reminder_dt_local = now_local + timedelta(hours=1)
            else:
                await update.message.reply_text("❌ Эта дата уже прошла. Введите будущую дату или /cancel.")
                return

        service = awaiting["service"]
        delta = reminder_dt_local - now_local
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
            f"{reminder_dt_local.strftime('%d.%m.%Y в %H:%M')}.\n\n"
            "Список напоминаний — /myreminders",
            parse_mode="HTML",
            reply_markup=back_keyboard(),
        )
        return

    # 2) Добавление подписки
    state = context.user_data.get("state")
    if not state:
        return

    stype = state.get("type")

    if stype == "addsub_name":
        state["name"] = text[:50]
        state["service_key"] = None
        state["type"] = "addsub_cost"
        await update.message.reply_text(
            f"Введите стоимость подписки <b>{state['name']}</b> в рублях (например: <code>299</code>):",
            parse_mode="HTML",
        )
        return

    if stype == "addsub_cost":
        try:
            cost = float(text.replace(",", ".").replace(" ", ""))
            if cost <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Введите число больше нуля, например: <code>399</code>", parse_mode="HTML")
            return
        state["cost"] = cost
        state["type"] = "addsub_cycle"
        await update.message.reply_text(
            f"Как часто списывается <b>{cost:.0f} ₽</b> за <b>{state['name']}</b>?\n"
            "Выберите период:",
            parse_mode="HTML",
            reply_markup=addsub_cycle_keyboard(),
        )
        return

    if stype == "addsub_cycle_custom":
        try:
            cycle = int(text)
            if cycle <= 0 or cycle > 3650:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Введите целое число дней, например: <code>90</code>", parse_mode="HTML")
            return
        state["cycle_days"] = cycle
        state["type"] = "addsub_date"
        await update.message.reply_text(
            "Введите дату <b>следующего списания</b> в формате <code>ДД.ММ.ГГГГ</code>.\n"
            "Пример: <code>15.03.2026</code>",
            parse_mode="HTML",
        )
        return

    if stype == "addsub_date":
        parsed = None
        for fmt in ("%d.%m.%Y", "%d.%m.%y", "%d/%m/%Y"):
            try:
                parsed = datetime.strptime(text, fmt).date()
                break
            except ValueError:
                continue
        if parsed is None:
            await update.message.reply_text(
                "❌ Не могу разобрать дату.\nВведите в формате <code>ДД.ММ.ГГГГ</code>, например: <code>15.03.2026</code>",
                parse_mode="HTML",
            )
            return
        today = get_user_today(user_id)
        if parsed < today:
            await update.message.reply_text("❌ Дата уже прошла. Введите сегодняшнюю или будущую дату.")
            return

        db_add_sub(
            user_id=user_id,
            service_key=state.get("service_key"),
            name=state["name"],
            cost=state["cost"],
            cycle_days=state["cycle_days"],
            next_date_iso=parsed.isoformat(),
        )
        context.user_data.pop("state", None)

        await update.message.reply_text(
            f"✅ Подписка <b>{state['name']}</b> добавлена в трекер!\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"💰 Стоимость: {state['cost']:.0f} ₽ / {state['cycle_days']} дн.\n"
            f"📅 Следующее списание: {parsed.strftime('%d.%m.%Y')}\n\n"
            "Я предупрежу вас о списании.\n"
            "Посмотреть расходы — /mysubs",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📊 Мои расходы", callback_data="tracker")],
                [InlineKeyboardButton("🏠 В главное меню", callback_data="back")],
            ]),
        )
        return

# --- Запуск ---
def main():
    db_init()
    threading.Thread(target=run_flask, daemon=True).start()

    application = Application.builder().token(TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("myid", myid_cmd))
    application.add_handler(CommandHandler("admin", admin_cmd))
    application.add_handler(CommandHandler("myreminders", myreminders))
    application.add_handler(CommandHandler("mysubs", mysubs))
    application.add_handler(CommandHandler("checkbilling", checkbilling_cmd))
    application.add_handler(CommandHandler("cancel", cancel_await))
    application.add_handler(PreCheckoutQueryHandler(precheckout_callback))
    application.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment))
    application.add_handler(CallbackQueryHandler(button))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_input))

    application.job_queue.run_daily(
        daily_billing_job,
        time=time(hour=7, minute=0, tzinfo=timezone.utc),
        name="daily_billing_check",
    )

    application.run_polling()

if __name__ == "__main__":
    main()
