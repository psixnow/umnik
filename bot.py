import os
import io
import re
import csv
import json
import hmac
import asyncio
import hashlib
import sqlite3
import threading
from urllib.parse import parse_qsl
from datetime import datetime, timedelta, date, time, timezone
from zoneinfo import ZoneInfo
from flask import Flask, request, jsonify, send_file
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    LabeledPrice, InputFile, WebAppInfo, MenuButtonWebApp
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, PreCheckoutQueryHandler, filters, ContextTypes
)

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "ВСТАВЬТЕ_СЮДА_ВАШ_ТОКЕН")
BASE_URL = (
    os.environ.get("BASE_URL")
    or os.environ.get("RENDER_EXTERNAL_URL")
    or "https://umnik.onrender.com"
).rstrip("/")

DB_PATH = "subscriptions.db"

ADMIN_IDS = [
    int(x.strip())
    for x in os.environ.get("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
]

# --- Лимиты бесплатной версии ---
FREE_MAX_SUBS = 3
FREE_MAX_REMINDERS = 1
FAMILY_MAX_MEMBERS = 3

# --- Цены в Telegram Stars (XTR) ---
PRICE_MONTH_STARS = 100
PRICE_YEAR_STARS = 800
PRICE_FAMILY_MONTH_STARS = 180
RECURRING_PERIOD_SEC = 2592000  # 30 дней

# --- Часовые пояса ---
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

# --- Категории ---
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
            created_at TEXT,
            is_frozen INTEGER DEFAULT 0
        )
    """)
    cur.execute("PRAGMA table_info(subs)")
    cols = [r[1] for r in cur.fetchall()]
    if "is_frozen" not in cols:
        cur.execute("ALTER TABLE subs ADD COLUMN is_frozen INTEGER DEFAULT 0")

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
    cur.execute("""
        CREATE TABLE IF NOT EXISTS family_links (
            owner_id INTEGER NOT NULL,
            member_id INTEGER PRIMARY KEY,
            created_at TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS history_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            month TEXT NOT NULL,
            total_monthly REAL NOT NULL,
            created_at TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS savings_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            monthly_amount REAL NOT NULL,
            action TEXT NOT NULL,
            created_at TEXT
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

def db_get_family_owner(member_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT owner_id FROM family_links WHERE member_id = ?", (member_id,))
    row = cur.fetchone()
    conn.close()
    return row[0] if row else None

def db_get_family_members(owner_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT member_id FROM family_links WHERE owner_id = ?", (owner_id,))
    rows = cur.fetchall()
    conn.close()
    return [r[0] for r in rows]

def db_add_family_member(owner_id, member_id):
    if owner_id == member_id:
        return False, "Нельзя добавить самого себя."
    if db_get_family_owner(member_id):
        return False, "Этот пользователь уже состоит в другой семье."
    members = db_get_family_members(owner_id)
    if len(members) >= FAMILY_MAX_MEMBERS:
        return False, f"Достигнут лимит: максимум {FAMILY_MAX_MEMBERS} участника."
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO family_links (owner_id, member_id, created_at) VALUES (?, ?, ?)",
        (owner_id, member_id, now_naive().isoformat()),
    )
    conn.commit()
    conn.close()
    return True, "Участник добавлен."

def db_remove_family_member(member_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("DELETE FROM family_links WHERE member_id = ?", (member_id,))
    conn.commit()
    conn.close()

def db_is_pro(user_id):
    until = db_get_pro_until(user_id)
    if until and until > now_naive():
        return True
    owner_id = db_get_family_owner(user_id)
    if owner_id:
        owner_until = db_get_pro_until(owner_id)
        if owner_until and owner_until > now_naive():
            return True
    return False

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
        "INSERT INTO subs (user_id, service_key, name, cost, cycle_days, next_date, created_at, is_frozen) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
        (user_id, service_key, name, cost, cycle_days, next_date_iso, now_naive().isoformat()),
    )
    conn.commit()
    conn.close()

def db_get_subs(user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT id, service_key, name, cost, cycle_days, next_date, is_frozen FROM subs "
        "WHERE user_id = ? ORDER BY is_frozen, next_date",
        (user_id,),
    )
    rows = cur.fetchall()
    conn.close()
    return rows

def db_get_sub_by_id(sub_id, user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT id, service_key, name, cost, cycle_days, next_date, is_frozen FROM subs "
        "WHERE id = ? AND user_id = ?",
        (sub_id, user_id),
    )
    row = cur.fetchone()
    conn.close()
    return row

def db_get_all_subs():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT id, user_id, service_key, name, cost, cycle_days, next_date, is_frozen FROM subs")
    rows = cur.fetchall()
    conn.close()
    return rows

def db_delete_sub(sub_id, user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("DELETE FROM subs WHERE id = ? AND user_id = ?", (sub_id, user_id))
    conn.commit()
    conn.close()

def db_set_sub_frozen(sub_id, user_id, frozen):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "UPDATE subs SET is_frozen = ? WHERE id = ? AND user_id = ?",
        (1 if frozen else 0, sub_id, user_id),
    )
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

    cur.execute("SELECT COUNT(*) FROM family_links")
    family_members = cur.fetchone()[0]
    conn.close()
    return total_users, active_pro, total_subs, users_with_subs, family_members

def db_get_last_snapshot(user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT month, total_monthly FROM history_snapshots "
        "WHERE user_id = ? ORDER BY id DESC LIMIT 1",
        (user_id,),
    )
    row = cur.fetchone()
    conn.close()
    return row

def db_save_snapshot(user_id, month_str, total_monthly):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT 1 FROM history_snapshots WHERE user_id = ? AND month = ?",
        (user_id, month_str),
    )
    exists = cur.fetchone()
    if not exists:
        cur.execute(
            "INSERT INTO history_snapshots (user_id, month, total_monthly, created_at) "
            "VALUES (?, ?, ?, ?)",
            (user_id, month_str, total_monthly, now_naive().isoformat()),
        )
        conn.commit()
    conn.close()

def db_log_saving(user_id, name, monthly_amount, action):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO savings_log (user_id, name, monthly_amount, action, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (user_id, name, monthly_amount, action, now_naive().isoformat()),
    )
    conn.commit()
    conn.close()

def db_get_savings(user_id):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT COUNT(*), COALESCE(SUM(monthly_amount), 0) FROM savings_log WHERE user_id = ?",
        (user_id,),
    )
    count, total = cur.fetchone()
    conn.close()
    return count, total

# --- Проверка initData Telegram WebApp ---
def verify_telegram_init_data(init_data: str, bot_token: str):
    try:
        parsed = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = parsed.pop("hash", None)
        if not received_hash:
            return None
        data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
        secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        calculated_hash = hmac.new(
            secret_key, data_check_string.encode(), hashlib.sha256
        ).hexdigest()
        if hmac.compare_digest(calculated_hash, received_hash):
            user = json.loads(parsed.get("user", "{}"))
            return user.get("id")
    except Exception:
        return None
    return None

# --- Flask + Mini App ---
app = Flask(__name__)

@app.route("/")
def home():
    return "Bot is running."

@app.route("/miniapp")
def miniapp():
    return send_file("miniapp.html")

@app.route("/api/summary", methods=["POST"])
def api_summary():
    data = request.get_json(silent=True) or {}
    init_data = data.get("initData", "")
    user_id = verify_telegram_init_data(init_data, TOKEN)
    if not user_id:
        return jsonify({"error": "unauthorized"}), 401

    profile = db_get_user_profile(user_id)
    name = profile[2] if profile and profile[2] else "Пользователь"

    subs_raw = db_get_subs(user_id)
    today = get_user_today(user_id)

    subs = []
    total_monthly = 0.0
    frozen_monthly = 0.0
    by_cat = {}

    for sub in subs_raw:
        sub_id, service_key, sub_name, cost, cycle_days, next_date_str, is_frozen = sub
        m = monthly_cost(cost, cycle_days)
        next_date = date.fromisoformat(next_date_str)
        days_left = (next_date - today).days
        cat = guess_category(service_key, sub_name)

        subs.append({
            "id": sub_id,
            "name": sub_name,
            "cost": cost,
            "cycle_days": cycle_days,
            "monthly": round(m, 2),
            "next_date": next_date.strftime("%d.%m.%Y"),
            "days_left": days_left,
            "is_frozen": bool(is_frozen),
            "category": cat,
        })

        if is_frozen:
            frozen_monthly += m
        else:
            total_monthly += m
            by_cat[cat] = by_cat.get(cat, 0.0) + m

    horizon = today + timedelta(days=30)
    by_date = {}
    for sub in subs_raw:
        sub_id, service_key, sub_name, cost, cycle_days, next_date_str, is_frozen = sub
        if is_frozen:
            continue
        next_date = date.fromisoformat(next_date_str)
        d = next_date
        while d <= horizon:
            if d >= today:
                by_date.setdefault(d, []).append((sub_name, cost))
            d += timedelta(days=cycle_days)

    calendar = []
    for i in range(30):
        d = today + timedelta(days=i)
        items = by_date.get(d, [])
        day_sum = sum(c for _, c in items)
        is_danger = len(items) >= 2 or (total_monthly > 0 and day_sum >= total_monthly * 0.4)
        calendar.append({
            "date": d.isoformat(),
            "day": d.day,
            "weekday": d.weekday(),
            "sum": round(day_sum, 2),
            "danger": bool(is_danger),
            "items": [n for n, _ in items],
        })

    by_category = []
    for cat, val in sorted(by_cat.items(), key=lambda x: -x[1]):
        pct = (val / total_monthly * 100) if total_monthly else 0
        by_category.append({
            "category": cat,
            "monthly": round(val, 2),
            "pct": round(pct, 1),
        })

    return jsonify({
        "user": {"name": name, "is_pro": db_is_pro(user_id)},
        "totals": {
            "monthly": round(total_monthly, 2),
            "yearly": round(total_monthly * 12, 2),
            "frozen_monthly": round(frozen_monthly, 2),
        },
        "subs": subs,
        "calendar": calendar,
        "by_category": by_category,
    })

def run_flask():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

# --- Клавиатуры ---
def main_menu_keyboard(user_id=None):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📱 Открыть приложение", web_app=WebAppInfo(url=f"{BASE_URL}/miniapp"))],
        [InlineKeyboardButton("📊 Мои расходы", callback_data="tracker")],
        [InlineKeyboardButton("➕ Добавить подписку", callback_data="addsub_start")],
        [InlineKeyboardButton("🎯 Детокс и Календарь", callback_data="smart_hub")],
        [InlineKeyboardButton("⏰ Напоминания", callback_data="reminders_menu")],
        [InlineKeyboardButton("📖 Как отменить", callback_data="instructions_menu")],
        [InlineKeyboardButton("🌍 Часовой пояс", callback_data="tz_menu")],
        [InlineKeyboardButton("👨‍👩‍👧 Семья и доступ", callback_data="family_menu")],
        [InlineKeyboardButton("⚖️ Права и возврат", callback_data="legal_menu")],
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
        [InlineKeyboardButton(f"⭐ Личный: 30 дней (авто) — {PRICE_MONTH_STARS} Stars", callback_data="buy:month")],
        [InlineKeyboardButton(f"⭐ Личный: 365 дней — {PRICE_YEAR_STARS} Stars", callback_data="buy:year")],
        [InlineKeyboardButton(f"👨‍👩‍👧 Семейный: 30 дней (авто) — {PRICE_FAMILY_MONTH_STARS} Stars", callback_data="buy:family_month")],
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

def legal_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📄 Скачать шаблон претензии", callback_data="legal_template")],
        [InlineKeyboardButton("◀️ В главное меню", callback_data="back")],
    ])

def smart_hub_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📅 Календарь опасных дней", callback_data="smart_calendar")],
        [InlineKeyboardButton("🎯 Детокс-аудит подписок", callback_data="detox_start")],
        [InlineKeyboardButton("🏆 Копилка экономии", callback_data="smart_savings")],
        [InlineKeyboardButton("◀️ В главное меню", callback_data="back")],
    ])

def family_upsell_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"⭐ Купить Семейный Премиум — {PRICE_FAMILY_MONTH_STARS} Stars/мес", callback_data="buy:family_month")],
        [InlineKeyboardButton("🔑 У меня есть код семьи", callback_data="family_enter_code")],
        [InlineKeyboardButton("◀️ В главное меню", callback_data="back")],
    ])

# --- Тексты / Сводки ---
def build_main_menu(user_id):
    subs = db_get_subs(user_id)
    active_subs = [s for s in subs if not s[6]]
    is_pro = db_is_pro(user_id)
    status = "💎 <b>Премиум активен</b>" if is_pro else "🆓 Бесплатный тариф"
    tz_name = db_get_tz(user_id)
    tz_label = TZ_PRESETS.get(tz_name, tz_name)

    if subs:
        total_monthly = sum(monthly_cost(sub[3], sub[4]) for sub in active_subs)
        frozen_note = f"\n⏸ Заморожено: <b>{len(subs) - len(active_subs)}</b>" if len(subs) > len(active_subs) else ""
        summary = (
            f"📊 Активных подписок: <b>{len(active_subs)}</b>{frozen_note}\n"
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
            "Нажмите «➕ Добавить подписку», чтобы начать учитывать расходы.\n"
            "💡 Также можно переслать боту SMS/пуш о списании — я распознаю сумму и предложу добавить.",
            [[InlineKeyboardButton("➕ Добавить подписку", callback_data="addsub_start")]],
            0.0,
        )

    lines = [
        "📊 <b>Ваши подписки</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    monthly_total = 0.0
    frozen_monthly = 0.0
    keyboard = []
    today = get_user_today(user_id)

    for sub in subs:
        sub_id, service_key, name, cost, cycle_days, next_date_str, is_frozen = sub
        next_date = date.fromisoformat(next_date_str)
        days_left = (next_date - today).days
        monthly = monthly_cost(cost, cycle_days)
        if cycle_days == 30:
            cycle_text = "мес"
        elif cycle_days == 365:
            cycle_text = "год"
        else:
            cycle_text = f"{cycle_days} дн"

        if is_frozen:
            frozen_monthly += monthly
            lines.append(
                f"⏸ <b>{name}</b> — {cost:.0f} ₽/{cycle_text} (заморожена)\n"
                f"  📅 {next_date.strftime('%d.%m.%Y')}"
            )
            keyboard.append([
                InlineKeyboardButton(f"▶️ Разморозить «{name}»", callback_data=f"unfreeze:{sub_id}"),
                InlineKeyboardButton("❌", callback_data=f"delsub:{sub_id}"),
            ])
        else:
            monthly_total += monthly
            lines.append(
                f"• <b>{name}</b> — {cost:.0f} ₽/{cycle_text}\n"
                f"  📅 {next_date.strftime('%d.%m.%Y')} (через {days_left} дн.)"
            )
            keyboard.append([
                InlineKeyboardButton(f"⏸ Заморозить «{name}»", callback_data=f"freeze:{sub_id}"),
                InlineKeyboardButton("❌ Удалить", callback_data=f"delsub:{sub_id}"),
            ])

    yearly_total = monthly_total * 12
    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"💰 <b>Активно в месяц:</b> ~{monthly_total:.0f} ₽")
    lines.append(f"💰 <b>Активно в год:</b> ~{yearly_total:.0f} ₽")
    if frozen_monthly > 0:
        lines.append(f"⏸ Заморожено: ~{frozen_monthly:.0f} ₽/мес")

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
    frozen_monthly = 0.0
    max_sub = None
    cycle_monthly = 0.0
    cycle_yearly = 0.0
    next_30_days = 0.0
    media_count = 0
    active_media_costs = []
    frozen_count = 0

    for sub in subs:
        sub_id, service_key, name, cost, cycle_days, next_date_str, is_frozen = sub
        m = monthly_cost(cost, cycle_days)
        if is_frozen:
            frozen_count += 1
            frozen_monthly += m
            continue

        total_monthly += m
        cat = guess_category(service_key, name)
        by_cat[cat] = by_cat.get(cat, 0.0) + m
        if "Кино" in cat:
            media_count += 1
            active_media_costs.append((name, m))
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

    avg = total_monthly / max(1, len(subs) - frozen_count)

    lines = [
        "📈 <b>Расширенная аналитика</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"📅 Прогноз списаний на 30 дней: <b>~{next_30_days:.0f} ₽</b>",
        f"📊 Средний чек: <b>~{avg:.0f} ₽/мес</b>",
    ]
    if max_sub:
        lines.append(f"💸 Самая дорогая: <b>{max_sub[0]}</b> (~{max_sub[1]:.0f} ₽/мес)")

    lines.append("\n<b>По категориям (активные):</b>")
    for cat, val in sorted(by_cat.items(), key=lambda x: -x[1]):
        pct = (val / total_monthly * 100) if total_monthly else 0
        lines.append(f"• {cat}: {val:.0f} ₽ ({pct:.0f}%)")

    lines.append("\n<b>По типу оплаты:</b>")
    lines.append(f"• Ежемесячные: {cycle_monthly:.0f} ₽/мес")
    lines.append(f"• Годовые: {cycle_yearly:.0f} ₽/мес (в пересчёте)")

    if frozen_count:
        lines.append(f"⏸ Заморожено подписок: <b>{frozen_count}</b> (~{frozen_monthly:.0f} ₽/мес экономии)")

    tips = []
    if media_count >= 2:
        media_total = sum(c for _, c in active_media_costs)
        min_cost = min(active_media_costs, key=lambda x: x[1])
        tips.append(
            f"🎬 У вас <b>{media_count}</b> видеосервиса на {media_total:.0f} ₽/мес. "
            f"Если отключить «{min_cost[0]}», экономия ~{min_cost[1]:.0f} ₽/мес (~{min_cost[1]*12:.0f} ₽/год)."
        )
    if max_sub and total_monthly > 0 and (max_sub[1] / total_monthly) >= 0.4:
        pct = max_sub[1] / total_monthly * 100
        tips.append(
            f"💸 «{max_sub[0]}» занимает <b>{pct:.0f}%</b> всех расходов. Проверьте, нужен ли этот тариф."
        )
    if cycle_yearly > cycle_monthly and cycle_yearly > 0:
        tips.append(
            "📅 Значительная часть расходов — годовые подписки. Помните, что они списываются разово крупной суммой."
        )

    if tips:
        lines.append("\n💡 <b>Советник по экономии:</b>")
        for t in tips:
            lines.append(f"• {t}")

    current_month = today.strftime("%Y-%m")
    last_snap = db_get_last_snapshot(user_id)
    if last_snap:
        last_month, last_total = last_snap
        if last_month != current_month:
            diff = total_monthly - last_total
            sign = "▲" if diff > 0 else ("▼" if diff < 0 else "=")
            lines.append(
                f"\n📉 <b>Динамика ({last_month} → {current_month}):</b> "
                f"{sign} {abs(diff):.0f} ₽/мес"
            )
    db_save_snapshot(user_id, current_month, total_monthly)

    lines.append("\n━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"💰 Всего активно: <b>~{total_monthly:.0f} ₽/мес</b> (~{total_monthly * 12:.0f} ₽/год)")

    kb = [[InlineKeyboardButton("📤 Экспорт в CSV", callback_data="export_csv")]]
    kb.append([InlineKeyboardButton("🏠 В главное меню", callback_data="back")])
    return "\n".join(lines), InlineKeyboardMarkup(kb)

# --- Новые фишки: Календарь, Детокс, Копилка ---
def build_calendar(user_id):
    subs = [s for s in db_get_subs(user_id) if not s[6]]
    if not subs:
        return "📭 Нет активных подписок для прогноза.", InlineKeyboardMarkup([
            [InlineKeyboardButton("◀️ Назад", callback_data="smart_hub")],
        ])

    today = get_user_today(user_id)
    horizon = today + timedelta(days=30)
    by_date = {}
    total_monthly = sum(monthly_cost(s[3], s[4]) for s in subs)

    for sub in subs:
        sub_id, service_key, name, cost, cycle_days, next_date_str, _ = sub
        next_date = date.fromisoformat(next_date_str)
        d = next_date
        while d <= horizon:
            if d >= today:
                by_date.setdefault(d, []).append((name, cost))
            d += timedelta(days=cycle_days)

    if not by_date:
        return "📅 В ближайшие 30 дней списаний не ожидается.", InlineKeyboardMarkup([
            [InlineKeyboardButton("◀️ Назад", callback_data="smart_hub")],
        ])

    lines = [
        "📅 <b>Календарь списаний (30 дней)</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    for d in sorted(by_date.keys()):
        items = by_date[d]
        day_sum = sum(c for _, c in items)
        is_red = len(items) >= 2 or (total_monthly > 0 and day_sum >= total_monthly * 0.4)
        prefix = "🔴" if is_red else "🟢"
        names_str = ", ".join(f"{n} ({c:.0f} ₽)" for n, c in items)
        lines.append(f"{prefix} <b>{d.strftime('%d.%m')}</b> — <b>{day_sum:.0f} ₽</b>\n   {names_str}")

    red_days = sum(
        1 for d, items in by_date.items()
        if len(items) >= 2 or (total_monthly > 0 and sum(c for _, c in items) >= total_monthly * 0.4)
    )
    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"🔴 Опасных дней (2+ списания или крупная сумма): <b>{red_days}</b>")
    lines.append("💡 В такие дни деньги уходят пачкой — держите запас на карте.")

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("◀️ Назад", callback_data="smart_hub")],
        [InlineKeyboardButton("🏠 В главное меню", callback_data="back")],
    ])
    return "\n".join(lines), kb

def build_savings_view(user_id):
    count, total = db_get_savings(user_id)
    lines = [
        "🏆 <b>Копилка экономии</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"Действий по экономии: <b>{count}</b>",
        f"Сэкономлено в месяц: <b>~{total:.0f} ₽</b>",
        f"Потенциал за год: <b>~{total * 12:.0f} ₽</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        "Сюда попадают суммы замороженных и удалённых подписок. Замораживайте лишнее — и копилка растёт.",
    ]
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📅 Календарь", callback_data="smart_calendar")],
        [InlineKeyboardButton("🎯 Детокс-аудит", callback_data="detox_start")],
        [InlineKeyboardButton("◀️ Назад", callback_data="smart_hub")],
    ])
    return "\n".join(lines), kb

async def show_detox_question(query, context):
    queue = context.user_data.get("detox_queue", [])
    idx = context.user_data.get("detox_index", 0)
    if idx >= len(queue):
        await finish_detox(query, context)
        return
    sub_id = queue[idx]
    sub = db_get_sub_by_id(sub_id, query.from_user.id)
    if not sub:
        context.user_data["detox_index"] = idx + 1
        await show_detox_question(query, context)
        return
    _, service_key, name, cost, cycle_days, next_date_str, is_frozen = sub
    m = monthly_cost(cost, cycle_days)
    total_q = len(queue)
    text = (
        f"🎯 <b>Детокс-аудит</b> ({idx + 1} из {total_q})\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"Сервис: <b>{name}</b>\n"
        f"Стоимость: <b>{m:.0f} ₽/мес</b> (~{m * 12:.0f} ₽/год)\n\n"
        "Как часто вы этим реально пользуетесь?"
    )
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Часто", callback_data=f"detox_ans:{sub_id}:yes")],
        [InlineKeyboardButton("🤔 Редко", callback_data=f"detox_ans:{sub_id}:rare")],
        [InlineKeyboardButton("❌ Не пользуюсь", callback_data=f"detox_ans:{sub_id}:no")],
        [InlineKeyboardButton("⏹ Прервать аудит", callback_data="smart_hub")],
    ])
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)

async def finish_detox(query, context):
    wasted = context.user_data.get("detox_wasted", [])
    context.user_data.pop("detox_queue", None)
    context.user_data.pop("detox_index", None)
    context.user_data.pop("detox_wasted", None)

    if not wasted:
        text = (
            "🎉 <b>Детокс завершён!</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "Вы активно пользуетесь всеми подписками. Отличный баланс!"
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("◀️ Назад", callback_data="smart_hub")],
        ])
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)
        return

    total_save = sum(m for _, m, _ in wasted)
    lines = [
        "🎯 <b>Детокс завершён!</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"Подписок, которые вы не используете или используете редко: <b>{len(wasted)}</b>",
        f"Потенциальная экономия: <b>~{total_save:.0f} ₽/мес</b> (~{total_save * 12:.0f} ₽/год)",
        "━━━━━━━━━━━━━━━━━━━━",
        "Рекомендую заморозить или отменить:",
    ]
    kb_rows = []
    for sub_id, m, name in wasted:
        lines.append(f"• <b>{name}</b> — {m:.0f} ₽/мес")
        kb_rows.append([InlineKeyboardButton(
            f"⏸ Заморозить «{name}»",
            callback_data=f"freeze:{sub_id}",
        )])
    kb_rows.append([InlineKeyboardButton("◀️ Назад", callback_data="smart_hub")])
    await query.edit_message_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(kb_rows),
    )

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
        sub_id, user_id, service_key, name, cost, cycle_days, next_date_str, is_frozen = sub
        if is_frozen:
            continue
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
                "Если не планируете продлевать — самое время отменить или заморозить подписку."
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
    context.user_data.pop("pending_import", None)
    context.user_data.pop("detox_queue", None)
    context.user_data.pop("detox_index", None)
    context.user_data.pop("detox_wasted", None)

    if context.args and context.args[0].startswith("family_"):
        raw = context.args[0].replace("family_", "", 1)
        if raw.isdigit():
            owner_id = int(raw)
            user_id = update.effective_user.id
            owner_until = db_get_pro_until(owner_id)
            if not (owner_until and owner_until > now_naive()):
                await update.message.reply_text("❌ Владелец семьи сейчас не имеет активного Премиума.")
            else:
                ok, msg = db_add_family_member(owner_id, user_id)
                if ok:
                    await update.message.reply_text(
                        "✅ Вы подключены к семейному Премиуму! Теперь вам доступны все Премиум-функции.",
                        reply_markup=back_keyboard(),
                    )
                else:
                    await update.message.reply_text(f"❌ {msg}")

    user_id = update.effective_user.id
    await update.message.reply_text(
        build_main_menu(user_id),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(user_id),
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
    context.user_data.pop("pending_import", None)
    context.user_data.pop("detox_queue", None)
    context.user_data.pop("detox_index", None)
    context.user_data.pop("detox_wasted", None)
    await update.message.reply_text("Отменено.", reply_markup=back_keyboard())

# --- Платежи ---
async def send_star_invoice(chat_id, context, plan):
    if plan == "month":
        title = "Личный Премиум на 30 дней (автопродление)"
        desc = "Безлимитные подписки, напоминания, аналитика и детокс. Продлевается автоматически."
        amount = PRICE_MONTH_STARS
        payload = "pro_month"
        await context.bot.send_invoice(
            chat_id=chat_id,
            title=title,
            description=desc,
            payload=payload,
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label=title, amount=amount)],
            subscription_period=RECURRING_PERIOD_SEC,
        )
    elif plan == "family_month":
        title = "Семейный Премиум на 30 дней (автопродление)"
        desc = "Премиум для вас и ещё 3 человек. До 4 аккаунтов по цене 45 Stars с человека."
        amount = PRICE_FAMILY_MONTH_STARS
        payload = "pro_family_month"
        await context.bot.send_invoice(
            chat_id=chat_id,
            title=title,
            description=desc,
            payload=payload,
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label=title, amount=amount)],
            subscription_period=RECURRING_PERIOD_SEC,
        )
    else:
        title = "Премиум на 365 дней"
        desc = "Год без ограничений: подписки, напоминания, аналитика, детокс и семья до 3 человек."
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

    if payload in ("pro_month", "pro_family_month"):
        days = 30
    else:
        days = 365
    current = db_get_pro_until(user_id)
    base = current if current and current > now_naive() else now_naive()
    new_until = base + timedelta(days=days)
    db_set_pro(user_id, new_until)

    recurring_note = ""
    if getattr(payment, "is_recurring", False) or getattr(payment, "is_first_recurring", False):
        recurring_note = "\n🔄 Автопродление активно. Следующее списание произойдёт автоматически через 30 дней."

    family_note = ""
    if payload == "pro_family_month":
        family_note = (
            "\n\n👨‍👩‍👧 <b>Семейный доступ активирован!</b>\n"
            "Откройте «👨‍👩‍👧 Семья и доступ» — там ваш код приглашения и ссылка для до 3 участников."
        )

    await update.message.reply_text(
        "🎉 <b>Оплата прошла успешно!</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"Премиум активен до <b>{new_until.strftime('%d.%m.%Y')}</b>.{recurring_note}{family_note}",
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
    writer.writerow(["Сервис", "Стоимость", "Период (дней)", "Следующее списание", "Статус"])
    for _, _, name, cost, cycle_days, next_date_str, is_frozen in subs:
        writer.writerow([
            name, f"{cost:.0f}", cycle_days, next_date_str,
            "заморожена" if is_frozen else "активна"
        ])
    data = buf.getvalue().encode("utf-8-sig")
    file = InputFile(data, filename="subscriptions.csv")
    await context.bot.send_document(chat_id=query.message.chat_id, document=file)
    await query.edit_message_text(
        "📤 Файл с вашими подписками отправлен выше.",
        reply_markup=back_keyboard(),
    )

# --- Юридическая памятка ---
async def send_legal_template(query, context, user_id):
    profile = db_get_user_profile(user_id)
    name = (profile[2] if profile and profile[2] else "Пользователь")
    today_str = datetime.now().strftime("%d.%m.%Y")
    text = (
        f"В {name}\n"
        f"Дата: {today_str}\n\n"
        "ПРЕТЕНЗИЯ / ЗАЯВЛЕНИЕ О ВОЗВРАТЕ ДЕНЕЖНЫХ СРЕДСТВ\n\n"
        "Прошу вернуть денежные средства, списанные за продление подписки без моего явного согласия.\n"
        "Согласно Федеральному закону № 376-ФЗ (вступает в силу с 01.03.2026), онлайн-сервисы обязаны "
        "получать явное согласие на автоматические списания и предоставлять простой способ отмены подписки.\n\n"
        "Сумма списания: ___________ руб.\n"
        "Дата списания: ___________\n"
        "Наименование сервиса: ___________\n\n"
        "Прошу рассмотреть обращение и вернуть средства в течение 10 рабочих дней.\n"
        "В случае отказа буду вынужден(а) обратиться в Роспотребнадзор и банк для оспаривания операции.\n\n"
        "Подпись: ___________"
    )
    data = text.encode("utf-8-sig")
    file = InputFile(data, filename="pretenziya_vozvrat.txt")
    await context.bot.send_document(chat_id=query.message.chat_id, document=file)
    await query.edit_message_text(
        "📄 Шаблон претензии отправлен выше. Заполните пропуски и отправьте в поддержку сервиса или в банк.",
        reply_markup=back_keyboard(),
    )

# --- Админские экраны ---
async def adm_show_stats(query, context):
    total_users, active_pro, total_subs, users_with_subs, family_members = db_get_stats()
    all_subs = db_get_all_subs()
    total_monthly_volume = sum(monthly_cost(s[4], s[5]) for s in all_subs if not s[7])
    reminders_count = len([
        j for j in context.job_queue.jobs()
        if j.name and j.name.startswith("remind_")
    ])
    frozen_subs = sum(1 for s in all_subs if s[7])

    text = (
        "📊 <b>Статистика бота</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 Пользователей всего: <b>{total_users}</b>\n"
        f"💎 Активных Премиумов: <b>{active_pro}</b>\n"
        f"👨‍👩‍👧 Участников семей: <b>{family_members}</b>\n"
        f"📋 Подписок в трекере: <b>{total_subs}</b> (заморожено: {frozen_subs})\n"
        f"👤 Пользуются трекером: <b>{users_with_subs}</b>\n"
        f"⏰ Активных напоминаний: <b>{reminders_count}</b>\n"
        f"💰 Суммарный оборот активных подписок: <b>~{total_monthly_volume:.0f} ₽/мес</b>\n"
        f"   (~{total_monthly_volume * 12:.0f} ₽/год)\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"💵 Цены: личный {PRICE_MONTH_STARS} Stars/мес, семейный {PRICE_FAMILY_MONTH_STARS} Stars/мес, год {PRICE_YEAR_STARS} Stars"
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
        status = "💎 pro" if db_is_pro(uid) else "🆓 free"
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
    elif db_is_pro(uid):
        status = "💎 Премиум через семейный доступ"
    else:
        status = "🆓 Бесплатный тариф"

    subs_monthly = sum(monthly_cost(s[3], s[4]) for s in subs if not s[6])
    tz_name = db_get_tz(uid)
    tz_label = TZ_PRESETS.get(tz_name, tz_name)
    owner = db_get_family_owner(uid)
    members = db_get_family_members(uid)
    family_info = ""
    if owner:
        family_info = f"\n👨‍👩‍👧 В семье у: <code>{owner}</code>"
    if members:
        family_info += f"\n👨‍👩‍👧 Участников: {len(members)}"
    saved_cnt, saved_sum = db_get_savings(uid)

    text = (
        f"👤 <b>Пользователь {uid}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"Имя: <b>{uname}</b>\n"
        f"Статус: {status}\n"
        f"🌍 Часовой пояс: <b>{tz_label}</b>{family_info}\n"
        f"Подписок в трекере: <b>{len(subs)}</b>\n"
        f"Расходы: <b>~{subs_monthly:.0f} ₽/мес</b>\n"
        f"🏆 В копилке: <b>~{saved_sum:.0f} ₽/мес</b> ({saved_cnt} действ.)"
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

# --- Семейный экран ---
async def build_family_view(user_id, context):
    owner_id = db_get_family_owner(user_id)
    pro_until = db_get_pro_until(user_id)
    is_owner_pro = bool(pro_until and pro_until > now_naive())

    if owner_id:
        lines = [
            "👨‍👩‍👧 <b>Семейный доступ</b>",
            "━━━━━━━━━━━━━━━━━━━━",
            f"Вы подключены к семье пользователя <code>{owner_id}</code>.",
            "Все Премиум-функции доступны вам бесплатно, пока у владельца активен Премиум.",
        ]
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("❌ Выйти из семьи", callback_data="family_leave")],
            [InlineKeyboardButton("◀️ В главное меню", callback_data="back")],
        ])
        return "\n".join(lines), kb

    if not is_owner_pro:
        monthly_individual_4 = PRICE_MONTH_STARS * 4
        saving = monthly_individual_4 - PRICE_FAMILY_MONTH_STARS
        per_person = PRICE_FAMILY_MONTH_STARS / 4
        text = (
            "👨‍👩‍👧 <b>Семейный Премиум</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "Подключите Премиум для себя и ещё <b>3 человек</b> (всего 4 аккаунта).\n\n"
            f"💰 Стоимость: <b>{PRICE_FAMILY_MONTH_STARS} Stars/мес</b>\n"
            f"👤 В пересчёте: всего <b>~{per_person:.0f} Stars с человека</b>\n"
            f"📉 Выгода против 4 личных подписок: <b>экономия {saving} Stars/мес</b> "
            f"(в год ~{saving * 12} Stars)\n\n"
            "Что получает каждый участник:\n"
            "• ♾ Безлимитные подписки в трекере\n"
            "• ⏸ Заморозка подписок\n"
            "• 🎯 Детокс-аудит, календарь опасных дней и копилка экономии\n"
            "• 📈 Расширенная аналитика и CSV\n"
            "• ⚠️ Ранние предупреждения о списаниях\n\n"
            "Если вам уже дали код семьи — введите его ниже."
        )
        return text, family_upsell_keyboard()

    members = db_get_family_members(user_id)
    lines = [
        "👨‍👩‍👧 <b>Семейный доступ</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"💎 Ваш Премиум активен до <b>{pro_until.strftime('%d.%m.%Y')}</b>",
        f"\nВаш код приглашения: <code>FAM-{user_id}</code>",
    ]
    try:
        bot_username = context.bot.username
        if bot_username:
            lines.append(f"Или ссылка: https://t.me/{bot_username}?start=family_{user_id}")
    except Exception:
        pass

    lines.append(f"\nУчастники ({len(members)}/{FAMILY_MAX_MEMBERS}):")
    kb_rows = []
    if not members:
        lines.append("• Пока никого нет.")
    for m in members:
        prof = db_get_user_profile(m)
        uname = f"@{prof[1]}" if prof and prof[1] else (prof[2] if prof and prof[2] else str(m))
        lines.append(f"• <code>{m}</code> — {uname}")
        kb_rows.append([InlineKeyboardButton(f"❌ Удалить {m}", callback_data=f"family_rm:{m}")])

    kb_rows.append([InlineKeyboardButton("➕ Ввести код семьи (если вы участник)", callback_data="family_enter_code")])
    kb_rows.append([InlineKeyboardButton("◀️ В главное меню", callback_data="back")])
    return "\n".join(lines), InlineKeyboardMarkup(kb_rows)

# --- Импорт SMS ---
def parse_sms_spending(text):
    if not text:
        return None
    m = re.search(r"(\d+(?:[.,]\d{1,2})?)\s*(?:₽|руб\.?|rub|rub\.)", text, re.IGNORECASE)
    if not m:
        return None
    amount_str = m.group(1).replace(",", ".")
    try:
        amount = float(amount_str)
    except ValueError:
        return None
    if amount <= 0 or amount > 1000000:
        return None

    cleaned = text
    cleaned = re.sub(r"\d+(?:[.,]\d{1,2})?\s*(?:₽|руб\.?|rub|rub\.)", "", cleaned, flags=re.IGNORECASE)
    for kw in ("списание", "оплата", "покупка", "платеж", "подписка", "продление"):
        cleaned = re.sub(kw, "", cleaned, flags=re.IGNORECASE)
    words = re.findall(r"[A-Za-zА-Яа-яЁё0-9\+\.\-]{3,}", cleaned)
    bank_words = {"сбербанк", "сбер", "тинькофф", "тбанк", "альфа", "банк", "карта", "операция", "баланс"}
    name = "Импортированная подписка"
    for w in words:
        if w.lower() not in bank_words:
            name = w.capitalize()[:40]
            break
    return {"name": name, "cost": amount}

# --- Обработчик кнопок ---
async def button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    db_register_user(query.from_user)
    context.user_data.pop("awaiting_date", None)
    context.user_data.pop("admin_state", None)
    user_id = query.from_user.id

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

    if data == "smart_hub":
        if not db_is_pro(user_id):
            await query.edit_message_text(
                "🎯 <b>Детокс и Календарь списаний</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "Наша Премиум-фишка, которая помогает реально экономить:\n\n"
                "📅 <b>Календарь опасных дней</b> — покажет все списания на 30 дней вперёд "
                "и подсветит дни, когда деньги уходят пачкой.\n"
                "🎯 <b>Детокс-аудит</b> — пройдёт по вашим подпискам и спросит, чем вы реально пользуетесь. "
                "Посчитает потенциальную экономию.\n"
                "🏆 <b>Копилка экономии</b> — считает, сколько вы уже сэкономили на заморозке и отмене.\n\n"
                "Оформите Премиум, чтобы открыть эти инструменты.",
                parse_mode="HTML",
                reply_markup=upsell_keyboard(),
            )
            return
        await query.edit_message_text(
            "🎯 <b>Детокс и Календарь</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "Выберите инструмент:",
            parse_mode="HTML",
            reply_markup=smart_hub_keyboard(),
        )
        return

    if data == "smart_calendar":
        if not db_is_pro(user_id):
            await query.edit_message_text(
                "🔒 Календарь опасных дней доступен в Премиуме.",
                parse_mode="HTML",
                reply_markup=upsell_keyboard(),
            )
            return
        text, kb = build_calendar(user_id)
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)
        return

    if data == "smart_savings":
        if not db_is_pro(user_id):
            await query.edit_message_text(
                "🔒 Копилка экономии доступна в Премиуме.",
                parse_mode="HTML",
                reply_markup=upsell_keyboard(),
            )
            return
        text, kb = build_savings_view(user_id)
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=kb)
        return

    if data == "detox_start":
        if not db_is_pro(user_id):
            await query.edit_message_text(
                "🔒 Детокс-аудит доступен в Премиуме.",
                parse_mode="HTML",
                reply_markup=upsell_keyboard(),
            )
            return
        subs = [s for s in db_get_subs(user_id) if not s[6]]
        if not subs:
            await query.edit_message_text(
                "📭 Нет активных подписок для аудита. Сначала добавьте подписки.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("➕ Добавить", callback_data="addsub_start")],
                    [InlineKeyboardButton("◀️ Назад", callback_data="smart_hub")],
                ]),
            )
            return
        context.user_data["detox_queue"] = [s[0] for s in subs]
        context.user_data["detox_index"] = 0
        context.user_data["detox_wasted"] = []
        await show_detox_question(query, context)
        return

    if data.startswith("detox_ans:"):
        _, sub_id_str, ans = data.split(":")
        sub_id = int(sub_id_str)
        sub = db_get_sub_by_id(sub_id, user_id)
        queue = context.user_data.get("detox_queue", [])
        idx = context.user_data.get("detox_index", 0)
        if sub and ans in ("rare", "no"):
            m = monthly_cost(sub[3], sub[4])
            wasted = context.user_data.setdefault("detox_wasted", [])
            wasted.append((sub_id, m, sub[2]))
        context.user_data["detox_index"] = idx + 1
        await show_detox_question(query, context)
        return

    if data == "family_menu":
        text, kb = await build_family_view(user_id, context)
        await query.edit_message_text(
            text, parse_mode="HTML", reply_markup=kb, disable_web_page_preview=True
        )
        return

    if data == "family_enter_code":
        context.user_data["state"] = {"type": "family_code"}
        await query.edit_message_text(
            "👨‍👩‍👧 Введите код семьи, который вам дал владелец Премиума.\n"
            "Формат: <code>FAM-123456789</code> (или просто число).\n\n"
            "Для отмены введите /cancel.",
            parse_mode="HTML",
        )
        return

    if data.startswith("family_rm:"):
        member_id = int(data.split(":", 1)[1])
        if db_get_family_owner(member_id) == user_id:
            db_remove_family_member(member_id)
            text, kb = await build_family_view(user_id, context)
            await query.edit_message_text(
                "✅ Участник удалён.\n\n" + text,
                parse_mode="HTML",
                reply_markup=kb,
                disable_web_page_preview=True,
            )
        else:
            await query.answer("Нет прав", show_alert=True)
        return

    if data == "family_leave":
        db_remove_family_member(user_id)
        text, kb = await build_family_view(user_id, context)
        await query.edit_message_text(
            "✅ Вы вышли из семьи.\n\n" + text,
            parse_mode="HTML",
            reply_markup=kb,
            disable_web_page_preview=True,
        )
        return

    if data == "legal_menu":
        text = (
            "⚖️ <b>Ваши права при списании за подписки</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "С 1 марта 2026 года действует Федеральный закон № 376-ФЗ:\n"
            "• Сервисы обязаны получать явное согласие на автопродление.\n"
            "• Отписка должна быть доступна в 2 клика.\n"
            "• Незаконно списанные деньги можно вернуть.\n\n"
            "Если деньги списали без согласия:\n"
            "1. Отмените подписку в сервисе.\n"
            "2. Напишите в поддержку требование о возврате.\n"
            "3. Если отказали — обратитесь в банк (оспаривание операции) или Роспотребнадзор.\n\n"
            "Можно скачать готовый шаблон претензии ниже."
        )
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=legal_keyboard())
        return

    if data == "legal_template":
        await send_legal_template(query, context, user_id)
        return

    if data == "import_confirm":
        pending = context.user_data.get("pending_import")
        if not pending:
            await query.edit_message_text("Данные импорта устарели. Попробуйте снова.")
            return
        next_date = date.today() + timedelta(days=pending.get("cycle_days", 30))
        db_add_sub(
            user_id=user_id,
            service_key=None,
            name=pending["name"],
            cost=pending["cost"],
            cycle_days=pending.get("cycle_days", 30),
            next_date_iso=next_date.isoformat(),
        )
        context.user_data.pop("pending_import", None)
        text, kb, _ = build_subs_summary(user_id)
        await query.edit_message_text(
            f"✅ Подписка <b>{pending['name']}</b> ({pending['cost']:.0f} ₽/мес) добавлена!\n\n" + text,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(kb),
        )
        return

    if data == "import_rename":
        pending = context.user_data.get("pending_import")
        if not pending:
            await query.edit_message_text("Данные импорта устарели.")
            return
        context.user_data["state"] = {"type": "import_rename"}
        await query.edit_message_text(
            "✏️ Введите новое название для подписки:",
            parse_mode="HTML",
        )
        return

    if data == "import_cancel":
        context.user_data.pop("pending_import", None)
        await query.edit_message_text("Импорт отменён.", reply_markup=back_keyboard())
        return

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

    if data.startswith("freeze:"):
        if not db_is_pro(user_id):
            await query.edit_message_text(
                "🔒 <b>Заморозка подписок доступна в Премиуме</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "Оформите Премиум, чтобы замораживать подписки и не платить за них, сохраняя историю и даты.",
                parse_mode="HTML",
                reply_markup=upsell_keyboard(),
            )
            return
        sub_id = int(data.split(":", 1)[1])
        sub = db_get_sub_by_id(sub_id, user_id)
        if sub and not sub[6]:
            m = monthly_cost(sub[3], sub[4])
            db_log_saving(user_id, sub[2], m, "frozen")
        db_set_sub_frozen(sub_id, user_id, True)
        text, kb, _ = build_subs_summary(user_id)
        await query.edit_message_text(
            "⏸ Подписка заморожена. Предупреждения отключены, сумма добавлена в копилку экономии.\n\n" + text,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(kb),
        )
        return

    if data.startswith("unfreeze:"):
        sub_id = int(data.split(":", 1)[1])
        db_set_sub_frozen(sub_id, user_id, False)
        text, kb, _ = build_subs_summary(user_id)
        await query.edit_message_text(
            "▶️ Подписка разморожена. Предупреждения снова активны.\n\n" + text,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(kb),
        )
        return

    if data == "back":
        context.user_data.pop("state", None)
        await query.edit_message_text(
            build_main_menu(user_id),
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(user_id),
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
                "Оформите Премиум, чтобы видеть разбивку по категориям, прогноз списаний на 30 дней, советник по экономии, динамику и экспорт в CSV.",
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
        owner_id = db_get_family_owner(user_id)
        if is_pro and until and until > now_naive():
            status = f"💎 Премиум активен до <b>{until.strftime('%d.%m.%Y')}</b>"
        elif is_pro and owner_id:
            status = f"💎 Премиум через семью (владелец <code>{owner_id}</code>)"
        else:
            status = "🆓 У вас бесплатный тариф"
        text = (
            "💎 <b>Премиум-подписка Умник</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"{status}\n\n"
            "Что даёт Премиум:\n"
            "• ♾ Безлимитные подписки в трекере\n"
            "• ⏸ Заморозка подписок\n"
            "• 🎯 Детокс-аудит, календарь опасных дней, копилка экономии\n"
            "• ♾ Безлимитные напоминания\n"
            "• ⚠️ Предупреждения о списаниях за 3 дня, 1 день и в день оплаты\n"
            "• 📈 Расширенная аналитика и советник по экономии\n"
            "• 👨‍👩‍👧 Семейный доступ до 3 человек (с тарифом «Семейный»)\n"
            "• 📤 Экспорт в CSV\n\n"
            f"Личный: {PRICE_MONTH_STARS} Stars/30 дней (авто) или {PRICE_YEAR_STARS} Stars/год.\n"
            f"Семейный: {PRICE_FAMILY_MONTH_STARS} Stars/мес на 4 человек (выгоднее в {PRICE_MONTH_STARS * 4 / PRICE_FAMILY_MONTH_STARS:.1f} раза)."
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
        active_count = sum(1 for s in subs if not s[6])
        if active_count >= FREE_MAX_SUBS and not db_is_pro(user_id):
            await query.edit_message_text(
                "🔒 <b>Достигнут лимит бесплатной версии</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                f"В бесплатном тарифе можно хранить до {FREE_MAX_SUBS} активных подписок.\n\n"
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
        sub = db_get_sub_by_id(sub_id, user_id)
        if sub and not sub[6]:
            m = monthly_cost(sub[3], sub[4])
            db_log_saving(user_id, sub[2], m, "deleted")
        db_delete_sub(sub_id, user_id)
        text, kb, _ = build_subs_summary(user_id)
        await query.edit_message_text(
            "✅ Подписка удалена. Сумма добавлена в копилку экономии.\n\n" + text,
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

    state = context.user_data.get("state")
    if state:
        stype = state.get("type")

        if stype == "family_code":
            raw = text.upper().replace("FAM-", "").strip()
            if not raw.isdigit():
                await update.message.reply_text(
                    "❌ Неверный формат. Введите <code>FAM-123456789</code> или просто число.\n"
                    "Или /cancel.",
                    parse_mode="HTML",
                )
                return
            owner_id = int(raw)
            owner_until = db_get_pro_until(owner_id)
            if not (owner_until and owner_until > now_naive()):
                await update.message.reply_text("❌ У владельца этого кода не активен Премиум.")
                return
            ok, msg = db_add_family_member(owner_id, user_id)
            context.user_data.pop("state", None)
            if ok:
                await update.message.reply_text(
                    "✅ Вы подключены к семейному Премиуму!",
                    reply_markup=back_keyboard(),
                )
            else:
                await update.message.reply_text(f"❌ {msg}")
            return

        if stype == "import_rename":
            pending = context.user_data.get("pending_import")
            if not pending:
                context.user_data.pop("state", None)
                return
            pending["name"] = text[:50]
            context.user_data.pop("state", None)
            next_date = date.today() + timedelta(days=pending.get("cycle_days", 30))
            db_add_sub(
                user_id=user_id,
                service_key=None,
                name=pending["name"],
                cost=pending["cost"],
                cycle_days=pending.get("cycle_days", 30),
                next_date_iso=next_date.isoformat(),
            )
            context.user_data.pop("pending_import", None)
            text_sum, kb, _ = build_subs_summary(user_id)
            await update.message.reply_text(
                f"✅ Подписка <b>{pending['name']}</b> ({pending['cost']:.0f} ₽/мес) добавлена!\n\n" + text_sum,
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(kb),
            )
            return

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

    is_forwarded = bool(
        getattr(update.message, "forward_origin", None)
        or getattr(update.message, "forward_date", None)
    )
    has_money = ("₽" in text or "руб" in text.lower() or "rub" in text.lower())
    has_keyword = any(k in text.lower() for k in ("списан", "оплат", "покуп", "подписк", "продлен", "платеж"))
    if is_forwarded or (has_money and has_keyword):
        parsed = parse_sms_spending(text)
        if parsed:
            subs = db_get_subs(user_id)
            active_count = sum(1 for s in subs if not s[6])
            if active_count >= FREE_MAX_SUBS and not db_is_pro(user_id):
                await update.message.reply_text(
                    "🔒 Лимит бесплатных подписок достигнут. Оформите Премиум, чтобы импортировать без ограничений.",
                    reply_markup=upsell_keyboard(),
                )
                return
            context.user_data["pending_import"] = {
                "name": parsed["name"],
                "cost": parsed["cost"],
                "cycle_days": 30,
            }
            kb = InlineKeyboardMarkup([
                [InlineKeyboardButton("✅ Добавить", callback_data="import_confirm")],
                [InlineKeyboardButton("✏️ Изменить название", callback_data="import_rename")],
                [InlineKeyboardButton("❌ Отмена", callback_data="import_cancel")],
            ])
            await update.message.reply_text(
                "🔍 <b>Похоже на списание за подписку</b>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                f"Сервис: <b>{parsed['name']}</b>\n"
                f"Сумма: <b>{parsed['cost']:.0f} ₽</b>\n"
                "Период: ежемесячно (30 дней)\n\n"
                "Добавить в трекер?",
                parse_mode="HTML",
                reply_markup=kb,
            )
            return

# --- Инициализация меню WebApp ---
async def post_init(application: Application):
    try:
        await application.bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(
                text="Подписки",
                web_app=WebAppInfo(url=f"{BASE_URL}/miniapp"),
            )
        )
    except Exception:
        pass

# --- Запуск ---
def main():
    db_init()
    threading.Thread(target=run_flask, daemon=True).start()

    application = (
        Application.builder()
        .token(TOKEN)
        .post_init(post_init)
        .build()
    )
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
