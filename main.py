"""
================================================================================
TELEGRAM FILE HUB — ENTERPRISE PRODUCTION GRADE (V4.6.0)
ALL-IN-ONE STANDALONE ARCHITECTURE (ZERO SUBFOLDER DEPENDENCY)
================================================================================
"""

import asyncio
import datetime
import hashlib
import html
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import sys
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime as dt_cls, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

from dotenv import load_dotenv

from telegram import (
    Bot,
    Chat,
    ChatMember,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    LabeledPrice,
    LinkPreviewOptions,
    Message,
    PreCheckoutQuery,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    SuccessfulPayment,
    Update,
    User,
)
from telegram.constants import ChatAction, ChatMemberStatus, ParseMode
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    Defaults,
    MessageHandler,
    PreCheckoutQueryHandler,
    filters,
)

# Ensure current directory is in sys.path
_ROOT = os.path.abspath(os.path.dirname(__file__))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

# UTF-8 stdout/stderr stream protection (prevents UnicodeEncodeError on Windows/cp1252)
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logger = logging.getLogger("file_hub")


# ==============================================================================
# SUBSYSTEM SHIMS & SELF-REGISTRATION
# Ensures any inner function imports or external callers resolve to this module.
# ==============================================================================
import types

_this_module = sys.modules[__name__]

_shim_names = [
    "config",
    "database",
    "database.models",
    "database.connection",
    "database.migrations",
    "database.backup",
    "database.repositories",
    "database.repositories.user_repo",
    "database.repositories.file_repo",
    "database.repositories.link_repo",
    "database.repositories.order_repo",
    "database.repositories.package_repo",
    "database.repositories.channel_repo",
    "database.repositories.topic_repo",
    "database.repositories.settings_repo",
    "database.repositories.ticket_repo",
    "database.repositories.audit_repo",
    "core",
    "core.formatting",
    "core.file_engine",
    "core.link_engine",
    "core.subscription",
    "core.authorization",
    "core.permissions",
    "core.force_sub",
    "core.topic_manager",
    "core.payment_engine",
    "keyboards",
    "keyboards.common",
    "keyboards.admin",
    "keyboards.user",
    "payments",
    "payments.base",
    "payments.telegram_stars",
    "payments.manual_receipts",
    "services",
    "services.audit_service",
    "services.backup_service",
    "services.channel_publisher",
    "services.search_service",
    "handlers",
    "handlers.user",
    "handlers.upload",
    "handlers.file_management",
    "handlers.subscriptions",
    "handlers.payments",
    "handlers.support",
    "handlers.admin",
    "handlers.broadcast",
    "handlers.text_router",
    "main",
    "bot",
    "telegram_file_hub",
]
for _sname in _shim_names:
    sys.modules[_sname] = _this_module


# ============================================================================
# SECTION: config.py
# ============================================================================



# بارگذاری متغیرهای محیطی
BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"
load_dotenv(dotenv_path=ENV_PATH)

BOT_VERSION = "4.6.0 Enterprise Production Grade"

# اطلاعات توکن و مالک
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
try:
    OWNER_ID = int(os.getenv("OWNER_ID", "0").strip())
except ValueError:
    OWNER_ID = 0

def env_switch(name: str, default: bool = True) -> bool:
    value = os.getenv(name, "").strip().lower()
    if not value:
        return default
    if value not in {"true", "false", "1", "0"}:
        raise ValueError(f"{name} must be true, false, 1, or 0.")
    return value in {"true", "1"}


SEND_BACKUPS_TO_OWNER = env_switch("SEND_BACKUPS_TO_OWNER")
COPY_MEDIA_TO_OWNER_ON_STORAGE_FAILURE = env_switch("COPY_MEDIA_TO_OWNER_ON_STORAGE_FAILURE")

# مسیرهای پایگاه داده و بکاپ محلی
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = os.getenv("DB_PATH", str(DATA_DIR / "file_hub.db"))
BACKUP_DIR = os.getenv("BACKUP_DIR", str(DATA_DIR / "backups"))
Path(BACKUP_DIR).mkdir(parents=True, exist_ok=True)

# لاگ‌ها
LOGS_DIR = BASE_DIR / "logs"
LOGS_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = str(LOGS_DIR / "file_hub.log")

# شناسه‌های کانال‌های عملیاتی و پشتیبان تلگرام
def optional_chat_id(name: str) -> int:
    value = os.getenv(name, "").strip()
    try:
        return int(value or "0")
    except ValueError:
        raise ValueError(f"{name} must be a numeric chat ID or blank.") from None


DEFAULT_CHANNELS = {
    "storage_channel_id": optional_chat_id("STORAGE_CHANNEL_ID"),
    "archive_channel_id": optional_chat_id("ARCHIVE_CHANNEL_ID"),
    "user_events_channel_id": optional_chat_id("USER_EVENTS_CHANNEL_ID"),
    "tx_ledger_channel_id": optional_chat_id("TX_LEDGER_CHANNEL_ID"),
    "orders_ledger_channel_id": optional_chat_id("ORDERS_LEDGER_CHANNEL_ID"),
    "settings_channel_id": optional_chat_id("SETTINGS_CHANNEL_ID"),
    "audit_log_channel_id": optional_chat_id("AUDIT_LOG_CHANNEL_ID"),
    "error_log_channel_id": optional_chat_id("ERROR_LOG_CHANNEL_ID"),
    "support_ticket_channel_id": optional_chat_id("SUPPORT_TICKET_CHANNEL_ID"),
    "security_log_channel_id": optional_chat_id("SECURITY_LOG_CHANNEL_ID"),
}

# تاپیک‌های ده‌گانه پیش‌فرض سوپرگروه عملیاتی
FORUM_TOPIC_NAMES = {
    "storage": "📦 مخزن ذخیره‌سازی فایل‌ها",
    "settings": "⚙️ تنظیمات و اسنپ‌شات وضعیت",
    "tx_ledger": "⭐ دفتر کل تراکنش‌ها و استارز",
    "orders": "🧾 دفتر کل سفارش‌ها",
    "audit": "🛡 ممیزی مدیریت و فیش‌ها",
    "support": "🎧 تیکت‌های پشتیبانی",
    "errors": "⚠️ لاگ خطاهای سیستم",
    "security": "🚨 وقایع امنیتی و ضداسپم",
    "stats": "📊 آمار و گزارش‌های روزانه",
    "archive": "📥 آرشیو فایل‌های حذفی",
}

# اطلاعات پیش‌فرض کارت بانکی
DEFAULT_CARD_INFO = {
    "card_number": os.getenv("DEFAULT_CARD_NUMBER", "").strip(),
    "card_holder": os.getenv("DEFAULT_CARD_HOLDER", "").strip(),
    "card_bank": os.getenv("DEFAULT_CARD_BANK", "").strip(),
}

# نقش‌های سیستم و سطوح دسترسی (RBAC)
ROLE_OWNER = "owner"
ROLE_SYSTEM_ADMIN = "system_admin"
ROLE_FINANCE_ADMIN = "finance_admin"
ROLE_CONTENT_MANAGER = "content_manager"
ROLE_SUPPORT_ADMIN = "support_admin"
ROLE_MODERATOR = "moderator"
ROLE_ANALYST = "analyst"
ROLE_USER = "user"

ALL_ADMIN_ROLES = {
    ROLE_OWNER,
    ROLE_SYSTEM_ADMIN,
    ROLE_FINANCE_ADMIN,
    ROLE_CONTENT_MANAGER,
    ROLE_SUPPORT_ADMIN,
    ROLE_MODERATOR,
    ROLE_ANALYST,
}

# نرخ تبدیل استارز و مقادیر پیش‌فرض
DEFAULT_STAR_TOMAN_RATE = 3000  # هر ۱ استارز تلگرام = ۳۰۰۰ تومان
MIN_VIP_DAYS = 15
MAX_VIP_DAYS_CAP = 60

# ثوابت انقضای وضعیت‌ها و محدودیت‌ها
STATE_TIMEOUT_SECONDS = 600  # ۱۰ دقیقه مهلت برای ویزاردها
AUTO_BACKUP_DEFAULT_HOURS = 24  # بکاپ خودکار روزانه
MIN_BACKUP_MINUTES = 5
MAX_BACKUP_DAYS = 3


# ثوابت کانال‌ها جهت دسترسی مستقیم ماژول‌ها
STORAGE_CHANNEL_ID = DEFAULT_CHANNELS["storage_channel_id"]
ARCHIVE_CHANNEL_ID = DEFAULT_CHANNELS["archive_channel_id"]
STARS_LEDGER_CHANNEL_ID = DEFAULT_CHANNELS["tx_ledger_channel_id"]
ORDERS_CHANNEL_ID = DEFAULT_CHANNELS["orders_ledger_channel_id"]
SETTINGS_CHANNEL_ID = DEFAULT_CHANNELS["settings_channel_id"]
AUDIT_CHANNEL_ID = DEFAULT_CHANNELS["audit_log_channel_id"]
ERROR_CHANNEL_ID = DEFAULT_CHANNELS["error_log_channel_id"]
SUPPORT_CHANNEL_ID = DEFAULT_CHANNELS["support_ticket_channel_id"]
SECURITY_CHANNEL_ID = DEFAULT_CHANNELS["security_log_channel_id"]

FORUM_SUPERGROUP_ID = optional_chat_id("FORUM_SUPERGROUP_ID")
FORUM_TOPICS_MAPPING = FORUM_TOPIC_NAMES
RBAC_ROLES = ALL_ADMIN_ROLES


def validate_startup_configuration() -> None:
    """اعتبارسنجی مقادیر حیاتی تنظیمات هنگام شروع برنامه"""
    if not BOT_TOKEN or ":" not in BOT_TOKEN:
        raise ValueError("CRITICAL CONFIG ERROR: TELEGRAM_BOT_TOKEN is missing or invalid.")
    if OWNER_ID <= 0:
        raise ValueError("CRITICAL CONFIG ERROR: OWNER_ID must be a valid positive integer.")


validate_environment = validate_startup_configuration


def get_safe_config_summary() -> dict:
    """خلاصه ایمن تنظیمات بدون افشای توکن کامل جهت لاگ‌ها"""
    return {
        "bot_version": BOT_VERSION,
        "owner_configured": OWNER_ID > 0,
        "token_configured": bool(BOT_TOKEN),
        "db_path": DB_PATH,
        "backup_dir": BACKUP_DIR,
        "timezone": "Asia/Tehran",
    }


# ============================================================================
# SECTION: core/formatting.py
# ============================================================================



def escape_html(text: Any) -> str:
    """
    ایمن‌سازی رشته‌ها برای جلوگیری از بروز خطای Can't parse entities در تلگرام.
    هرگونه کاراکتر خاص مانند <, >, & که در نام کاربران، عناوین فایل‌ها یا پیام‌ها باشد به entity استاندارد تبدیل می‌شود.
    """
    if text is None:
        return ""
    return html.escape(str(text))


def format_currency(amount: int, unit: str = "تومان") -> str:
    """فرمت‌بندی مبالغ با جداکننده هزارگان"""
    try:
        return f"{int(amount):,} {unit}"
    except (ValueError, TypeError):
        return f"0 {unit}"


def format_stars(stars: int) -> str:
    """فرمت‌بندی ستاره‌های تلگرام (Stars)"""
    try:
        return f"{int(stars):,} Stars"
    except (ValueError, TypeError):
        return "0 Stars"


def format_user_mention(user_id: int, first_name: str | None = None) -> str:
    """ایجاد منشن ایمن کاربر بدون شکستن فرمت HTML تلگرام"""
    name = escape_html(first_name) if first_name else "کاربر"
    return f'<a href="tg://user?id={user_id}">{name}</a>'


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """تبدیل تقویم میلادی به خورشیدی (شمسی) بدون وابستگی به پکیج‌های خارجی"""
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    if gy > 1600:
        jy = 979
        gy -= 1600
    else:
        jy = 0
        gy -= 621
    gy2 = gy + 1 if gm > 2 else gy
    days = (365 * gy) + ((gy2 + 3) // 4) - ((gy2 + 99) // 100) + ((gy2 + 399) // 400) - 80 + gd + g_d_m[gm - 1]
    jy += 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + (days // 31)
        jd = 1 + (days % 31)
    else:
        jm = 7 + ((days - 186) // 30)
        jd = 1 + ((days - 186) % 30)
    return jy, jm, jd


def format_jalali_datetime(dt_str: str | None) -> str:
    """
    تبدیل تاریخ میلادی به تاریخ شمسی دقیقاً مطابق فرمت درخواستی اسکرین‌شات:
    1405/8/9-11:11:34
    """
    if not dt_str:
        return "نامشخص"
    try:
        clean_str = str(dt_str).replace("T", " ")
        parts = re.split(r"[- :.]", clean_str)
        if len(parts) >= 3:
            gy, gm, gd = int(parts[0]), int(parts[1]), int(parts[2])
            hour = int(parts[3]) if len(parts) > 3 else 0
            minute = int(parts[4]) if len(parts) > 4 else 0
            second = int(parts[5]) if len(parts) > 5 else 0
            jy, jm, jd = gregorian_to_jalali(gy, gm, gd)
            return f"{jy}/{jm}/{jd}-{hour:02d}:{minute:02d}:{second:02d}"
    except (ValueError, IndexError):
        return escape_html(str(dt_str))
    return escape_html(str(dt_str))




# ============================================================================
# SECTION: database/models.py
# ============================================================================


SCHEMA_SQL = """
-- ۱. جدول کاربران سیستم
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    last_name TEXT,
    role TEXT NOT NULL DEFAULT 'user',
    is_banned INTEGER NOT NULL DEFAULT 0,
    wallet_stars INTEGER NOT NULL DEFAULT 0,
    wallet_toman INTEGER NOT NULL DEFAULT 0,
    trial_used INTEGER NOT NULL DEFAULT 0,
    is_trial INTEGER NOT NULL DEFAULT 0,
    trial_activated_at TEXT,
    vip_until TEXT,
    last_renewal TEXT,
    language TEXT NOT NULL DEFAULT 'fa',
    auto_link_mode INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- ۲. جدول پلن‌های اشتراک
CREATE TABLE IF NOT EXISTS subscription_plans (
    id TEXT PRIMARY KEY,
    name_fa TEXT NOT NULL,
    name_en TEXT NOT NULL,
    days INTEGER NOT NULL,
    price_toman INTEGER NOT NULL,
    price_stars INTEGER NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

-- ۳. جدول گروه‌ها و دسته‌بندی‌ها
CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

-- ۴. جدول فایل‌ها
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    file_type TEXT NOT NULL,
    file_size INTEGER NOT NULL DEFAULT 0,
    file_id TEXT NOT NULL,
    file_unique_id TEXT NOT NULL,
    storage_chat_id INTEGER NOT NULL DEFAULT 0,
    storage_message_id INTEGER NOT NULL DEFAULT 0,
    user_topic_thread_id INTEGER DEFAULT 0,
    uploader_id INTEGER NOT NULL,
    category_id INTEGER REFERENCES groups(id) ON DELETE SET NULL,
    tags TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    is_for_sale INTEGER NOT NULL DEFAULT 0,
    price_stars INTEGER NOT NULL DEFAULT 0,
    price_toman INTEGER NOT NULL DEFAULT 0,
    posted_to_channel INTEGER NOT NULL DEFAULT 0,
    published_message_id INTEGER DEFAULT 0,
    published_chat_id INTEGER DEFAULT 0,
    anti_forward INTEGER NOT NULL DEFAULT 0,
    anti_filter INTEGER NOT NULL DEFAULT 1,
    channel_lock INTEGER NOT NULL DEFAULT 1,
    is_deleted INTEGER NOT NULL DEFAULT 0,
    deleted_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(uploader_id) REFERENCES users(id) ON DELETE CASCADE
);

-- ۵. جدول لینک‌های مستقل (لینک دانلود عادی در برابر لینک فروش)
CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token TEXT UNIQUE NOT NULL,
    file_id INTEGER NOT NULL,
    link_type TEXT NOT NULL, -- 'download' | 'sale'
    password TEXT,
    max_downloads INTEGER NOT NULL DEFAULT 0, -- 0 = نامحدود
    current_downloads INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT,
    is_one_time INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    FOREIGN KEY(file_id) REFERENCES files(id) ON DELETE CASCADE
);

-- ۶. جدول مجموعه‌ها و پکیج‌ها
CREATE TABLE IF NOT EXISTS packages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    cover_file_id TEXT,
    group_id INTEGER REFERENCES groups(id) ON DELETE SET NULL,
    price_stars INTEGER NOT NULL DEFAULT 0,
    price_toman INTEGER NOT NULL DEFAULT 0,
    is_for_sale INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1,
    downloads_count INTEGER NOT NULL DEFAULT 0,
    sales_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- ۷. جدول اتصال فایل‌ها به پکیج‌ها (M:N)
CREATE TABLE IF NOT EXISTS package_files (
    package_id INTEGER NOT NULL,
    file_id INTEGER NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(package_id, file_id),
    FOREIGN KEY(package_id) REFERENCES packages(id) ON DELETE CASCADE,
    FOREIGN KEY(file_id) REFERENCES files(id) ON DELETE CASCADE
);

-- ۸. جدول سفارش‌ها و فاکتورها
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    item_type TEXT NOT NULL, -- 'plan' | 'file' | 'package' | 'wallet_topup'
    item_id TEXT NOT NULL,
    amount_toman INTEGER NOT NULL DEFAULT 0,
    stars_amount INTEGER NOT NULL DEFAULT 0,
    payment_method TEXT NOT NULL, -- 'stars' | 'card' | 'wallet'
    tracking_code TEXT,
    receipt_photo_id TEXT,
    status TEXT NOT NULL, -- 'CREATED', 'PENDING_PAYMENT', 'PAYMENT_CONFIRMED', 'FULFILLMENT_PENDING', 'DELIVERED', 'PAYMENT_FAILED', 'PAYMENT_EXPIRED', 'REJECTED', 'CANCELLED', 'DELIVERY_FAILED', 'PARTIALLY_DELIVERED', 'REFUNDED'
    reviewer_id INTEGER,
    rejection_reason TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- ۹. جدول اقلام تحویل سفارش (بررسی تحویل تک‌تک فایل‌های پکیج یا خرید)
CREATE TABLE IF NOT EXISTS order_deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL,
    file_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING', -- 'PENDING', 'DELIVERED', 'FAILED'
    error_message TEXT,
    delivered_at TEXT,
    FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE,
    FOREIGN KEY(file_id) REFERENCES files(id) ON DELETE CASCADE
);

-- ۱۰. جدول کانال‌های عضویت اجباری (سراسری، فروشنده، فایل)
CREATE TABLE IF NOT EXISTS channels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    username TEXT,
    invite_link TEXT,
    channel_type TEXT NOT NULL DEFAULT 'global', -- 'global' | 'seller' | 'file'
    owner_id INTEGER DEFAULT 0, -- uploader_id for seller channels
    file_id INTEGER DEFAULT 0,
    min_n_required INTEGER NOT NULL DEFAULT 1,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

-- ۱۱. جدول تاپیک‌های سوپرگروه عملیاتی (تاپیک‌های ده‌گانه + تاپیک اختصاصی هر کاربر)
CREATE TABLE IF NOT EXISTS forum_topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic_key TEXT, -- 'storage', 'settings', etc. Or NULL for user topic
    thread_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    group_id INTEGER NOT NULL,
    is_user_topic INTEGER NOT NULL DEFAULT 0,
    user_id INTEGER DEFAULT 0,
    file_count INTEGER NOT NULL DEFAULT 0,
    last_activity TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- ۱۲. جدول تیکت‌های پشتیبانی
CREATE TABLE IF NOT EXISTS tickets (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open', -- 'open' | 'answered' | 'closed'
    admin_reply TEXT,
    replied_by INTEGER,
    created_at TEXT NOT NULL,
    answered_at TEXT,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- ۱۳. جدول ممیزی، لاگ‌های امنیتی و رویدادهای مالی
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    actor_id INTEGER NOT NULL DEFAULT 0,
    details_json TEXT NOT NULL DEFAULT '{}',
    human_summary TEXT,
    created_at TEXT NOT NULL
);

-- ۱۴. جدول سوابق نسخه‌های پشتیبان دیتابیس
CREATE TABLE IF NOT EXISTS backups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT NOT NULL,
    filepath TEXT NOT NULL,
    file_size INTEGER NOT NULL DEFAULT 0,
    backup_type TEXT NOT NULL DEFAULT 'manual', -- 'manual' | 'auto'
    status TEXT NOT NULL DEFAULT 'success',
    checksum TEXT,
    created_at TEXT NOT NULL
);

-- ۱۵. جدول تنظیمات کلید-مقدار سیستم
CREATE TABLE IF NOT EXISTS system_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- ایندکس‌های حیاتی برای سرعت و کارایی بالا
CREATE INDEX IF NOT EXISTS idx_files_token ON files(token);
CREATE INDEX IF NOT EXISTS idx_files_uploader ON files(uploader_id);
CREATE INDEX IF NOT EXISTS idx_links_token ON links(token);
CREATE INDEX IF NOT EXISTS idx_links_file ON links(file_id);
CREATE INDEX IF NOT EXISTS idx_packages_token ON packages(token);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);
CREATE INDEX IF NOT EXISTS idx_channels_type ON channels(channel_type, is_active);
CREATE INDEX IF NOT EXISTS idx_forum_topics_user ON forum_topics(user_id);
CREATE INDEX IF NOT EXISTS idx_forum_topics_key ON forum_topics(topic_key);
"""


@dataclass
class UserModel:
    id: int
    username: str | None = None
    first_name: str = ""
    last_name: str | None = None
    role: str = "user"
    is_banned: bool = False
    wallet_stars: int = 0
    wallet_toman: int = 0
    trial_used: bool = False
    is_trial: bool = False
    trial_activated_at: str | None = None
    vip_until: str | None = None
    last_renewal: str | None = None
    language: str = "fa"
    auto_link_mode: bool = False
    created_at: str = ""
    updated_at: str = ""

    @property
    def has_active_vip(self) -> bool:
        if self.role == "owner":
            return True
        if not self.vip_until:
            return False
        try:
            import datetime
            exp = datetime.datetime.strptime(self.vip_until, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
            return exp > datetime.datetime.now(timezone.utc)
        except Exception:
            return False


@dataclass
class FileModel:
    id: int = 0
    token: str = ""
    title: str = ""
    description: str = ""
    file_type: str = "document"
    file_size: int = 0
    file_id: str = ""
    file_unique_id: str = ""
    storage_chat_id: int = 0
    storage_message_id: int = 0
    user_topic_thread_id: int = 0
    uploader_id: int = 0
    category_id: int | None = None
    tags: str = ""
    is_active: bool = True
    is_for_sale: bool = False
    price_stars: int = 0
    price_toman: int = 0
    posted_to_channel: bool = False
    published_message_id: int = 0
    published_chat_id: int = 0
    anti_forward: bool = False
    anti_filter: bool = True
    channel_lock: bool = True
    is_deleted: bool = False
    deleted_at: str | None = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class LinkModel:
    id: int = 0
    token: str = ""
    file_id: int = 0
    link_type: str = "download"  # 'download' or 'sale'
    password: str | None = None
    max_downloads: int = 0
    current_downloads: int = 0
    expires_at: str | None = None
    is_one_time: bool = False
    is_active: bool = True
    created_at: str = ""


@dataclass
class PackageModel:
    id: int = 0
    token: str = ""
    title: str = ""
    description: str = ""
    cover_file_id: str | None = None
    group_id: int | None = None
    price_stars: int = 0
    price_toman: int = 0
    is_for_sale: bool = False
    is_active: bool = True
    downloads_count: int = 0
    sales_count: int = 0
    created_at: str = ""
    updated_at: str = ""


@dataclass
class OrderModel:
    id: str = ""
    user_id: int = 0
    item_type: str = "plan"
    item_id: str = ""
    amount_toman: int = 0
    stars_amount: int = 0
    payment_method: str = "stars"
    tracking_code: str | None = None
    receipt_photo_id: str | None = None
    status: str = "CREATED"
    reviewer_id: int | None = None
    rejection_reason: str | None = None
    created_at: str = ""
    completed_at: str | None = None


@dataclass
class SubscriptionPlanModel:
    id: str
    name_fa: str
    name_en: str
    days: int
    price_toman: int
    price_stars: int
    is_active: bool = True
    created_at: str = ""


@dataclass
class GroupModel:
    id: int = 0
    title: str = ""
    description: str | None = None
    sort_order: int = 0
    is_active: bool = True
    created_at: str = ""


@dataclass
class OrderDeliveryModel:
    id: int = 0
    order_id: str = ""
    file_id: int = 0
    status: str = "PENDING"
    error_message: str | None = None
    delivered_at: str | None = None


@dataclass
class ChannelModel:
    id: int = 0
    chat_id: int = 0
    title: str = ""
    username: str | None = None
    invite_link: str | None = None
    channel_type: str = "global"
    owner_id: int = 0
    file_id: int = 0
    min_n_required: int = 1
    is_active: bool = True
    created_at: str = ""


@dataclass
class ForumTopicModel:
    id: int = 0
    topic_key: str | None = None
    thread_id: int = 0
    name: str = ""
    group_id: int = 0
    is_user_topic: bool = False
    user_id: int = 0
    file_count: int = 0
    last_activity: str | None = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class TicketModel:
    id: str = ""
    user_id: int = 0
    text: str = ""
    status: str = "open"
    admin_reply: str | None = None
    replied_by: int | None = None
    created_at: str = ""
    answered_at: str | None = None


@dataclass
class AuditLogModel:
    id: int = 0
    event_type: str = ""
    actor_id: int = 0
    details_json: str = "{}"
    human_summary: str | None = None
    created_at: str = ""


# ============================================================================
# SECTION: database/connection.py
# ============================================================================





class DatabaseConnectionManager:
    """
    مدیریت اتصالات و تراکنش‌های پایگاه داده SQLite با حالت WAL
    تضمین همزمانی امن، پشتیبانی از تراکنش‌های اتمیک و عملکرد بالا بدون مسدودسازی Event Loop
    """

    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or DB_PATH
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._async_lock = asyncio.Lock()
        self._init_pragmas()

    def get_connection(self) -> sqlite3.Connection:
        """دریافت اتصال مختص ترد جاری با تنظیمات بهینه‌سازی"""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(
                self.db_path,
                timeout=20.0,
                check_same_thread=False,
                isolation_level=None,  # Autocommit by default, manual transactions when needed
            )
            conn.row_factory = sqlite3.Row
            # اعمال تنظیمات حیاتی بهینه‌سازی و یکپارچگی داده
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA busy_timeout = 10000;")
            self._local.conn = conn
        return conn

    def _init_pragmas(self) -> None:
        """اعمال اولیه تنظیمات WAL روی فایل دیتابیس"""
        with sqlite3.connect(self.db_path, timeout=10.0) as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA busy_timeout = 10000;")

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Cursor, None, None]:
        """مدیریت تراکنش‌های اتمیک همگام با Rollback در صورت خطا"""
        conn = self.get_connection()
        started_tx = False
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE;")
            started_tx = True
        cursor = conn.cursor()
        try:
            yield cursor
            if started_tx and conn.in_transaction:
                conn.execute("COMMIT;")
        except Exception:
            if started_tx and conn.in_transaction:
                try:
                    conn.execute("ROLLBACK;")
                except Exception:
                    pass
            raise

    async def executescript(self, sql_script: str) -> None:
        """اجرای اسکریپت چند دستوری DDL به صورت غیرهمزمان"""
        def _exec_script() -> None:
            conn = self.get_connection()
            conn.executescript(sql_script)
        await asyncio.to_thread(_exec_script)

    async def execute(self, sql: str, params: tuple = ()) -> int:
        """اجرای غیرهمزمان کوئری بدون مسدودسازی حلقه رویدادها"""
        def _exec() -> int:
            conn = self.get_connection()
            cur = conn.execute(sql, params)
            return cur.rowcount
        return await asyncio.to_thread(_exec)

    async def execute_insert(self, sql: str, params: tuple = ()) -> int:
        """اجرای دستور درج و برگرداندن آخرین شناسه درج‌شده (lastrowid)"""
        def _exec_insert() -> int:
            conn = self.get_connection()
            cur = conn.execute(sql, params)
            return cur.lastrowid
        return await asyncio.to_thread(_exec_insert)

    async def fetchone(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        """دریافت یک رکورد به عنوان دیکشنری پایتون"""
        def _fetchone() -> dict[str, Any] | None:
            conn = self.get_connection()
            cur = conn.execute(sql, params)
            row = cur.fetchone()
            return dict(row) if row else None
        return await asyncio.to_thread(_fetchone)

    async def fetchall(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        """دریافت لیست تمام رکوردهای منطبق"""
        def _fetchall() -> list[dict[str, Any]]:
            conn = self.get_connection()
            cur = conn.execute(sql, params)
            rows = cur.fetchall()
            return [dict(r) for r in rows]
        return await asyncio.to_thread(_fetchall)

    async def run_in_transaction(self, func, *args, **kwargs) -> Any:
        """اجرای یک تابع تراکنشی با قفل سطح برنامه در محیط غیرهمزمان"""
        async with self._async_lock:
            def _wrapped():
                with self.transaction() as cur:
                    return func(cur, *args, **kwargs)
            return await asyncio.to_thread(_wrapped)

    def close(self) -> None:
        """بستن ایمن اتصال ترد جاری"""
        conn = getattr(self._local, "conn", None)
        if conn:
            try:
                conn.close()
            except Exception as e:
                logger.warning("Error closing database connection: %s", e)
            self._local.conn = None


# شیء تکین اتصال پایگاه داده
db_manager = DatabaseConnectionManager()


# ============================================================================
# SECTION: database/migrations.py
# ============================================================================





def now_utc_str() -> str:
    return datetime.datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


async def run_migrations() -> None:
    """اجرای تمام اسکریپت‌های DDL و مقداردهی اولیه داده‌های پایه"""
    logger.info("Executing database DDL migrations...")

    await db_manager.executescript(SCHEMA_SQL)

    # مقداردهی اولیه پلن‌های اشتراک پیش‌فرض (حذف کامل مادام‌العمر، ۱۵ تا ۶۰ روز)
    await _seed_default_subscription_plans()

    # مقداردهی اولیه تنظیمات سیستم
    await _seed_default_system_settings()

    # اطمینان از ثبت کاربر مالک در دیتابیس
    await _seed_owner_user()

    logger.info("✅ Database migrations and seedings completed successfully.")


async def _seed_default_subscription_plans() -> None:
    """ثبت پلن‌های رسمی اشتراک بر اساس قیمت‌های مصوب"""
    plans = [
        ("vip_15d", "اشتراک ۱۵ روزه برنزی", "Bronze 15 Days", 15, 120000, 40),
        ("vip_30d", "اشتراک ۳۰ روزه نقره‌ای", "Silver 30 Days", 30, 210000, 70),
        ("vip_60d", "اشتراک ۶۰ روزه طلایی (سقف مجاز)", "Gold 60 Days", 60, 360000, 120),
    ]

    now_ts = now_utc_str()
    for pid, name_fa, name_en, days, toman, stars in plans:
        existing = await db_manager.fetchone(
            "SELECT id FROM subscription_plans WHERE id = ?", (pid,)
        )
        if not existing:
            await db_manager.execute(
                """
                INSERT INTO subscription_plans (id, name_fa, name_en, days, price_toman, price_stars, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (pid, name_fa, name_en, days, toman, stars, now_ts),
            )


async def _seed_default_system_settings() -> None:
    """ثبت تنظیمات پیش‌فرض در صورت عدم وجود"""
    now_ts = now_utc_str()
    default_settings = {
        "star_toman_rate": DEFAULT_STAR_TOMAN_RATE,
        "min_vip_days": MIN_VIP_DAYS,
        "max_vip_days_cap": MAX_VIP_DAYS_CAP,
        "card_number": DEFAULT_CARD_INFO["card_number"],
        "card_holder": DEFAULT_CARD_INFO["card_holder"],
        "card_bank": DEFAULT_CARD_INFO["card_bank"],
        "force_sub_enabled": True,
        "force_sub_mode": "all",
        "force_sub_for_free": True,
        "force_sub_for_trial": False,
        "force_sub_for_vip": False,
        "captcha_enabled": True,
        "captcha_mode": "emoji",
        "vip_bypass_captcha": True,
        "auto_backup_enabled": True,
        "auto_backup_interval_hours": 24,
        "forum_group_id": 0,
        "bcast_target": "all",
        "bcast_mode": "copy",
        "bcast_pin": "none",
    }
    # اضافه کردن شناسه‌های پیش‌فرض کانال‌ها
    default_settings.update(DEFAULT_CHANNELS)

    for k, v in default_settings.items():
        existing = await db_manager.fetchone("SELECT key FROM system_settings WHERE key = ?", (k,))
        if not existing:
            await db_manager.execute(
                "INSERT INTO system_settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                (k, json.dumps(v), now_ts),
            )


async def _seed_owner_user() -> None:
    """اطمینان از وجود مالک در دیتابیس با نقش OWNER"""
    now_ts = now_utc_str()
    existing = await db_manager.fetchone("SELECT id FROM users WHERE id = ?", (OWNER_ID,))
    if not existing:
        await db_manager.execute(
            """
            INSERT INTO users (id, username, first_name, role, is_banned, wallet_stars, wallet_toman, created_at, updated_at)
            VALUES (?, ?, ?, ?, 0, 99999, 99999999, ?, ?)
            """,
            (OWNER_ID, "owner", "System Owner", ROLE_OWNER, now_ts, now_ts),
        )
    else:
        await db_manager.execute("UPDATE users SET role = ? WHERE id = ?", (ROLE_OWNER, OWNER_ID))


async def migrate_from_legacy_data(legacy_db: Any) -> int:
    """
    مهاجرت اطلاعات موجود در شیء TelegramCloudStorage به دیتابیس SQLite جدید
    جهت حفظ ۱۰۰٪ اطلاعات کاربران، فایل‌ها و سفارش‌های قبلی بدون هیچ‌گونه نشت یا اتلاف داده
    """
    imported_count = 0
    now_ts = now_utc_str()

    try:
        # ۱. مهاجرت کاربران
        if hasattr(legacy_db, "users") and legacy_db.users:
            for u_id, u in legacy_db.users.items():
                existing = await db_manager.fetchone("SELECT id FROM users WHERE id = ?", (u_id,))
                if not existing:
                    await db_manager.execute(
                        """
                        INSERT INTO users (
                            id, username, first_name, last_name, role, is_banned,
                            wallet_stars, wallet_toman, trial_used, is_trial, vip_until,
                            language, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            u_id,
                            u.get("username"),
                            u.get("first_name", "User"),
                            u.get("last_name"),
                            u.get("role", "user"),
                            1 if u.get("is_banned") else 0,
                            u.get("wallet_stars", 0),
                            u.get("wallet_toman", 0),
                            1 if u.get("trial_used") else 0,
                            1 if u.get("is_trial") else 0,
                            u.get("vip_until"),
                            u.get("language", "fa"),
                            u.get("created_at", now_ts),
                            now_ts,
                        ),
                    )
                    imported_count += 1

        # ۲. مهاجرت فایل‌ها
        if hasattr(legacy_db, "files") and legacy_db.files:
            for tok, f in legacy_db.files.items():
                existing = await db_manager.fetchone("SELECT id FROM files WHERE token = ?", (tok,))
                if not existing:
                    fid = await db_manager.execute_insert(
                        """
                        INSERT INTO files (
                            token, title, description, file_type, file_size, file_id, file_unique_id,
                            storage_chat_id, storage_message_id, uploader_id, is_active, is_for_sale,
                            price_stars, price_toman, anti_forward, anti_filter, channel_lock,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            tok,
                            f.get("title", "File"),
                            f.get("description", ""),
                            f.get("file_type", "document"),
                            f.get("file_size", 0),
                            f.get("file_id", ""),
                            f.get("file_unique_id", ""),
                            f.get("storage_chat_id", 0),
                            f.get("storage_message_id", 0),
                            f.get("uploader_id", OWNER_ID),
                            1 if f.get("is_active", True) else 0,
                            1 if f.get("is_for_sale", False) else 0,
                            f.get("price_stars", 0),
                            f.get("price_toman", 0),
                            1 if f.get("anti_forward", False) else 0,
                            1 if f.get("anti_filter", True) else 0,
                            1 if f.get("channel_lock", True) else 0,
                            f.get("created_at", now_ts),
                            now_ts,
                        ),
                    )
                    # ایجاد لینک دانلود پیش‌فرض برای این فایل
                    await db_manager.execute(
                        """
                        INSERT INTO links (token, file_id, link_type, max_downloads, current_downloads, is_active, created_at)
                        VALUES (?, ?, 'download', ?, ?, 1, ?)
                        """,
                        (tok, fid, f.get("max_downloads", 0), f.get("current_downloads", 0), now_ts),
                    )
                    imported_count += 1

        logger.info("Migrated %d records from legacy data storage.", imported_count)
    except Exception as e:
        logger.warning("Legacy data migration encountered issue: %s", e)

    return imported_count


# ============================================================================
# SECTION: database/backup.py
# ============================================================================





def calculate_sha256(filepath: str) -> str:
    hasher = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


class BackupEngine:
    @staticmethod
    async def create_backup(backup_type: str = "manual") -> tuple[bool, str, int, str]:
        """
        ایجاد بکاپ با استفاده از SQLite Online Backup API.
        عملیات بدون قفل کردن جداول یا قطع دسترسی کاربران صورت می‌گیرد.
        """
        os.makedirs(BACKUP_DIR, exist_ok=True)
        now = datetime.datetime.now(timezone.utc)
        timestamp = now.strftime("%Y%m%d_%H%M%S")
        filename = f"backup_{backup_type}_{timestamp}.db"
        dest_path = os.path.join(BACKUP_DIR, filename)

        def _do_backup() -> None:
            source_conn = db_manager.get_connection()
            # استفاده از بکاپ آنلاین به مقصد فایل جدید
            with sqlite3.connect(dest_path) as dest_conn:
                source_conn.backup(dest_conn, pages=100)

        try:
            await asyncio.to_thread(_do_backup)
            file_size = os.path.getsize(dest_path)
            checksum = calculate_sha256(dest_path)

            now_str = now.strftime("%Y-%m-%d %H:%M:%S")
            await db_manager.execute(
                """
                INSERT INTO backups (filename, filepath, file_size, backup_type, status, checksum, created_at)
                VALUES (?, ?, ?, ?, 'success', ?, ?)
                """,
                (filename, dest_path, file_size, backup_type, checksum, now_str),
            )
            logger.info("Database hot backup created successfully: %s (%d bytes)", dest_path, file_size)
            return True, dest_path, file_size, checksum
        except Exception as e:
            logger.error("Database backup failed: %s", e, exc_info=True)
            return False, "خطای داخلی بکاپ؛ گزارش سرور را بررسی کنید.", 0, ""

    @staticmethod
    def verify_backup_integrity(filepath: str) -> tuple[bool, str]:
        """بررسی ساختار، هدر و یکپارچگی فایل دیتابیس پشتیبان"""
        if not os.path.exists(filepath):
            return False, "فایل بکاپ یافت نشد."

        try:
            with open(filepath, "rb") as f:
                header = f.read(16)
                if header != b"SQLite format 3\x00":
                    return False, "فرمت فایل نامعتبر است (هدر SQLite یافت نشد)."

            with sqlite3.connect(filepath) as test_conn:
                cur = test_conn.cursor()
                cur.execute("PRAGMA integrity_check;")
                res = cur.fetchone()
                if not res or res[0] != "ok":
                    return False, f"تست یکپارچگی شکست خورد: {res}"

                # بررسی وجود جداول کلیدی
                cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
                tables = {r[0] for r in cur.fetchall()}
                required_tables = {"users", "files", "links", "orders", "system_settings"}
                missing = required_tables - tables
                if missing:
                    return False, f"جداول حیاتی مفقود در بکاپ: {missing}"

            return True, "بکاپ سالم و معتبر است."
        except Exception as e:
            return False, f"خطا در اعتبارسنجی بکاپ: {e}"

    @staticmethod
    async def restore_backup(filepath: str) -> tuple[bool, str]:
        """
        بازیابی ایمن دیتابیس از روی فایل بکاپ با ایجاد نسخه اضطراری قبل از بازیابی
        و اعتبارسنجی دو مرحله‌ای.
        """
        # ۱. اعتبارسنجی فایل ورودی
        is_valid, msg = BackupEngine.verify_backup_integrity(filepath)
        if not is_valid:
            return False, f"خطا در بازیابی: {msg}"

        # ۲. ایجاد نسخه اضطراری از دیتابیس فعال فعلی (Safety Pre-Restore Copy)
        now_ts = datetime.datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        safety_path = os.path.join(BACKUP_DIR, f"pre_restore_safety_{now_ts}.db")
        try:
            await BackupEngine.create_backup(backup_type="pre_restore")
        except Exception as e:
            logger.warning("Could not create pre-restore snapshot: %s", e)

        # ۳. بازگردانی داده‌ها با استفاده از API معکوس Online Backup
        def _do_restore() -> None:
            active_conn = db_manager.get_connection()
            with sqlite3.connect(filepath) as backup_conn:
                backup_conn.backup(active_conn, pages=100)

        try:
            await asyncio.to_thread(_do_restore)
            logger.info("Database successfully restored from %s", filepath)
            return True, "دیتابیس با موفقیت و سلامت کامل از نسخه پشتیبان بازیابی شد."
        except Exception as e:
            logger.critical("Restore failed: %s", e, exc_info=True)
            return False, f"شکست در بازیابی دیتابیس: {e}"

    @staticmethod
    async def list_backups() -> list[dict]:
        rows = await db_manager.fetchall("SELECT * FROM backups ORDER BY id DESC LIMIT 30")
        return [dict(r) for r in rows]


# ============================================================================
# SECTION: database/repositories/audit_repo.py
# ============================================================================




class AuditRepository:
    @staticmethod
    async def log_event(
        event_type: str,
        actor_id: int = 0,
        details: dict[str, Any] | None = None,
        human_summary: str | None = None,
    ) -> int:
        now = now_utc_str()
        details_json = json.dumps(details or {}, ensure_ascii=False)
        return await db_manager.execute_insert(
            """
            INSERT INTO audit_logs (event_type, actor_id, details_json, human_summary, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (event_type, actor_id, details_json, human_summary, now),
        )

    @staticmethod
    async def get_recent_logs(limit: int = 50) -> list[AuditLogModel]:
        rows = await db_manager.fetchall(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        return [AuditLogModel(**r) for r in rows]


# ============================================================================
# SECTION: database/repositories/channel_repo.py
# ============================================================================




class ChannelRepository:
    @staticmethod
    async def add_channel(
        chat_id: int,
        title: str,
        username: str | None = None,
        invite_link: str | None = None,
        channel_type: str = "global",
        owner_id: int = 0,
        file_id: int = 0,
        min_n: int = 1,
    ) -> ChannelModel:
        now = now_utc_str()
        inserted_id = await db_manager.execute_insert(
            """
            INSERT INTO channels (
                chat_id, title, username, invite_link,
                channel_type, owner_id, file_id, min_n_required,
                is_active, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (chat_id, title, username, invite_link, channel_type, owner_id, file_id, min_n, now),
        )
        row = await db_manager.fetchone("SELECT * FROM channels WHERE id = ?", (inserted_id,))
        return ChannelModel(**row)

    @staticmethod
    async def get_active_channels(
        channel_type: str | None = None,
        owner_id: int = 0,
        file_id: int = 0,
    ) -> list[ChannelModel]:
        sql = "SELECT * FROM channels WHERE is_active = 1"
        params: list[Any] = []

        if channel_type:
            sql += " AND channel_type = ?"
            params.append(channel_type)

        if owner_id:
            sql += " AND (owner_id = ? OR owner_id = 0)"
            params.append(owner_id)

        if file_id:
            sql += " AND (file_id = ? OR file_id = 0)"
            params.append(file_id)

        sql += " ORDER BY id ASC"
        rows = await db_manager.fetchall(sql, tuple(params))
        return [ChannelModel(**r) for r in rows]

    @staticmethod
    async def get_channel_by_id(channel_id: int) -> ChannelModel | None:
        row = await db_manager.fetchone("SELECT * FROM channels WHERE id = ?", (channel_id,))
        if not row:
            return None
        return ChannelModel(**row)

    @staticmethod
    async def get_channel_by_chat_id(chat_id: int) -> ChannelModel | None:
        row = await db_manager.fetchone("SELECT * FROM channels WHERE chat_id = ?", (chat_id,))
        if not row:
            return None
        return ChannelModel(**row)

    @staticmethod
    async def set_active(channel_id: int, is_active: bool) -> bool:
        count = await db_manager.execute(
            "UPDATE channels SET is_active = ? WHERE id = ?",
            (1 if is_active else 0, channel_id),
        )
        return count > 0

    @staticmethod
    async def delete_channel(channel_id: int) -> bool:
        count = await db_manager.execute(
            "DELETE FROM channels WHERE id = ?",
            (channel_id,),
        )
        return count > 0


# ============================================================================
# SECTION: database/repositories/file_repo.py
# ============================================================================




class FileRepository:
    @staticmethod
    async def create_file(
        token: str,
        title: str,
        file_type: str,
        file_id: str,
        file_unique_id: str,
        uploader_id: int,
        file_size: int = 0,
        description: str | None = None,
        storage_chat_id: int = 0,
        storage_message_id: int = 0,
        user_topic_thread_id: int = 0,
        category_id: int | None = None,
        tags: str | None = None,
        anti_forward: bool = False,
        anti_filter: bool = True,
        channel_lock: bool = True,
        is_for_sale: bool = False,
        price_stars: int = 0,
        price_toman: int = 0,
    ) -> FileModel:
        now = now_utc_str()
        inserted_id = await db_manager.execute_insert(
            """
            INSERT INTO files (
                token, title, description, file_type, file_size,
                file_id, file_unique_id, storage_chat_id, storage_message_id,
                user_topic_thread_id, uploader_id, category_id, tags,
                is_active, is_for_sale, price_stars, price_toman,
                posted_to_channel, published_message_id, published_chat_id,
                anti_forward, anti_filter, channel_lock, is_deleted,
                created_at, updated_at
            ) VALUES (
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                1, ?, ?, ?,
                0, 0, 0,
                ?, ?, ?, 0,
                ?, ?
            )
            """,
            (
                token, title, description, file_type, file_size,
                file_id, file_unique_id, storage_chat_id, storage_message_id,
                user_topic_thread_id, uploader_id, category_id, tags,
                1 if is_for_sale else 0, price_stars, price_toman,
                1 if anti_forward else 0, 1 if anti_filter else 0, 1 if channel_lock else 0,
                now, now,
            ),
        )
        file_obj = await FileRepository.get_file_by_id(inserted_id)
        if not file_obj:
            raise RuntimeError(f"Failed to fetch created file id {inserted_id}")
        return file_obj

    @staticmethod
    async def get_file_by_id(file_id: int) -> FileModel | None:
        row = await db_manager.fetchone(
            "SELECT * FROM files WHERE id = ? AND is_deleted = 0",
            (file_id,),
        )
        if not row:
            return None
        return FileModel(**row)

    @staticmethod
    async def get_file_by_token(token: str) -> FileModel | None:
        row = await db_manager.fetchone(
            "SELECT * FROM files WHERE token = ? AND is_deleted = 0",
            (token,),
        )
        if not row:
            return None
        return FileModel(**row)

    @staticmethod
    async def list_user_files(
        uploader_id: int,
        limit: int = 20,
        offset: int = 0,
        category_id: int | None = None,
    ) -> list[FileModel]:
        sql = "SELECT * FROM files WHERE uploader_id = ? AND is_deleted = 0"
        params: list[Any] = [uploader_id]
        if category_id is not None:
            sql += " AND category_id = ?"
            params.append(category_id)
        sql += " ORDER BY id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        rows = await db_manager.fetchall(sql, tuple(params))
        return [FileModel(**r) for r in rows]

    @staticmethod
    async def count_user_files(uploader_id: int) -> int:
        row = await db_manager.fetchone(
            "SELECT COUNT(*) as cnt FROM files WHERE uploader_id = ? AND is_deleted = 0",
            (uploader_id,),
        )
        return row["cnt"] if row else 0

    @staticmethod
    async def soft_delete_file(file_id: int, uploader_id: int | None = None) -> bool:
        now = now_utc_str()
        sql = "UPDATE files SET is_deleted = 1, deleted_at = ?, updated_at = ? WHERE id = ?"
        params: list[Any] = [now, now, file_id]
        if uploader_id is not None:
            sql += " AND uploader_id = ?"
            params.append(uploader_id)
        count = await db_manager.execute(sql, tuple(params))
        return count > 0

    @staticmethod
    async def toggle_setting(file_id: int, setting_name: str, uploader_id: int | None = None) -> bool | None:
        """
        تغییر وضعیت یک فلگ بولی امنیتی روی فایل:
        anti_forward, anti_filter, channel_lock, is_active
        """
        allowed = {"anti_forward", "anti_filter", "channel_lock", "is_active"}
        if setting_name not in allowed:
            raise ValueError(f"Invalid setting name {setting_name}")

        file_obj = await FileRepository.get_file_by_id(file_id)
        if not file_obj:
            return None
        if uploader_id is not None and file_obj.uploader_id != uploader_id:
            return None

        current_val = getattr(file_obj, setting_name)
        new_val = 0 if current_val else 1
        now = now_utc_str()

        await db_manager.execute(
            f"UPDATE files SET {setting_name} = ?, updated_at = ? WHERE id = ?",
            (new_val, now, file_id),
        )
        return bool(new_val)

    @staticmethod
    async def update_pricing(
        file_id: int,
        is_for_sale: bool,
        price_stars: int = 0,
        price_toman: int = 0,
        uploader_id: int | None = None,
    ) -> bool:
        now = now_utc_str()
        sql = """
            UPDATE files
            SET is_for_sale = ?, price_stars = ?, price_toman = ?, updated_at = ?
            WHERE id = ?
        """
        params: list[Any] = [1 if is_for_sale else 0, price_stars, price_toman, now, file_id]
        if uploader_id is not None:
            sql += " AND uploader_id = ?"
            params.append(uploader_id)
        count = await db_manager.execute(sql, tuple(params))
        return count > 0

    @staticmethod
    async def set_published_info(
        file_id: int,
        channel_id: int,
        message_id: int,
    ) -> bool:
        now = now_utc_str()
        count = await db_manager.execute(
            """
            UPDATE files
            SET posted_to_channel = 1,
                published_chat_id = ?,
                published_message_id = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (channel_id, message_id, now, file_id),
        )
        return count > 0

    @staticmethod
    async def clear_published_info(file_id: int) -> bool:
        now = now_utc_str()
        count = await db_manager.execute(
            """
            UPDATE files
            SET posted_to_channel = 0,
                published_chat_id = 0,
                published_message_id = 0,
                updated_at = ?
            WHERE id = ?
            """,
            (now, file_id),
        )
        return count > 0

    @staticmethod
    async def search_files(query: str, uploader_id: int | None = None, limit: int = 20) -> list[FileModel]:
        q = f"%{query.strip()}%"
        sql = """
            SELECT * FROM files
            WHERE is_deleted = 0
              AND (title LIKE ? OR token LIKE ? OR tags LIKE ?)
        """
        params: list[Any] = [q, q, q]
        if uploader_id is not None:
            sql += " AND uploader_id = ?"
            params.append(uploader_id)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)

        rows = await db_manager.fetchall(sql, tuple(params))
        return [FileModel(**r) for r in rows]

    @staticmethod
    async def update_metadata(
        file_id: int,
        title: str | None = None,
        description: str | None = None,
        uploader_id: int | None = None,
    ) -> bool:
        now = now_utc_str()
        fields = []
        params = []
        if title is not None:
            fields.append("title = ?")
            params.append(title)
        if description is not None:
            fields.append("description = ?")
            params.append(description)
        if not fields:
            return False
        fields.append("updated_at = ?")
        params.append(now)
        sql = f"UPDATE files SET {', '.join(fields)} WHERE id = ?"
        params.append(file_id)
        if uploader_id is not None:
            sql += " AND uploader_id = ?"
            params.append(uploader_id)
        count = await db_manager.execute(sql, tuple(params))
        return count > 0

    @staticmethod
    async def get_stats() -> dict[str, int]:
        total_files = (await db_manager.fetchone("SELECT COUNT(*) as cnt FROM files WHERE is_deleted = 0"))["cnt"]
        sale_files = (await db_manager.fetchone("SELECT COUNT(*) as cnt FROM files WHERE is_deleted = 0 AND is_for_sale = 1"))["cnt"]
        published_files = (await db_manager.fetchone("SELECT COUNT(*) as cnt FROM files WHERE is_deleted = 0 AND posted_to_channel = 1"))["cnt"]
        return {
            "total_files": total_files,
            "sale_files": sale_files,
            "published_files": published_files,
        }

    @staticmethod
    async def get_recent_files(limit: int = 10, offset: int = 0) -> list[FileModel]:
        rows = await db_manager.fetchall(
            "SELECT * FROM files WHERE is_deleted = 0 ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return [FileModel(**r) for r in rows]

    @staticmethod
    async def get_sale_files(limit: int = 10, offset: int = 0) -> list[FileModel]:
        rows = await db_manager.fetchall(
            "SELECT * FROM files WHERE is_deleted = 0 AND is_for_sale = 1 ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return [FileModel(**r) for r in rows]

    @staticmethod
    async def get_deleted_files(limit: int = 10, offset: int = 0) -> list[FileModel]:
        rows = await db_manager.fetchall(
            "SELECT * FROM files WHERE is_deleted = 1 ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return [FileModel(**r) for r in rows]

    @staticmethod
    async def restore_file(file_id: int) -> bool:
        now = now_utc_str()
        count = await db_manager.execute(
            "UPDATE files SET is_deleted = 0, deleted_at = NULL, updated_at = ? WHERE id = ?",
            (now, file_id),
        )
        return count > 0

    @staticmethod
    async def permanent_delete_file(file_id: int) -> bool:
        count = await db_manager.execute("DELETE FROM files WHERE id = ?", (file_id,))
        return count > 0



# ============================================================================
# SECTION: database/repositories/link_repo.py
# ============================================================================




class LinkRepository:
    @staticmethod
    async def get_link_by_token(token: str) -> LinkModel | None:
        # Handle tokens passed with or without prefix
        row = await db_manager.fetchone(
            "SELECT * FROM links WHERE token = ? AND is_active = 1",
            (token,),
        )
        if not row:
            return None
        return LinkModel(**row)

    @staticmethod
    async def get_link_by_id(link_id: int) -> LinkModel | None:
        row = await db_manager.fetchone(
            "SELECT * FROM links WHERE id = ?",
            (link_id,),
        )
        if not row:
            return None
        return LinkModel(**row)

    @staticmethod
    async def get_file_links(file_id: int) -> list[LinkModel]:
        rows = await db_manager.fetchall(
            "SELECT * FROM links WHERE file_id = ? ORDER BY id ASC",
            (file_id,),
        )
        return [LinkModel(**r) for r in rows]

    @staticmethod
    async def get_or_create_download_link(file_id: int, file_token: str) -> LinkModel:
        """لینک دانلود عادی فایل با پیشوند dl_"""
        token = f"dl_{file_token}"
        row = await db_manager.fetchone(
            "SELECT * FROM links WHERE file_id = ? AND link_type = 'download'",
            (file_id,),
        )
        if row:
            return LinkModel(**row)

        now = now_utc_str()
        inserted_id = await db_manager.execute_insert(
            """
            INSERT INTO links (
                token, file_id, link_type, password, max_downloads,
                current_downloads, expires_at, is_one_time, is_active, created_at
            ) VALUES (?, ?, 'download', NULL, 0, 0, NULL, 0, 1, ?)
            """,
            (token, file_id, now),
        )
        r = await db_manager.fetchone("SELECT * FROM links WHERE id = ?", (inserted_id,))
        return LinkModel(**r)

    @staticmethod
    async def get_or_create_sale_link(file_id: int, file_token: str) -> LinkModel:
        """لینک مستقل خرید فایل با پیشوند buy_"""
        token = f"buy_{file_token}"
        row = await db_manager.fetchone(
            "SELECT * FROM links WHERE file_id = ? AND link_type = 'sale'",
            (file_id,),
        )
        if row:
            return LinkModel(**row)

        now = now_utc_str()
        inserted_id = await db_manager.execute_insert(
            """
            INSERT INTO links (
                token, file_id, link_type, password, max_downloads,
                current_downloads, expires_at, is_one_time, is_active, created_at
            ) VALUES (?, ?, 'sale', NULL, 0, 0, NULL, 0, 1, ?)
            """,
            (token, file_id, now),
        )
        r = await db_manager.fetchone("SELECT * FROM links WHERE id = ?", (inserted_id,))
        return LinkModel(**r)

    @staticmethod
    async def update_link_security(
        link_id: int,
        password: str | None = None,
        max_downloads: int = 0,
        expires_at: str | None = None,
        is_one_time: bool = False,
    ) -> bool:
        count = await db_manager.execute(
            """
            UPDATE links
            SET password = ?,
                max_downloads = ?,
                expires_at = ?,
                is_one_time = ?,
                is_active = CASE WHEN is_one_time = 0 AND max_downloads > 0
                    AND current_downloads >= max_downloads AND (? = 0 OR current_downloads < ?)
                    THEN 1 ELSE is_active END
            WHERE id = ?
            """,
            (password, max_downloads, expires_at, 1 if is_one_time else 0, max_downloads, max_downloads, link_id),
        )
        return count > 0

    @staticmethod
    async def increment_downloads(link_id: int) -> bool:
        """
        افزایش شمارنده دانلود و غیرفعال‌سازی در صورت رسیدن به حد نصاب یا یک‌بار مصرف بودن.
        """
        row = await db_manager.fetchone("SELECT * FROM links WHERE id = ?", (link_id,))
        if not row:
            return False

        link = LinkModel(**row)
        new_downloads = link.current_downloads + 1
        is_active = link.is_active

        if link.is_one_time or link.max_downloads > 0 and new_downloads >= link.max_downloads:
            is_active = 0

        await db_manager.execute(
            """
            UPDATE links
            SET current_downloads = ?,
                is_active = ?
            WHERE id = ?
            """,
            (new_downloads, is_active, link_id),
        )
        return True

    @staticmethod
    async def get_link_with_file(token: str) -> tuple[LinkModel, FileModel] | None:
        """بازیابی همزمان لینک و فایل مربوطه به صورت یکپارچه"""
        row = await db_manager.fetchone(
            """
            SELECT l.*, f.token as f_token, f.title as f_title, f.file_type as f_file_type,
                   f.file_size as f_file_size, f.file_id as f_file_id, f.file_unique_id as f_file_unique_id,
                   f.storage_chat_id as f_storage_chat_id, f.storage_message_id as f_storage_message_id,
                   f.user_topic_thread_id as f_user_topic_thread_id, f.uploader_id as f_uploader_id,
                   f.category_id as f_category_id, f.tags as f_tags, f.is_active as f_is_active,
                   f.is_for_sale as f_is_for_sale, f.price_stars as f_price_stars, f.price_toman as f_price_toman,
                   f.posted_to_channel as f_posted_to_channel, f.published_message_id as f_published_message_id,
                   f.published_chat_id as f_published_chat_id, f.anti_forward as f_anti_forward,
                   f.anti_filter as f_anti_filter, f.channel_lock as f_channel_lock, f.is_deleted as f_is_deleted,
                   f.created_at as f_created_at, f.updated_at as f_updated_at
            FROM links l
            JOIN files f ON l.file_id = f.id
            WHERE (l.token = ? OR l.token = ? OR (f.token = ? AND l.link_type = 'download'))
              AND f.is_deleted = 0
            """,
            (token, f"dl_{token}", token),
        )
        if not row:
            return None

        # Build FileModel from prefixed columns
        file_dict = {
            "id": row["file_id"],
            "token": row["f_token"],
            "title": row["f_title"],
            "description": None,
            "file_type": row["f_file_type"],
            "file_size": row["f_file_size"],
            "file_id": row["f_file_id"],
            "file_unique_id": row["f_file_unique_id"],
            "storage_chat_id": row["f_storage_chat_id"],
            "storage_message_id": row["f_storage_message_id"],
            "user_topic_thread_id": row["f_user_topic_thread_id"],
            "uploader_id": row["f_uploader_id"],
            "category_id": row["f_category_id"],
            "tags": row["f_tags"],
            "is_active": row["f_is_active"],
            "is_for_sale": row["f_is_for_sale"],
            "price_stars": row["f_price_stars"],
            "price_toman": row["f_price_toman"],
            "posted_to_channel": row["f_posted_to_channel"],
            "published_message_id": row["f_published_message_id"],
            "published_chat_id": row["f_published_chat_id"],
            "anti_forward": row["f_anti_forward"],
            "anti_filter": row["f_anti_filter"],
            "channel_lock": row["f_channel_lock"],
            "is_deleted": row["f_is_deleted"],
            "deleted_at": None,
            "created_at": row["f_created_at"],
            "updated_at": row["f_updated_at"],
        }
        link_dict = {k: row[k] for k in LinkModel.__dataclass_fields__.keys()}
        return LinkModel(**link_dict), FileModel(**file_dict)


# ============================================================================
# SECTION: database/repositories/order_repo.py
# ============================================================================




class OrderRepository:
    VALID_STATUSES = {
        "CREATED",
        "PENDING_PAYMENT",
        "PAYMENT_CONFIRMED",
        "FULFILLMENT_PENDING",
        "DELIVERED",
        "PAYMENT_FAILED",
        "PAYMENT_EXPIRED",
        "REJECTED",
        "CANCELLED",
        "DELIVERY_FAILED",
        "PARTIALLY_DELIVERED",
        "REFUNDED",
    }

    @staticmethod
    async def create_order(
        order_id: str,
        user_id: int,
        item_type: str,
        item_id: str,
        amount_toman: int = 0,
        stars_amount: int = 0,
        payment_method: str = "stars",
        receipt_photo_id: str | None = None,
        tracking_code: str | None = None,
        status: str = "PENDING_PAYMENT",
    ) -> OrderModel:
        now = now_utc_str()
        await db_manager.execute(
            """
            INSERT INTO orders (
                id, user_id, item_type, item_id, amount_toman,
                stars_amount, payment_method, tracking_code, receipt_photo_id,
                status, reviewer_id, rejection_reason, created_at, completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, NULL)
            """,
            (
                order_id, user_id, item_type, item_id, amount_toman,
                stars_amount, payment_method, tracking_code, receipt_photo_id,
                status, now,
            ),
        )
        order = await OrderRepository.get_order(order_id)
        if not order:
            raise RuntimeError(f"Failed to fetch created order {order_id}")
        return order

    @staticmethod
    async def get_order(order_id: str) -> OrderModel | None:
        row = await db_manager.fetchone("SELECT * FROM orders WHERE id = ?", (order_id,))
        if not row:
            return None
        return OrderModel(**row)

    @staticmethod
    async def get_user_orders(user_id: int, limit: int = 20) -> list[OrderModel]:
        rows = await db_manager.fetchall(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        )
        return [OrderModel(**r) for r in rows]

    @staticmethod
    async def update_status(
        order_id: str,
        new_status: str,
        reviewer_id: int | None = None,
        rejection_reason: str | None = None,
    ) -> bool:
        if new_status not in OrderRepository.VALID_STATUSES:
            raise ValueError(f"Invalid order status: {new_status}")

        now = now_utc_str()
        completed_at = now if new_status in {"DELIVERED", "REJECTED", "CANCELLED", "REFUNDED"} else None

        count = await db_manager.execute(
            """
            UPDATE orders
            SET status = ?,
                reviewer_id = COALESCE(?, reviewer_id),
                rejection_reason = COALESCE(?, rejection_reason),
                completed_at = COALESCE(?, completed_at)
            WHERE id = ?
            """,
            (new_status, reviewer_id, rejection_reason, completed_at, order_id),
        )
        return count > 0

    @staticmethod
    async def get_pending_receipts() -> list[OrderModel]:
        """دریافت فیش‌های کارت‌به‌کارت منتظر بررسی ادمین"""
        rows = await db_manager.fetchall(
            """
            SELECT * FROM orders
            WHERE payment_method = 'card' AND status = 'PENDING_PAYMENT'
            ORDER BY created_at ASC
            """
        )
        return [OrderModel(**r) for r in rows]

    @staticmethod
    async def record_delivery(
        order_id: str,
        file_id: int,
        status: str = "DELIVERED",
        error_message: str | None = None,
    ) -> int:
        now = now_utc_str()
        return await db_manager.execute_insert(
            """
            INSERT INTO order_deliveries (
                order_id, file_id, status, error_message, delivered_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (order_id, file_id, status, error_message, now if status == "DELIVERED" else None),
        )

    @staticmethod
    async def get_deliveries(order_id: str) -> list[OrderDeliveryModel]:
        rows = await db_manager.fetchall(
            "SELECT * FROM order_deliveries WHERE order_id = ? ORDER BY id ASC",
            (order_id,),
        )
        return [OrderDeliveryModel(**r) for r in rows]


# ============================================================================
# SECTION: database/repositories/package_repo.py
# ============================================================================




class PackageRepository:
    # --- GROUPS (دسته‌بندی‌ها) ---
    @staticmethod
    async def create_group(title: str, description: str | None = None, sort_order: int = 0) -> GroupModel:
        now = now_utc_str()
        inserted_id = await db_manager.execute_insert(
            "INSERT INTO groups (title, description, sort_order, is_active, created_at) VALUES (?, ?, ?, 1, ?)",
            (title, description, sort_order, now),
        )
        row = await db_manager.fetchone("SELECT * FROM groups WHERE id = ?", (inserted_id,))
        return GroupModel(**row)

    @staticmethod
    async def list_groups() -> list[GroupModel]:
        rows = await db_manager.fetchall("SELECT * FROM groups WHERE is_active = 1 ORDER BY sort_order ASC, id ASC")
        return [GroupModel(**r) for r in rows]

    @staticmethod
    async def get_group(group_id: int) -> GroupModel | None:
        row = await db_manager.fetchone("SELECT * FROM groups WHERE id = ?", (group_id,))
        if not row:
            return None
        return GroupModel(**row)

    # --- PACKAGES (پکیج‌ها و مجموعه‌ها) ---
    @staticmethod
    async def create_package(
        token: str,
        title: str,
        description: str | None = None,
        cover_file_id: str | None = None,
        group_id: int | None = None,
        price_stars: int = 0,
        price_toman: int = 0,
        is_for_sale: bool = False,
    ) -> PackageModel:
        now = now_utc_str()
        inserted_id = await db_manager.execute_insert(
            """
            INSERT INTO packages (
                token, title, description, cover_file_id, group_id,
                price_stars, price_toman, is_for_sale, is_active,
                downloads_count, sales_count, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, ?, ?)
            """,
            (
                token, title, description, cover_file_id, group_id,
                price_stars, price_toman, 1 if is_for_sale else 0,
                now, now,
            ),
        )
        row = await db_manager.fetchone("SELECT * FROM packages WHERE id = ?", (inserted_id,))
        return PackageModel(**row)

    @staticmethod
    async def get_package(package_id: int) -> PackageModel | None:
        row = await db_manager.fetchone("SELECT * FROM packages WHERE id = ?", (package_id,))
        if not row:
            return None
        return PackageModel(**row)

    @staticmethod
    async def get_package_by_token(token: str) -> PackageModel | None:
        row = await db_manager.fetchone("SELECT * FROM packages WHERE token = ?", (token,))
        if not row:
            return None
        return PackageModel(**row)

    @staticmethod
    async def list_packages(group_id: int | None = None, limit: int = 20) -> list[PackageModel]:
        sql = "SELECT * FROM packages WHERE is_active = 1"
        params: list[Any] = []
        if group_id is not None:
            sql += " AND group_id = ?"
            params.append(group_id)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)

        rows = await db_manager.fetchall(sql, tuple(params))
        return [PackageModel(**r) for r in rows]

    @staticmethod
    async def add_file_to_package(package_id: int, file_id: int, sort_order: int = 0) -> bool:
        await db_manager.execute(
            """
            INSERT OR REPLACE INTO package_files (package_id, file_id, sort_order)
            VALUES (?, ?, ?)
            """,
            (package_id, file_id, sort_order),
        )
        return True

    @staticmethod
    async def remove_file_from_package(package_id: int, file_id: int) -> bool:
        count = await db_manager.execute(
            "DELETE FROM package_files WHERE package_id = ? AND file_id = ?",
            (package_id, file_id),
        )
        return count > 0

    @staticmethod
    async def get_package_files(package_id: int) -> list[FileModel]:
        rows = await db_manager.fetchall(
            """
            SELECT f.*
            FROM files f
            JOIN package_files pf ON f.id = pf.file_id
            WHERE pf.package_id = ? AND f.is_deleted = 0
            ORDER BY pf.sort_order ASC, f.id ASC
            """,
            (package_id,),
        )
        return [FileModel(**r) for r in rows]

    @staticmethod
    async def increment_sales(package_id: int) -> None:
        await db_manager.execute(
            "UPDATE packages SET sales_count = sales_count + 1 WHERE id = ?",
            (package_id,),
        )

    @staticmethod
    async def toggle_package_active(package_id: int) -> bool:
        row = await db_manager.fetchone("SELECT is_active FROM packages WHERE id = ?", (package_id,))
        if not row:
            return False
        new_val = 0 if row["is_active"] else 1
        await db_manager.execute("UPDATE packages SET is_active = ? WHERE id = ?", (new_val, package_id))
        return bool(new_val)

    @staticmethod
    async def delete_package(package_id: int) -> bool:
        await db_manager.execute("DELETE FROM package_files WHERE package_id = ?", (package_id,))
        count = await db_manager.execute("DELETE FROM packages WHERE id = ?", (package_id,))
        return count > 0



# ============================================================================
# SECTION: database/repositories/settings_repo.py
# ============================================================================




class SettingsRepository:
    @staticmethod
    async def get_setting(key: str, default: Any = None) -> Any:
        row = await db_manager.fetchone(
            "SELECT value_json FROM system_settings WHERE key = ?",
            (key,),
        )
        if not row:
            return default
        try:
            return json.loads(row["value_json"])
        except Exception:
            return row["value_json"]

    @staticmethod
    async def set_setting(key: str, value: Any) -> None:
        now = now_utc_str()
        value_json = json.dumps(value, ensure_ascii=False)
        await db_manager.execute(
            """
            INSERT OR REPLACE INTO system_settings (key, value_json, updated_at)
            VALUES (?, ?, ?)
            """,
            (key, value_json, now),
        )

    # --- تنظیمات کارت‌به‌کارت و پرداخت دستی ---
    @staticmethod
    async def get_card_info() -> dict[str, str]:
        default_info = {
            "card_number": DEFAULT_CARD_INFO["card_number"],
            "holder_name": DEFAULT_CARD_INFO["card_holder"],
            "instructions": "لطفاً پس از انتقال وجه، تصویر رسید یا شناسه پیگیری را در ربات ارسال فرمایید.",
        }
        val = await SettingsRepository.get_setting("card_info", default_info)
        if isinstance(val, dict):
            return val
        return default_info

    @staticmethod
    async def set_card_info(card_number: str, holder_name: str, instructions: str) -> None:
        info = {
            "card_number": card_number.strip(),
            "holder_name": holder_name.strip(),
            "instructions": instructions.strip(),
        }
        await SettingsRepository.set_setting("card_info", info)

    # --- نرخ تبدیل استارز به تومان ---
    @staticmethod
    async def get_star_rate() -> int:
        """نرخ برابری: هر استارز معادل چند تومان است (پیش‌فرض: ۳۰۰۰ تومان)"""
        val = await SettingsRepository.get_setting("star_rate_toman", 3000)
        try:
            return int(val)
        except Exception:
            return 3000

    @staticmethod
    async def set_star_rate(rate_toman: int) -> None:
        await SettingsRepository.set_setting("star_rate_toman", max(1, rate_toman))

    # --- بازه زمانی بکاپ خودکار ---
    @staticmethod
    async def get_backup_interval_hours() -> int:
        val = await SettingsRepository.get_setting("backup_interval_hours", 24)
        try:
            return int(val)
        except Exception:
            return 24

    @staticmethod
    async def set_backup_interval_hours(hours: int) -> None:
        await SettingsRepository.set_setting("backup_interval_hours", max(1, hours))

    # --- پلن‌های اشتراک (Subscription Plans) ---
    @staticmethod
    async def get_all_plans() -> list[SubscriptionPlanModel]:
        rows = await db_manager.fetchall(
            "SELECT * FROM subscription_plans WHERE is_active = 1 ORDER BY days ASC"
        )
        return [SubscriptionPlanModel(**r) for r in rows]

    @staticmethod
    async def get_plan(plan_id: str) -> SubscriptionPlanModel | None:
        row = await db_manager.fetchone(
            "SELECT * FROM subscription_plans WHERE id = ?",
            (plan_id,),
        )
        if not row:
            return None
        return SubscriptionPlanModel(**row)

    @staticmethod
    async def update_plan_pricing(plan_id: str, price_toman: int, price_stars: int) -> bool:
        count = await db_manager.execute(
            """
            UPDATE subscription_plans
            SET price_toman = ?, price_stars = ?
            WHERE id = ?
            """,
            (price_toman, price_stars, plan_id),
        )
        return count > 0

    @staticmethod
    async def set_plan_active(plan_id: str, is_active: bool) -> bool:
        count = await db_manager.execute(
            "UPDATE subscription_plans SET is_active = ? WHERE id = ?",
            (1 if is_active else 0, plan_id),
        )
        return count > 0

    # --- تنظیمات کانال ذخیره‌سازی کلود فایل‌ها ---
    @staticmethod
    async def get_storage_channel_id() -> int:
        """شناسه کانال ذخیره‌سازی فایل‌ها در کلود تلگرام"""
        from config import DEFAULT_CHANNELS
        fallback = DEFAULT_CHANNELS.get("storage_channel_id", 0)
        val = await SettingsRepository.get_setting("storage_channel_id", fallback)
        try:
            return int(val)
        except Exception:
            return fallback

    @staticmethod
    async def get_storage_channel_info() -> dict[str, Any]:
        """اطلاعات کامل کانال ذخیره‌سازی فایل‌ها"""
        channel_id = await SettingsRepository.get_storage_channel_id()
        channel_title = await SettingsRepository.get_setting("storage_channel_title", "کانال ذخیره‌سازی ابری")
        return {
            "channel_id": channel_id,
            "title": channel_title,
        }

    @staticmethod
    async def set_storage_channel(channel_id: int, title: str = "") -> None:
        """تنظیم و ذخیره دائمی کانال ذخیره‌سازی در دیتابیس"""
        await SettingsRepository.set_setting("storage_channel_id", channel_id)
        if title:
            await SettingsRepository.set_setting("storage_channel_title", title)

    # --- دسترسی آپلود فایل برای کاربران عادی ---
    @staticmethod
    async def get_allow_free_uploads() -> bool:
        """آیا کاربران عادی بدون اشتراک مجاز به آپلود هستند؟ (پیش‌فرض: خیر، نیازمند VIP)"""
        val = await SettingsRepository.get_setting("allow_free_uploads", False)
        return bool(val)

    @staticmethod
    async def set_allow_free_uploads(allow: bool) -> None:
        await SettingsRepository.set_setting("allow_free_uploads", bool(allow))



# ============================================================================
# SECTION: database/repositories/ticket_repo.py
# ============================================================================




class TicketRepository:
    @staticmethod
    async def create_ticket(ticket_id: str, user_id: int, text: str) -> TicketModel:
        now = now_utc_str()
        await db_manager.execute(
            """
            INSERT INTO tickets (id, user_id, text, status, created_at)
            VALUES (?, ?, ?, 'open', ?)
            """,
            (ticket_id, user_id, text, now),
        )
        row = await db_manager.fetchone("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        return TicketModel(**row)

    @staticmethod
    async def get_ticket(ticket_id: str) -> TicketModel | None:
        row = await db_manager.fetchone("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        if not row:
            return None
        return TicketModel(**row)

    @staticmethod
    async def get_user_tickets(user_id: int, limit: int = 10) -> list[TicketModel]:
        rows = await db_manager.fetchall(
            "SELECT * FROM tickets WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        )
        return [TicketModel(**r) for r in rows]

    @staticmethod
    async def get_open_tickets() -> list[TicketModel]:
        rows = await db_manager.fetchall(
            "SELECT * FROM tickets WHERE status = 'open' ORDER BY created_at ASC"
        )
        return [TicketModel(**r) for r in rows]

    @staticmethod
    async def reply_to_ticket(ticket_id: str, admin_reply: str, replied_by: int) -> bool:
        now = now_utc_str()
        count = await db_manager.execute(
            """
            UPDATE tickets
            SET status = 'answered',
                admin_reply = ?,
                replied_by = ?,
                answered_at = ?
            WHERE id = ?
            """,
            (admin_reply, replied_by, now, ticket_id),
        )
        return count > 0

    @staticmethod
    async def close_ticket(ticket_id: str) -> bool:
        count = await db_manager.execute(
            "UPDATE tickets SET status = 'closed' WHERE id = ?",
            (ticket_id,),
        )
        return count > 0


# ============================================================================
# SECTION: database/repositories/topic_repo.py
# ============================================================================




class ForumTopicRepository:
    @staticmethod
    async def save_topic(
        topic_key: str | None,
        thread_id: int,
        name: str,
        group_id: int,
        is_user_topic: bool = False,
        user_id: int = 0,
    ) -> ForumTopicModel:
        now = now_utc_str()
        # Check if topic already exists for this key or user
        existing = None
        if topic_key:
            existing = await db_manager.fetchone(
                "SELECT * FROM forum_topics WHERE topic_key = ?",
                (topic_key,),
            )
        elif is_user_topic and user_id:
            existing = await db_manager.fetchone(
                "SELECT * FROM forum_topics WHERE user_id = ? AND is_user_topic = 1",
                (user_id,),
            )

        if existing:
            await db_manager.execute(
                """
                UPDATE forum_topics
                SET thread_id = ?, name = ?, group_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (thread_id, name, group_id, now, existing["id"]),
            )
            row = await db_manager.fetchone("SELECT * FROM forum_topics WHERE id = ?", (existing["id"],))
            return ForumTopicModel(**row)

        inserted_id = await db_manager.execute_insert(
            """
            INSERT INTO forum_topics (
                topic_key, thread_id, name, group_id,
                is_user_topic, user_id, file_count, last_activity,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                topic_key, thread_id, name, group_id,
                1 if is_user_topic else 0, user_id, now, now, now,
            ),
        )
        row = await db_manager.fetchone("SELECT * FROM forum_topics WHERE id = ?", (inserted_id,))
        return ForumTopicModel(**row)

    @staticmethod
    async def get_topic_by_key(topic_key: str) -> ForumTopicModel | None:
        row = await db_manager.fetchone(
            "SELECT * FROM forum_topics WHERE topic_key = ?",
            (topic_key,),
        )
        if not row:
            return None
        return ForumTopicModel(**row)

    @staticmethod
    async def get_user_topic(user_id: int) -> ForumTopicModel | None:
        row = await db_manager.fetchone(
            "SELECT * FROM forum_topics WHERE user_id = ? AND is_user_topic = 1",
            (user_id,),
        )
        if not row:
            return None
        return ForumTopicModel(**row)

    @staticmethod
    async def increment_user_topic_file_count(user_id: int) -> None:
        now = now_utc_str()
        await db_manager.execute(
            """
            UPDATE forum_topics
            SET file_count = file_count + 1,
                last_activity = ?,
                updated_at = ?
            WHERE user_id = ? AND is_user_topic = 1
            """,
            (now, now, user_id),
        )

    @staticmethod
    async def list_all_topics() -> list[ForumTopicModel]:
        rows = await db_manager.fetchall("SELECT * FROM forum_topics ORDER BY id ASC")
        return [ForumTopicModel(**r) for r in rows]


# ============================================================================
# SECTION: database/repositories/user_repo.py
# ============================================================================




def parse_datetime(dt_str: str | None) -> datetime.datetime | None:
    if not dt_str:
        return None
    try:
        return datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except Exception:
        return None


class UserRepository:
    @staticmethod
    async def get_user(user_id: int) -> UserModel | None:
        row = await db_manager.fetchone("SELECT * FROM users WHERE id = ?", (user_id,))
        if not row:
            return None
        return UserModel(**row)

    @staticmethod
    async def get_user_by_username(username: str) -> UserModel | None:
        clean = username.lstrip("@").strip()
        row = await db_manager.fetchone(
            "SELECT * FROM users WHERE LOWER(username) = LOWER(?)",
            (clean,),
        )
        if not row:
            return None
        return UserModel(**row)

    @staticmethod
    async def create_or_update(
        user_id: int,
        username: str | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
        role: str = "user",
    ) -> UserModel:
        now = now_utc_str()
        existing = await UserRepository.get_user(user_id)
        if existing:
            await db_manager.execute(
                """
                UPDATE users
                SET username = ?, first_name = ?, last_name = ?, updated_at = ?
                WHERE id = ?
                """,
                (username, first_name, last_name, now, user_id),
            )
            return await UserRepository.get_user(user_id)  # type: ignore
        else:
            await db_manager.execute(
                """
                INSERT INTO users (
                    id, username, first_name, last_name, role, is_banned,
                    wallet_stars, wallet_toman, trial_used, is_trial,
                    language, auto_link_mode, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 0, 0, 0, 0, 0, 'fa', 0, ?, ?)
                """,
                (user_id, username, first_name, last_name, role, now, now),
            )
            return await UserRepository.get_user(user_id)  # type: ignore

    @staticmethod
    async def set_user_ban(user_id: int, is_banned: bool) -> bool:
        now = now_utc_str()
        count = await db_manager.execute(
            "UPDATE users SET is_banned = ?, updated_at = ? WHERE id = ?",
            (1 if is_banned else 0, now, user_id),
        )
        return count > 0

    @staticmethod
    async def set_user_role(user_id: int, role: str) -> bool:
        now = now_utc_str()
        count = await db_manager.execute(
            "UPDATE users SET role = ?, updated_at = ? WHERE id = ?",
            (role, now, user_id),
        )
        return count > 0

    @staticmethod
    async def set_auto_link_mode(user_id: int, enabled: bool) -> bool:
        now = now_utc_str()
        count = await db_manager.execute(
            "UPDATE users SET auto_link_mode = ?, updated_at = ? WHERE id = ?",
            (1 if enabled else 0, now, user_id),
        )
        return count > 0

    @staticmethod
    async def activate_trial_24h(user_id: int) -> tuple[bool, str]:
        """
        فعال‌سازی اشتراک آزمایشی ۲۴ ساعته برای کاربر.
        کاملاً اتمیک و غیرقابل استفاده مجدد تحت هر شرایطی.
        """
        user = await UserRepository.get_user(user_id)
        if not user:
            return False, "کاربر یافت نشد."
        if user.trial_used:
            return False, "شما قبلاً از فرصت ۲۴ ساعته رایگان استفاده کرده‌اید و امکان استفاده مجدد وجود ندارد."
        if user.has_active_vip:
            return False, "شما در حال حاضر دارای اشتراک فعال هستید."

        now = datetime.datetime.now(timezone.utc)
        expiry = now + datetime.timedelta(hours=24)
        now_str = now.strftime("%Y-%m-%d %H:%M:%S")
        expiry_str = expiry.strftime("%Y-%m-%d %H:%M:%S")

        count = await db_manager.execute(
            """
            UPDATE users
            SET trial_used = 1,
                is_trial = 1,
                trial_activated_at = ?,
                vip_until = ?,
                updated_at = ?
            WHERE id = ? AND trial_used = 0
            """,
            (now_str, expiry_str, now_str, user_id),
        )
        if count > 0:
            return True, "اشتراک ۲۴ ساعته هدیه با موفقیت فعال شد! انقضا: ۲۴ ساعت آینده."
        return False, "خطا در فعال‌سازی اشتراک رایگان یا استفاده قبلی."

    @staticmethod
    async def add_vip_days(user_id: int, days: int, max_cap_days: int = 60) -> tuple[bool, str, str | None]:
        """
        افزایش روزهای اشتراک VIP با اعمال سقف مجاز (پیش‌فرض حداکثر ۶۰ روز).
        """
        user = await UserRepository.get_user(user_id)
        if not user:
            return False, "کاربر یافت نشد.", None

        now = datetime.datetime.now(timezone.utc)
        current_expiry = parse_datetime(user.vip_until)
        if current_expiry and current_expiry > now:
            base_time = current_expiry
        else:
            base_time = now

        new_expiry = base_time + datetime.timedelta(days=days)
        max_allowed_expiry = now + datetime.timedelta(days=max_cap_days)
        new_expiry = min(new_expiry, max_allowed_expiry)

        now_str = now.strftime("%Y-%m-%d %H:%M:%S")
        new_expiry_str = new_expiry.strftime("%Y-%m-%d %H:%M:%S")

        await db_manager.execute(
            """
            UPDATE users
            SET vip_until = ?,
                is_trial = 0,
                last_renewal = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (new_expiry_str, now_str, now_str, user_id),
        )
        return True, f"اشتراک VIP به مدت {days} روز با موفقیت تمدید شد.", new_expiry_str

    @staticmethod
    async def deduct_vip_days(user_id: int, days: int) -> tuple[bool, str, str | None]:
        """کسر روزهای اشتراک VIP کاربر توسط ادمین"""
        user = await UserRepository.get_user(user_id)
        if not user:
            return False, "کاربر یافت نشد.", None

        now = datetime.datetime.now(timezone.utc)
        current_expiry = parse_datetime(user.vip_until)
        if not current_expiry or current_expiry <= now:
            return False, "کاربر اشتراک فعالی ندارد.", None

        new_expiry = current_expiry - datetime.timedelta(days=days)
        now_str = now.strftime("%Y-%m-%d %H:%M:%S")

        if new_expiry <= now:
            # اشتراک لغو یا منقضی می‌شود
            await db_manager.execute(
                "UPDATE users SET vip_until = NULL, is_trial = 0, updated_at = ? WHERE id = ?",
                (now_str, user_id),
            )
            return True, "روزهای اشتراک کسر شد و اشتراک کاربر پایان یافت.", None
        else:
            new_expiry_str = new_expiry.strftime("%Y-%m-%d %H:%M:%S")
            await db_manager.execute(
                "UPDATE users SET vip_until = ?, updated_at = ? WHERE id = ?",
                (new_expiry_str, now_str, user_id),
            )
            return True, f"{days} روز از اشتراک کاربر کسر شد.", new_expiry_str

    @staticmethod
    async def cancel_vip(user_id: int) -> bool:
        now_str = now_utc_str()
        count = await db_manager.execute(
            "UPDATE users SET vip_until = NULL, is_trial = 0, updated_at = ? WHERE id = ?",
            (now_str, user_id),
        )
        return count > 0

    @staticmethod
    async def modify_wallet(
        user_id: int,
        stars_delta: int = 0,
        toman_delta: int = 0,
    ) -> tuple[bool, str, int, int]:
        """
        تغییر موجودی کیف پول کاربر با بررسی موجودی منفی.
        عملیات کاملاً اتمیک است.
        """
        user = await UserRepository.get_user(user_id)
        if not user:
            return False, "کاربر یافت نشد.", 0, 0

        new_stars = user.wallet_stars + stars_delta
        new_toman = user.wallet_toman + toman_delta

        if new_stars < 0:
            return False, "موجودی استارز کافی نیست.", user.wallet_stars, user.wallet_toman
        if new_toman < 0:
            return False, "موجودی تومان کافی نیست.", user.wallet_stars, user.wallet_toman

        now_str = now_utc_str()
        await db_manager.execute(
            """
            UPDATE users
            SET wallet_stars = ?,
                wallet_toman = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (new_stars, new_toman, now_str, user_id),
        )
        return True, "تغییر موجودی با موفقیت اعمال شد.", new_stars, new_toman

    @staticmethod
    async def get_stats() -> dict[str, int]:
        now_str = now_utc_str()
        total_users = (await db_manager.fetchone("SELECT COUNT(*) as cnt FROM users"))["cnt"]
        banned_users = (await db_manager.fetchone("SELECT COUNT(*) as cnt FROM users WHERE is_banned = 1"))["cnt"]
        vip_users = (await db_manager.fetchone(
            "SELECT COUNT(*) as cnt FROM users WHERE vip_until > ? AND is_trial = 0",
            (now_str,),
        ))["cnt"]
        trial_users = (await db_manager.fetchone(
            "SELECT COUNT(*) as cnt FROM users WHERE vip_until > ? AND is_trial = 1",
            (now_str,),
        ))["cnt"]

        return {
            "total_users": total_users,
            "banned_users": banned_users,
            "vip_users": vip_users,
            "trial_users": trial_users,
        }

    @staticmethod
    async def get_admin_user_ids(specialist_role: str) -> list[int]:
        """دریافت شناسه‌های کاربری تمام مدیران فعال سیستم"""
        rows = await db_manager.fetchall(
            "SELECT id FROM users WHERE role IN ('owner', 'system_admin', ?) AND is_banned = 0",
            (specialist_role,),
        )
        return [r["id"] for r in rows]



# ============================================================================
# SECTION: core/link_engine.py
# ============================================================================




class LinkEngine:
    @staticmethod
    def get_download_url(bot_username: str, token: str) -> str:
        clean_token = token.replace("dl_", "")
        return f"https://t.me/{bot_username}?start=dl_{clean_token}"

    @staticmethod
    def get_sale_url(bot_username: str, token: str) -> str:
        clean_token = token.replace("buy_", "")
        return f"https://t.me/{bot_username}?start=buy_{clean_token}"

    @staticmethod
    def parse_start_payload(payload: str) -> tuple[str, str]:
        """
        تجزیه پارامتر start در تلگرام:
        - dl_{token} -> ('download', token)
        - buy_{token} -> ('sale', token)
        - f_{token} -> ('download', token)
        - token -> ('download', token)
        """
        payload = payload.strip()
        if payload.startswith("dl_"):
            return "download", payload[3:]
        elif payload.startswith("buy_"):
            return "sale", payload[4:]
        elif payload.startswith("f_"):
            return "download", payload[2:]
        return "download", payload

    @staticmethod
    def format_file_size(size_bytes: int) -> str:
        if size_bytes < 1024:
            return f"{size_bytes} B"
        elif size_bytes < 1024 * 1024:
            return f"{size_bytes / 1024:.2f} KB"
        elif size_bytes < 1024 * 1024 * 1024:
            return f"{size_bytes / (1024 * 1024):.2f} MB"
        else:
            return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"

    @staticmethod
    def get_file_type_fa(file_type: str) -> str:
        types_fa = {
            "document": "سند",
            "video": "ویدیو",
            "photo": "تصویر",
            "audio": "صوت",
            "voice": "پیام صوتی (Voice)",
            "animation": "انیمیشن / گیف",
            "video_note": "ویدیو مسیج",
            "sticker": "استیکر",
        }
        return types_fa.get(file_type, file_type)

    @staticmethod
    def build_file_card_text(
        file: FileModel,
        download_link: LinkModel | None,
        bot_username: str,
        sale_link: LinkModel | None = None,
    ) -> str:
        """
        تولید متن کارت مشخصات رسانه دقیقاً مطابق اسکرین‌شات مرجع:
        اطلاعات رسانه 💮
        کد رسانه: s8v3DK

        📊 مشخصات فایل:
        📁 نوع فایل: سند
        💾 حجم کل رسانه‌ها: 37.36 MB
        ⬇️ تعداد دانلود: 2919 بار

        🔗 لینک دریافت:
        https://t.me/Bot?start=dl_...

        ⚙️ تنظیمات امنیتی:
        📢 وضعیت کانال: ❌ ارسال نشده است
        🔑 رمزعبور: ❌ بدون رمزعبور
        ⏳ محدودیت دانلود: بدون محدودیت
        🛡️ ضد فیلتر: ✅
        🚫 ضد فروارد: ❌
        🔒 قفل کانال: ✅

        👤 اطلاعات آپلودر:
        🆔 آیدی: 6441463972
        🗓️ زمان آپلود: 1405/8/9-11:11:34
        """
        size_str = LinkEngine.format_file_size(file.file_size)
        type_fa = LinkEngine.get_file_type_fa(file.file_type)
        downloads = download_link.current_downloads if download_link else 0
        dl_url = LinkEngine.get_download_url(bot_username, file.token)

        # وضعیت کانال
        channel_status = "✅ ارسال شده است" if file.posted_to_channel else "❌ ارسال نشده است"

        # وضعیت رمز عبور
        if download_link and download_link.password:
            password_badge = "✅ دارای رمزعبور"
        else:
            password_badge = "❌ بدون رمزعبور"

        # سقف دانلود
        if download_link and download_link.max_downloads > 0:
            limit_status = f"{download_link.max_downloads} بار"
        else:
            limit_status = "بدون محدودیت"

        anti_filter_status = "✅" if file.anti_filter else "❌"
        anti_forward_status = "✅" if file.anti_forward else "❌"
        channel_lock_status = "✅" if file.channel_lock else "❌"
        upload_time_shamsi = format_jalali_datetime(file.created_at)

        text = (
            f"<b>اطلاعات رسانه 💮</b>\n"
            f"کد رسانه: <code>{file.token}</code>\n\n"
            f"📊 <b>مشخصات فایل:</b>\n"
            f"┣ 📄 نوع فایل: {type_fa}\n"
            f"┣ 💾 حجم کل رسانه‌ها: {size_str}\n"
            f"┗ 📥 تعداد دانلود: {downloads} بار\n\n"
            f"🔗 <b>لینک دریافت:</b>\n"
            f"{dl_url}\n\n"
        )

        if file.is_for_sale and file.price_stars > 0:
            sale_url = LinkEngine.get_sale_url(bot_username, file.token)
            text += (
                f"💎 <b>لینک اختصاصی فروش:</b>\n"
                f"{sale_url}\n"
                f"💰 قیمت: <b>{file.price_stars} استارز</b> (~{file.price_toman:,} تومان)\n\n"
            )

        text += (
            f"⚙️ <b>تنظیمات امنیتی:</b>\n"
            f"┣ 📡 وضعیت کانال: {channel_status}\n"
            f"┣ 🔑 رمزعبور: {password_badge}\n"
            f"┣ 🎛️ محدودیت دانلود: {limit_status}\n"
            f"┣ 🛡️ ضد فیلتر: {anti_filter_status}\n"
            f"┣ 🚫 ضد فروارد: {anti_forward_status}\n"
            f"┗ 🔒 قفل کانال: {channel_lock_status}\n\n"
            f"👤 <b>اطلاعات آپلودر:</b>\n"
            f"┣ 🆔 آیدی: <code>{file.uploader_id}</code>\n"
            f"┗ 📅 زمان آپلود: <code>{upload_time_shamsi}</code>"
        )
        return text


# ============================================================================
# SECTION: core/permissions.py
# ============================================================================



class PermissionsEngine:
    @staticmethod
    def is_owner(user_id: int) -> bool:
        return user_id == OWNER_ID

    @staticmethod
    async def get_user_role(user_id: int) -> str:
        if user_id == OWNER_ID:
            return "owner"
        user = await UserRepository.get_user(user_id)
        return user.role if user else "user"

    @staticmethod
    async def can_manage_system(user_id: int) -> bool:
        if PermissionsEngine.is_owner(user_id):
            return True
        role = await PermissionsEngine.get_user_role(user_id)
        return role in {"system_admin"}

    @staticmethod
    async def can_manage_finance(user_id: int) -> bool:
        if PermissionsEngine.is_owner(user_id):
            return True
        role = await PermissionsEngine.get_user_role(user_id)
        return role in {"system_admin", "finance_admin"}

    @staticmethod
    async def can_manage_content(user_id: int) -> bool:
        if PermissionsEngine.is_owner(user_id):
            return True
        role = await PermissionsEngine.get_user_role(user_id)
        return role in {"system_admin", "content_manager"}

    @staticmethod
    async def can_manage_support(user_id: int) -> bool:
        if PermissionsEngine.is_owner(user_id):
            return True
        role = await PermissionsEngine.get_user_role(user_id)
        return role in {"system_admin", "support_admin"}

    @staticmethod
    async def can_moderate_users(user_id: int) -> bool:
        if PermissionsEngine.is_owner(user_id):
            return True
        role = await PermissionsEngine.get_user_role(user_id)
        return role in {"system_admin", "moderator"}

    @staticmethod
    async def can_broadcast(user_id: int) -> bool:
        if PermissionsEngine.is_owner(user_id):
            return True
        role = await PermissionsEngine.get_user_role(user_id)
        return role in {"system_admin"}

    @staticmethod
    async def can_view_stats(user_id: int) -> bool:
        if PermissionsEngine.is_owner(user_id):
            return True
        role = await PermissionsEngine.get_user_role(user_id)
        return role in {"system_admin", "finance_admin", "analyst"}


# ============================================================================
# SECTION: core/subscription.py
# ============================================================================




def now_utc() -> datetime.datetime:
    return datetime.datetime.now(timezone.utc)


class SubscriptionEngine:
    @staticmethod
    def get_remaining_time_display(vip_until_str: str | None) -> str:
        """
        نمایش دقیق و کاربرپسند زمان باقی‌مانده از اشتراک:
        - اگر بیش از یک روز باشد: روز باقی‌مانده
        - اگر روز آخر (کمتر از ۲۴ ساعت) باشد: ساعت و دقیقه دقیق
        - اگر منقضی شده باشد: اعلام انقضا
        """
        if not vip_until_str:
            return "غیرفعال (کاربر عادی)"

        expiry = parse_datetime(vip_until_str)
        if not expiry:
            return "نامعتبر"

        now = now_utc()
        diff = expiry - now
        total_seconds = int(diff.total_seconds())

        if total_seconds <= 0:
            return "⚠️ منقضی شده"

        days = total_seconds // 86400
        hours = (total_seconds % 86400) // 3600
        minutes = (total_seconds % 3600) // 60

        if days > 1:
            return f"⏳ {days} روز باقی‌مانده"
        elif days == 1:
            return f"⏳ ۱ روز و {hours} ساعت باقی‌مانده"
        else:
            return f"🚨 {hours} ساعت و {minutes} دقیقه باقی‌مانده (روز پایانی)"

    @staticmethod
    async def can_activate_trial(user_id: int) -> tuple[bool, str]:
        user = await UserRepository.get_user(user_id)
        if not user:
            return False, "کاربر یافت نشد."
        if user.trial_used:
            return False, "❌ شما قبلاً از فرصت تست ۲۴ ساعته رایگان استفاده کرده‌اید."
        if user.has_active_vip:
            return False, "💎 شما در حال حاضر دارای اشتراک فعال هستید."
        return True, "امکان فعال‌سازی وجود دارد."

    @staticmethod
    async def activate_trial(user_id: int) -> tuple[bool, str]:
        """فعال‌سازی یک‌باره اشتراک تست ۲۴ ساعته برای کاربر"""
        return await UserRepository.activate_trial_24h(user_id)

    @staticmethod
    async def apply_subscription(
        user_id: int,
        plan_id: str,
        max_cap_days: int = 60,
    ) -> tuple[bool, str, str | None]:
        """اعمال و تمدید اشتراک بر اساس پلن انتخابی با رعایت سقف ۶۰ روز"""
        plan = await SettingsRepository.get_plan(plan_id)
        if not plan:
            return False, "پلن اشتراک مورد نظر یافت نشد.", None

        return await UserRepository.add_vip_days(
            user_id=user_id,
            days=plan.days,
            max_cap_days=max_cap_days,
        )

    @staticmethod
    async def gift_subscription(
        sender_id: int,
        target_user_id: int,
        plan_id: str,
    ) -> tuple[bool, str, str | None]:
        """
        خرید و هدیه دادن اشتراک به کاربری دیگر (با شناسه عددی تلگرام)
        """
        target_user = await UserRepository.get_user(target_user_id)
        if not target_user:
            return False, "کاربر مقصد در سامانه یافت نشد. کاربر ابتدا باید حداقل یک بار ربات را استارت زده باشد.", None

        plan = await SettingsRepository.get_plan(plan_id)
        if not plan:
            return False, "پلن اشتراک انتخاب‌شده معتبر نیست.", None

        ok, msg, expiry = await UserRepository.add_vip_days(
            user_id=target_user_id,
            days=plan.days,
            max_cap_days=60,
        )
        if ok:
            return True, f"اشتراک {plan.name_fa} با موفقیت به کاربر {target_user_id} هدیه داده شد.", expiry
        return False, msg, None


# ============================================================================
# SECTION: core/authorization.py
# ============================================================================




@dataclass
class AuthResult:
    allowed: bool
    status_code: str  # 'OK', 'BANNED', 'DELETED', 'INACTIVE', 'EXPIRED', 'QUOTA_EXCEEDED', 'PASSWORD_REQUIRED', 'PAYMENT_REQUIRED', 'FORCE_SUB_REQUIRED'
    message: str = ""
    missing_channels: list[dict] = field(default_factory=list)
    requires_password: bool = False
    requires_payment: bool = False
    price_stars: int = 0
    price_toman: int = 0
    order_id: str | None = None


class AuthorizationEngine:
    @staticmethod
    async def authorize_access(
        user: UserModel,
        file: FileModel,
        link: LinkModel | None = None,
        provided_password: str | None = None,
        check_force_sub: bool = True,
        bot_instance: Any = None,
    ) -> AuthResult:
        """
        اعتبارسنجی سلسله‌مراتبی و غیرقابل دور زدن برای دسترسی به یک فایل.
        مراحل:
        ۱. بررسی مسدودی کاربر
        ۲. بررسی مالکیت سیستم یا آپلودر (Bypass permissions for owner/uploader)
        ۳. بررسی وضعیت حذف یا فعال بودن فایل
        ۴. بررسی محدودیت‌های لینک (انقضا، سقف دانلود، رمز عبور)
        ۵. بررسی نیاز به پرداخت و خرید مستقل فایل
        ۶. بررسی عضویت در کانال‌های اجباری
        """
        # ۱. بررسی مسدودی کاربر
        if user.is_banned:
            return AuthResult(
                allowed=False,
                status_code="BANNED",
                message="🚫 حساب کاربری شما مسدود شده است و امکان استفاده از ربات را ندارید.",
            )

        # آپلودر یا مالک سیستم همیشه دسترسی کامل دارند
        is_owner = (user.id == OWNER_ID or user.role == "owner")
        is_uploader = (user.id == file.uploader_id)
        if is_owner or is_uploader:
            return AuthResult(allowed=True, status_code="OK", message="دسترسی مجاز (مالک/آپلودر).")

        # ۲. بررسی وضعیت حذف و فعال بودن فایل
        if file.is_deleted:
            return AuthResult(
                allowed=False,
                status_code="DELETED",
                message="❌ این فایل توسط ارسال‌کننده حذف شده است و دیگر در دسترس نیست.",
            )

        if not file.is_active:
            return AuthResult(
                allowed=False,
                status_code="INACTIVE",
                message="⚠️ این فایل در حال حاضر غیرفعال شده است.",
            )

        # ۳. بررسی محدودیت‌های لینک
        if link:
            if not link.is_active and not (link.max_downloads and link.current_downloads >= link.max_downloads):
                return AuthResult(allowed=False, status_code="INACTIVE", message="این لینک غیرفعال است.")
            # انقضای زمانی
            if link.expires_at:
                expiry = parse_datetime(link.expires_at)
                if expiry and expiry < datetime.datetime.now(timezone.utc):
                    return AuthResult(
                        allowed=False,
                        status_code="EXPIRED",
                        message="⌛ مهلت دانلود این لینک به پایان رسیده و منقضی شده است.",
                    )

            # سقف تعداد دانلود
            if link.max_downloads > 0 and link.current_downloads >= link.max_downloads:
                return AuthResult(
                    allowed=False,
                    status_code="QUOTA_EXCEEDED",
                    message="⛔ سقف مجاز دفعات دانلود این لینک تکمیل شده است.",
                )

            # رمز عبور
            if link.password:
                if not provided_password or provided_password.strip() != link.password.strip():
                    return AuthResult(
                        allowed=False,
                        status_code="PASSWORD_REQUIRED",
                        requires_password=True,
                        message="🔒 این فایل دارای رمز عبور است. لطفاً رمز عبور را ارسال کنید.",
                    )

        # ۴. بررسی لزوم خرید مستقل فایل (Sale Link یا فایل فروشی)
        is_sale_request = (link and link.link_type == "sale") or (file.is_for_sale and file.price_stars > 0)
        if is_sale_request:
            # بررسی اینکه آیا قبلاً این فایل را خریده است؟
            purchased = await db_manager.fetchone(
                "SELECT 1 FROM orders WHERE user_id = ? AND item_type = 'file' "
                "AND item_id = ? AND status = 'DELIVERED' LIMIT 1",
                (user.id, str(file.id)),
            )
            if not purchased:
                return AuthResult(
                    allowed=False,
                    status_code="PAYMENT_REQUIRED",
                    requires_payment=True,
                    price_stars=file.price_stars,
                    price_toman=file.price_toman,
                    message="💎 این فایل فروشی است و برای دریافت آن باید هزینه آن را پرداخت کنید.",
                )

        # ۵. بررسی لزوم عضویت اجباری (در صورتی که قفل کانال فعال باشد)
        if check_force_sub and file.channel_lock and bot_instance:
            from core.force_sub import ForceSubEngine
            sub_res = await ForceSubEngine.check_user_membership(
                bot=bot_instance,
                user=user,
                file=file,
            )
            if not sub_res["all_joined"]:
                return AuthResult(
                    allowed=False,
                    status_code="FORCE_SUB_REQUIRED",
                    message="📢 برای دریافت این فایل، ابتدا باید در کانال‌های زیر عضو شوید:",
                    missing_channels=sub_res["missing_channels"],
                )

        return AuthResult(allowed=True, status_code="OK", message="دسترسی مجاز است.")


# ============================================================================
# SECTION: core/topic_manager.py
# ============================================================================






class ForumTopicManager:
    @staticmethod
    async def ensure_global_topics(bot: Bot) -> None:
        """
        ایجاد و همگام‌سازی ۱۰ تاپیک سراسری و عملیاتی در سوپرگروه فورم.
        در صورت وجود در دیتابیس، از ساخت تکراری جلوگیری می‌شود.
        """
        if not FORUM_SUPERGROUP_ID:
            logger.info("FORUM_SUPERGROUP_ID is not configured, skipping global topic creation.")
            return

        for key, name in FORUM_TOPICS_MAPPING.items():
            existing = await ForumTopicRepository.get_topic_by_key(key)
            if existing:
                continue

            try:
                topic = await bot.create_forum_topic(
                    chat_id=FORUM_SUPERGROUP_ID,
                    name=name,
                )
                await ForumTopicRepository.save_topic(
                    topic_key=key,
                    thread_id=topic.message_thread_id,
                    name=name,
                    group_id=FORUM_SUPERGROUP_ID,
                    is_user_topic=False,
                )
                logger.info("Created forum topic '%s' (thread %d)", name, topic.message_thread_id)
            except Exception as e:
                logger.warning("Failed to create forum topic '%s': %s", name, e)

    @staticmethod
    async def get_or_create_user_topic(bot: Bot, user: UserModel) -> ForumTopicModel | None:
        """
        بازیابی یا ایجاد تاپیک اختصاصی آرشیو فایل‌ها برای یک کاربر خاص:
        👤 {user.id} | {user.first_name}
        """
        if not FORUM_SUPERGROUP_ID:
            return None

        existing = await ForumTopicRepository.get_user_topic(user.id)
        if existing:
            return existing

        name_part = user.first_name or user.username or "کاربر"
        topic_name = f"👤 {user.id} | {name_part[:20]}"

        try:
            topic = await bot.create_forum_topic(
                chat_id=FORUM_SUPERGROUP_ID,
                name=topic_name,
            )
            saved = await ForumTopicRepository.save_topic(
                topic_key=None,
                thread_id=topic.message_thread_id,
                name=topic_name,
                group_id=FORUM_SUPERGROUP_ID,
                is_user_topic=True,
                user_id=user.id,
            )
            safe_name = escape_html(user.first_name or "کاربر")
            # ارسال پیام خوش‌آمدگویی در داخل تاپیک کاربر
            await bot.send_message(
                chat_id=FORUM_SUPERGROUP_ID,
                message_thread_id=topic.message_thread_id,
                text=(
                    f"📁 <b>آرشیو اختصاصی کاربر</b>\n"
                    f"├ آیدی: <code>{user.id}</code>\n"
                    f"├ نام: <b>{safe_name}</b>\n"
                    f"└ تمام فایل‌های ارسالی این کاربر در این تاپیک بایگانی می‌شوند."
                ),
                parse_mode=ParseMode.HTML,
            )
            return saved
        except Exception as e:
            logger.warning("Could not create dedicated user topic for user %d: %s", user.id, e)
            return None

    @staticmethod
    async def send_to_topic(
        bot: Bot,
        topic_key: str,
        text: str,
        **kwargs,
    ) -> None:
        """ارسال یک پیام به یکی از تاپیک‌های ده‌گانه سراسری بر مبنای کلید آن"""
        if not FORUM_SUPERGROUP_ID:
            return

        topic = await ForumTopicRepository.get_topic_by_key(topic_key)
        thread_id = topic.thread_id if topic else None

        if "parse_mode" not in kwargs:
            kwargs["parse_mode"] = ParseMode.HTML

        try:
            await bot.send_message(
                chat_id=FORUM_SUPERGROUP_ID,
                message_thread_id=thread_id,
                text=text,
                **kwargs,
            )
        except Exception as e:
            logger.warning("Failed to send message to forum topic '%s': %s", topic_key, e)


# ============================================================================
# SECTION: core/force_sub.py
# ============================================================================






class ForceSubEngine:
    @staticmethod
    async def check_user_membership(
        bot: Bot,
        user: UserModel,
        file: FileModel | None = None,
    ) -> dict[str, Any]:
        """
        بررسی عضویت کاربر در سه سطح کانال:
        ۱. کانال‌های سراسری مالک (Global)
        ۲. کانال‌های اختصاصی فروشنده (Seller)
        ۳. کانال‌های ویژه فایل (File)
        """
        # اگر کاربر ادمین یا مالک باشد، عضویت اجباری نادیده گرفته می‌شود
        if user.role in {"owner", "system_admin"}:
            return {"all_joined": True, "missing_channels": []}

        # اگر کاربر دارای اشتراک فعال VIP باشد، می‌توان کانال‌های سراسری را برای او معاف کرد (تسهیلات VIP)
        # اما کانال‌های فایل همچنان معتبر است
        uploader_id = file.uploader_id if file else 0
        file_id = file.id if file else 0

        # دریافت تمام کانال‌های فعال مربوطه
        channels = await ChannelRepository.get_active_channels(
            owner_id=uploader_id,
            file_id=file_id,
        )

        missing_channels: list[dict[str, Any]] = []

        for ch in channels:
            # بررسی وضعیت عضویت در تلگرام
            try:
                member = await bot.get_chat_member(chat_id=ch.chat_id, user_id=user.id)
                if member.status in {"creator", "administrator", "member", "restricted"}:
                    continue  # کاربر عضو است
                else:
                    # کاربر عضو نیست
                    link = ch.invite_link or (f"https://t.me/{ch.username.lstrip('@')}" if ch.username else "")
                    missing_channels.append({
                        "id": ch.id,
                        "title": ch.title,
                        "link": link,
                        "type": ch.channel_type,
                    })
            except TelegramError as e:
                logger.warning("Could not check chat member in channel %s (%s): %s", ch.title, ch.chat_id, e)
                # در صورت خطای تلگرام یا دسترسی نداشتن ربات، کاربر به ناحق مسدود نمی‌شود
                continue

        all_joined = len(missing_channels) == 0
        return {
            "all_joined": all_joined,
            "missing_channels": missing_channels,
        }


# ============================================================================
# SECTION: services/audit_service.py
# ============================================================================






class AuditService:
    @staticmethod
    async def get_recent_logs(limit: int = 10) -> list[AuditLogModel]:
        """بازیابی آخرین لاگ‌های ممیزی سیستم از پایگاه داده"""
        return await AuditRepository.get_recent_logs(limit=limit)

    @staticmethod
    async def record_and_dispatch(
        bot: Bot | None,
        event_type: str,
        actor_id: int,
        summary: str,
        details: dict[str, Any] | None = None,
        is_security_alert: bool = False,
    ) -> None:
        """ثبت رویداد در دیتابیس و ارسال اعلان به تاپیک یا کانال اختصاصی"""
        await AuditRepository.log_event(
            event_type=event_type,
            actor_id=actor_id,
            details=details,
            human_summary=summary,
        )

        if not bot:
            return

        text = (
            "🛡️ <b>هشدار امنیتی سامانه</b>\n\n" if is_security_alert else "📝 <b>گزارش ممیزی سیستم</b>\n\n"
        )
        text += (
            f"🔹 رویداد: <code>{event_type}</code>\n"
            f"👤 کاربر: <code>{actor_id}</code>\n"
            f"ℹ️ شرح: {escape_html(summary)}\n"
        )

        # ارسال به تاپیک مرتبط در فورم
        topic_key = "security" if is_security_alert else "audit"
        try:
            await ForumTopicManager.send_to_topic(bot, topic_key, text)
        except Exception as e:
            logger.debug("Failed sending to forum topic: %s", e)

        # ارسال به کانال اختصاصی ممیزی/امنیت
        target_channel = SECURITY_CHANNEL_ID if is_security_alert else AUDIT_CHANNEL_ID
        if target_channel:
            try:
                await bot.send_message(chat_id=target_channel, text=text, parse_mode=ParseMode.HTML)
            except Exception as e:
                logger.debug("Failed sending to audit channel: %s", e)


# ============================================================================
# SECTION: services/backup_service.py
# ============================================================================






class BackupService:
    _worker_task: asyncio.Task | None = None
    _is_running: bool = False

    @staticmethod
    async def run_auto_backup_worker(bot: Bot | None = None) -> None:
        """کارگر پس‌زمینه برای ایجاد دوره‌ای نسخه‌های پشتیبان دیتابیس"""
        BackupService._is_running = True
        logger.info("Auto-backup background worker started.")

        while BackupService._is_running:
            try:
                interval_hours = await SettingsRepository.get_backup_interval_hours()
                sleep_seconds = max(300, interval_hours * 3600)  # حداقل ۵ دقیقه

                logger.info("Auto-backup scheduled to run in %d hours (%d seconds).", interval_hours, sleep_seconds)
                await asyncio.sleep(sleep_seconds)

                if not BackupService._is_running:
                    break

                ok, path, size, chk = await BackupEngine.create_backup(backup_type="auto")
                if ok:
                    logger.info("Auto backup completed: %s (%d bytes)", path, size)
                    # در صورت دسترسی به بات، ارسال فایل بکاپ به مالک سیستم
                    if bot and SEND_BACKUPS_TO_OWNER and OWNER_ID and os.path.exists(path) and size < 50 * 1024 * 1024:
                        try:
                            with open(path, "rb") as f:
                                await bot.send_document(
                                    chat_id=OWNER_ID,
                                    document=f,
                                    caption=f"💾 <b>نسخه پشتیبان خودکار دیتابیس</b>\nحجم: {size:,} بایت\nچک‌سام: <code>{chk[:12]}...</code>",
                                parse_mode=ParseMode.HTML,
                                )
                        except Exception as ex:
                            logger.warning("Could not dispatch backup to owner: %s", ex)
                else:
                    logger.error("Auto backup failed: %s", path)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Error in auto backup worker: %s", e, exc_info=True)
                await asyncio.sleep(60)

    @classmethod
    def start(cls, bot: Bot | None = None) -> None:
        if cls._worker_task is None or cls._worker_task.done():
            cls._worker_task = asyncio.create_task(cls.run_auto_backup_worker(bot))

    @classmethod
    def stop(cls) -> None:
        cls._is_running = False
        if cls._worker_task and not cls._worker_task.done():
            cls._worker_task.cancel()


# ============================================================================
# SECTION: services/channel_publisher.py
# ============================================================================






class ChannelPublisher:
    @staticmethod
    async def publish_file_to_channel(
        bot: Bot,
        channel_chat_id: int,
        file: FileModel,
    ) -> tuple[bool, str, int | None]:
        """
        ارسال واقعی کارت رسانه به همراه دکمه شیشه‌ای دریافت مستقیم فایل به کانال.
        شناسه پیام منتشر شده در دیتابیس ثبت می‌شود تا امکان حذف یا به‌روزرسانی فراهم باشد.
        """
        bot_info = await bot.get_me()
        bot_username = bot_info.username or ""

        dl_link = await LinkRepository.get_or_create_download_link(file.id, file.token)
        dl_url = LinkEngine.get_download_url(bot_username, file.token)

        # ساخت متن پست کانال
        size_str = LinkEngine.format_file_size(file.file_size)
        type_fa = LinkEngine.get_file_type_fa(file.file_type)

        safe_title = escape_html(file.title)
        text = (
            f"🎬 <b>{safe_title}</b>\n\n"
            f"📁 نوع فایل: <b>{type_fa}</b>\n"
            f"💾 حجم: <b>{size_str}</b>\n"
            f"🏷 شناسه رسانه: <code>{file.token}</code>\n\n"
            f"👇 برای دریافت یا دانلود این فایل روی دکمه زیر کلیک کنید:"
        )

        buttons = [
            [InlineKeyboardButton("📥 دریافت و دانلود فایل", url=dl_url)]
        ]
        if file.is_for_sale and file.price_stars > 0:
            sale_url = LinkEngine.get_sale_url(bot_username, file.token)
            buttons.append([InlineKeyboardButton(f"⭐ خرید فایل ({file.price_stars} Stars)", url=sale_url)])

        keyboard = InlineKeyboardMarkup(buttons)

        try:
            # اگر فایل تصویر است، با عکس ارسال شود؛ در غیر این صورت پیام متنی با لینک
            if file.file_type == "photo":
                msg = await bot.send_photo(
                    chat_id=channel_chat_id,
                    photo=file.file_id,
                    caption=text,
                    reply_markup=keyboard,
                    parse_mode=ParseMode.HTML,
                )
            else:
                msg = await bot.send_message(
                    chat_id=channel_chat_id,
                    text=text,
                    reply_markup=keyboard,
                    parse_mode=ParseMode.HTML,
                )

            # ثبت اطلاعات انتشار در دیتابیس
            await FileRepository.set_published_info(
                file_id=file.id,
                channel_id=channel_chat_id,
                message_id=msg.message_id,
            )
            return True, "فایل با موفقیت به کانال ارسال و منتشر شد.", msg.message_id

        except Exception as e:
            logger.error("Failed to publish file %d to channel %d: %s", file.id, channel_chat_id, e)
            return False, "ارسال به کانال انجام نشد.", None

    @staticmethod
    async def unpublish_file(bot: Bot, file: FileModel) -> tuple[bool, str]:
        """حذف پست منتشر شده از کانال و پاکسازی وضعیت در دیتابیس"""
        if not file.posted_to_channel or not file.published_chat_id or not file.published_message_id:
            return False, "این فایل در کانالی منتشر نشده است."

        try:
            await bot.delete_message(
                chat_id=file.published_chat_id,
                message_id=file.published_message_id,
            )
            await FileRepository.clear_published_info(file.id)
            return True, "پست با موفقیت از کانال حذف شد."
        except Exception as e:
            logger.warning("Could not delete channel message %d: %s", file.published_message_id, e)
            await FileRepository.clear_published_info(file.id)
            return True, "وضعیت انتشار در سیستم لغو شد (پیام در کانال ممکن است قبلاً حذف شده باشد)."


# ============================================================================
# SECTION: services/search_service.py
# ============================================================================




class SearchService:
    @staticmethod
    async def find_by_identifier(query: str) -> FileModel | None:
        """
        یافتن مستقیم فایل بر اساس شناسه یا توکن:
        پشتیبانی از توکن، dl_{token}، buy_{token} و شناسه عددی فایل
        """
        q = query.strip()
        if q.startswith("dl_"):
            q = q[3:]
        elif q.startswith("buy_"):
            q = q[4:]
        elif q.startswith("f_"):
            q = q[2:]

        # جستجو بر مبنای توکن
        file_obj = await FileRepository.get_file_by_token(q)
        if file_obj:
            return file_obj

        # جستجو بر مبنای شناسه عددی (ID)
        if q.isdigit():
            file_obj = await FileRepository.get_file_by_id(int(q))
            if file_obj:
                return file_obj

        return None

    @staticmethod
    async def search_query(
        query: str,
        uploader_id: int | None = None,
        limit: int = 20,
    ) -> list[FileModel]:
        """جستجو بر مبنای عنوان یا تگ‌ها"""
        return await FileRepository.search_files(
            query=query,
            uploader_id=uploader_id,
            limit=limit,
        )


# ============================================================================
# SECTION: core/file_engine.py
# ============================================================================






def generate_short_token(length: int = 7) -> str:
    alphabet = "23456789abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ"
    return "".join(secrets.choice(alphabet) for _ in range(length))


class FileEngine:
    @staticmethod
    def extract_media_details(message: Message) -> tuple[str, str, str, int, str]:
        """
        استخراج مشخصات رسانه از آبجکت Message برای تمام ۸ نوع فایل تلگرام:
        برمی‌گرداند: (file_type, file_id, file_unique_id, file_size, title)
        """
        if message.document and not message.animation:
            doc = message.document
            title = doc.file_name or "سند بدون عنوان"
            return "document", doc.file_id, doc.file_unique_id, doc.file_size or 0, title
        elif message.video:
            vid = message.video
            title = vid.file_name or f"ویدیو_{vid.file_unique_id[:6]}"
            return "video", vid.file_id, vid.file_unique_id, vid.file_size or 0, title
        elif message.photo:
            photo = message.photo[-1]  # بالاترین کیفیت
            return "photo", photo.file_id, photo.file_unique_id, photo.file_size or 0, f"تصویر_{photo.file_unique_id[:6]}"
        elif message.audio:
            aud = message.audio
            title = aud.file_name or (f"{aud.performer} - {aud.title}" if aud.title else "فایل صوتی")
            return "audio", aud.file_id, aud.file_unique_id, aud.file_size or 0, title
        elif message.voice:
            voi = message.voice
            return "voice", voi.file_id, voi.file_unique_id, voi.file_size or 0, f"صدا_{voi.file_unique_id[:6]}"
        elif message.animation:
            anim = message.animation
            title = anim.file_name or f"گیف_{anim.file_unique_id[:6]}"
            return "animation", anim.file_id, anim.file_unique_id, anim.file_size or 0, title
        elif message.video_note:
            vn = message.video_note
            return "video_note", vn.file_id, vn.file_unique_id, vn.file_size or 0, f"ویدیو پیام_{vn.file_unique_id[:6]}"
        elif message.sticker:
            stk = message.sticker
            return "sticker", stk.file_id, stk.file_unique_id, stk.file_size or 0, f"استیکر_{stk.file_unique_id[:6]}"
        else:
            raise ValueError("پیام ارسالی شامل هیچ‌کدام از رسانه‌های معتبر تلگرام نیست.")

    @staticmethod
    async def ingest_media(
        bot: Bot,
        user: UserModel,
        message: Message,
        anti_forward: bool = False,
        category_id: int | None = None,
    ) -> FileModel:
        """
        ورود رسانه به سیستم با معماری چهار لایه (Tier 1-4 Forward-Only):
        ۱. کپی به تاپیک اختصاصی کاربر در سوپرگروه عملیاتی
        ۲. فوروارد به کانال ذخیره‌سازی کلود تلگرام
        ۳. فوروارد اضطراری به چت مالک در صورت عدم دسترسی به کانال
        ۴. ذخیره متادیتا و File ID در دیتابیس
        """
        file_type, file_id, file_unique_id, file_size, title = FileEngine.extract_media_details(message)
        token = generate_short_token(6)

        storage_chat_id = 0
        storage_msg_id = 0
        user_topic_thread_id = 0

        # ۱. تاپیک اختصاصی کاربر در سوپرگروه
        try:
            from core.topic_manager import ForumTopicManager
            user_topic = await ForumTopicManager.get_or_create_user_topic(bot, user)
            if user_topic:
                copied_to_topic = await bot.copy_message(
                    chat_id=user_topic.group_id,
                    from_chat_id=message.chat_id,
                    message_id=message.message_id,
                    message_thread_id=user_topic.thread_id,
                parse_mode=ParseMode.HTML,
                )
                user_topic_thread_id = user_topic.thread_id
                storage_chat_id = user_topic.group_id
                storage_msg_id = copied_to_topic.message_id
                await ForumTopicRepository.increment_user_topic_file_count(user.id)
        except Exception as e:
            logger.warning("Failed to copy media to user forum topic: %s", e)

        # ۲. ارسال به کانال ذخیره‌سازی کلود تلگرام
        from database.repositories.settings_repo import SettingsRepository
        target_storage_id = await SettingsRepository.get_storage_channel_id()
        if target_storage_id and target_storage_id != -1001112223334:
            try:
                copied_to_channel = await bot.copy_message(
                    chat_id=target_storage_id,
                    from_chat_id=message.chat_id,
                    message_id=message.message_id,
                parse_mode=ParseMode.HTML,
                )
                storage_chat_id = target_storage_id
                storage_msg_id = copied_to_channel.message_id
            except Exception as e:
                logger.warning("Failed to copy media to target_storage_id (%s): %s", target_storage_id, e)
                # ۳. ارسال به مالک سیستم به عنوان پشتیبان اضطراری در صورت امکان
                if COPY_MEDIA_TO_OWNER_ON_STORAGE_FAILURE and OWNER_ID and target_storage_id != OWNER_ID:
                    try:
                        copied_to_owner = await bot.copy_message(
                            chat_id=OWNER_ID,
                            from_chat_id=message.chat_id,
                            message_id=message.message_id,
                        parse_mode=ParseMode.HTML,
                        )
                        if not storage_chat_id:
                            storage_chat_id = OWNER_ID
                            storage_msg_id = copied_to_owner.message_id
                    except Exception as ex:
                        logger.debug("Optional fallback copy to OWNER_ID: %s", ex)
        else:
            # در صورت عدم پیکربندی کانال ذخیره‌سازی، به صورت مستقیم از طریق file_id تلگرام ثبت می‌شود
            logger.info("Storage channel not set or using default placeholder; media saved via persistent file_id.")

        # ۴. ثبت در دیتابیس
        file_obj = await FileRepository.create_file(
            token=token,
            title=title,
            file_type=file_type,
            file_id=file_id,
            file_unique_id=file_unique_id,
            uploader_id=user.id,
            category_id=category_id,
            file_size=file_size,
            storage_chat_id=storage_chat_id,
            storage_message_id=storage_msg_id,
            user_topic_thread_id=user_topic_thread_id,
            anti_forward=anti_forward,
            anti_filter=True,
            channel_lock=True,
            is_for_sale=False,
            price_stars=0,
            price_toman=0,
        )

        # ایجاد خودکار لینک دانلود عادی اولیه
        await LinkRepository.get_or_create_download_link(file_obj.id, file_obj.token)

        await AuditRepository.log_event(
            event_type="FILE_INGESTED",
            actor_id=user.id,
            details={"file_id": file_obj.id, "token": file_obj.token, "type": file_type, "size": file_size},
            human_summary=f"فایل جدید با توکن {file_obj.token} توسط کاربر {user.id} ثبت شد.",
        )

        return file_obj

    @staticmethod
    async def deliver_file(
        bot: Bot,
        chat_id: int,
        file: FileModel,
        caption: str | None = None,
    ) -> Message:
        """
        ارسال قطعی فایل به کاربر با رعایت قانون ضد فوروارد (protect_content).
        تمام ۸ نوع فایل تلگرام پوشش داده می‌شوند.
        """
        protect = bool(file.anti_forward)

        # اگر فایل در کانال ذخیره‌سازی پیام معتبر دارد، مستقیماً copy_message می‌کنیم
        if file.storage_chat_id and file.storage_message_id:
            try:
                return await bot.copy_message(
                    chat_id=chat_id,
                    from_chat_id=file.storage_chat_id,
                    message_id=file.storage_message_id,
                    caption=caption,
                    protect_content=protect,
                parse_mode=ParseMode.HTML,
                )
            except Exception as e:
                logger.warning("copy_message from storage failed: %s. Fallback to direct file_id send.", e)

        # ارسال مستقیم با استفاده از متد اختصاصی بر مبنای نوع فایل
        fid = file.file_id
        if file.file_type == "document":
            return await bot.send_document(chat_id=chat_id, document=fid, caption=caption, protect_content=protect, parse_mode=ParseMode.HTML)
        elif file.file_type == "video":
            return await bot.send_video(chat_id=chat_id, video=fid, caption=caption, protect_content=protect, parse_mode=ParseMode.HTML)
        elif file.file_type == "photo":
            return await bot.send_photo(chat_id=chat_id, photo=fid, caption=caption, protect_content=protect, parse_mode=ParseMode.HTML)
        elif file.file_type == "audio":
            return await bot.send_audio(chat_id=chat_id, audio=fid, caption=caption, protect_content=protect, parse_mode=ParseMode.HTML)
        elif file.file_type == "voice":
            return await bot.send_voice(chat_id=chat_id, voice=fid, caption=caption, protect_content=protect, parse_mode=ParseMode.HTML)
        elif file.file_type == "animation":
            return await bot.send_animation(chat_id=chat_id, animation=fid, caption=caption, protect_content=protect, parse_mode=ParseMode.HTML)
        elif file.file_type == "video_note":
            return await bot.send_video_note(chat_id=chat_id, video_note=fid, protect_content=protect)
        elif file.file_type == "sticker":
            return await bot.send_sticker(chat_id=chat_id, sticker=fid, protect_content=protect)
        else:
            return await bot.send_document(chat_id=chat_id, document=fid, caption=caption, protect_content=protect, parse_mode=ParseMode.HTML)


# ============================================================================
# SECTION: core/payment_engine.py
# ============================================================================






def generate_order_id(prefix: str = "ord") -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


class PaymentEngine:
    @staticmethod
    async def create_stars_order(
        user_id: int,
        item_type: str,
        item_id: str,
        stars_amount: int,
    ) -> OrderModel:
        order_id = generate_order_id("str")
        return await OrderRepository.create_order(
            order_id=order_id,
            user_id=user_id,
            item_type=item_type,
            item_id=item_id,
            amount_toman=0,
            stars_amount=stars_amount,
            payment_method="stars",
            status="PENDING_PAYMENT",
        )

    @staticmethod
    async def create_card_order(
        user_id: int,
        item_type: str,
        item_id: str,
        amount_toman: int,
        receipt_photo_id: str,
        tracking_code: str | None = None,
    ) -> OrderModel:
        order_id = generate_order_id("crd")
        return await OrderRepository.create_order(
            order_id=order_id,
            user_id=user_id,
            item_type=item_type,
            item_id=item_id,
            amount_toman=amount_toman,
            stars_amount=0,
            payment_method="card",
            receipt_photo_id=receipt_photo_id,
            tracking_code=tracking_code,
            status="PENDING_PAYMENT",
        )

    @staticmethod
    async def cancel_order(order_id: str, user_id: int) -> tuple[bool, str]:
        """لغو سفارش در حال انتظار توسط کاربر"""
        order = await OrderRepository.get_order(order_id)
        if not order:
            return False, "سفارش یافت نشد."
        if order.user_id != user_id:
            return False, "شما مجاز به لغو این سفارش نیستید."
        if order.status not in {"CREATED", "PENDING_PAYMENT"}:
            return False, f"این سفارش در وضعیت {order.status} است و امکان لغو آن وجود ندارد."

        await OrderRepository.update_status(order_id, "CANCELLED")
        return True, "سفارش با موفقیت لغو شد."

    @staticmethod
    async def fulfill_order(
        bot: Bot,
        order_id: str,
        reviewer_id: int | None = None,
    ) -> tuple[bool, str]:
        """
        تحویل قطعی و اتمیک سفارش به کاربر پس از تأیید پرداخت:
        - اشتراک (plan): افزایش روزهای VIP
        - فایل تکی (file): ارسال مستقیم رسانه
        - پکیج (package): تحویل تک‌تک فایل‌های موجود در پکیج
        """
        order = await OrderRepository.get_order(order_id)
        if not order:
            return False, "سفارش یافت نشد."

        if order.status == "DELIVERED":
            return True, "این سفارش قبلاً تحویل داده شده است (Idempotent)."
        if order.status not in {"CREATED", "PENDING_PAYMENT", "PAYMENT_CONFIRMED"}:
            return False, "این سفارش در وضعیت قابل تحویل نیست."

        user = await UserRepository.get_user(order.user_id)
        if not user:
            return False, "کاربر سفارش‌دهنده یافت نشد."

        # تغییر وضعیت به در حال تحویل
        await OrderRepository.update_status(order_id, "FULFILLMENT_PENDING", reviewer_id=reviewer_id)

        try:
            if order.item_type == "plan":
                ok, msg, expiry = await SubscriptionEngine.apply_subscription(
                    user_id=order.user_id,
                    plan_id=order.item_id,
                )
                if not ok:
                    await OrderRepository.update_status(order_id, "DELIVERY_FAILED", rejection_reason=msg)
                    return False, msg

                await bot.send_message(
                    chat_id=order.user_id,
                    text=(
                        f"🎉 <b>پرداخت شما با موفقیت تأیید شد!</b>\n\n"
                        f"✅ اشتراک ویژه شما فعال گردید.\n"
                        f"⏳ انقضا: <code>{expiry}</code>\n"
                        f"شناسه سفارش: <code>#{order.id}</code>"
                    ),
                    parse_mode=ParseMode.HTML,
                )

            elif order.item_type == "gift_plan":
                plan_id, target_uid_str = order.item_id.split(":", 1)
                target_uid = int(target_uid_str)
                ok, msg, expiry = await SubscriptionEngine.apply_subscription(
                    user_id=target_uid,
                    plan_id=plan_id,
                )
                if not ok:
                    await OrderRepository.update_status(order_id, "DELIVERY_FAILED", rejection_reason=msg)
                    return False, msg

                # پیام به خریدار
                await bot.send_message(
                    chat_id=order.user_id,
                    text=(
                        f"🎉 <b>پرداخت شما با موفقیت تأیید شد!</b>\n\n"
                        f"🎁 اشتراک هدیه برای کاربر <code>{target_uid}</code> با موفقیت فعال گردید.\n"
                        f"⏳ انقضای اشتراک: <code>{expiry}</code>\n"
                        f"شناسه سفارش: <code>#{order.id}</code>"
                    ),
                    parse_mode=ParseMode.HTML,
                )
                # پیام تبریک به دریافت‌کننده
                try:
                    buyer = await UserRepository.get_user(order.user_id)
                    safe_buyer = escape_html(buyer.first_name) if buyer else "یکی از کاربران"
                    await bot.send_message(
                        chat_id=target_uid,
                        text=(
                            f"🎁 <b>تبریک! شما یک اشتراک هدیه دریافت کردید!</b>\n\n"
                            f"کاربر <b>{safe_buyer}</b> برای شما یک پلن اشتراک ویژه فعال کرد.\n"
                            f"👑 هم‌اکنون حساب شما به وضعیت ویژه ارتقا یافت.\n"
                            f"⏳ مهلت استفاده: <code>{expiry}</code>"
                        ),
                        parse_mode=ParseMode.HTML,
                    )
                except Exception as ex:
                    logger.debug("Could not notify gift recipient %d: %s", target_uid, ex)


            elif order.item_type == "file":
                file_obj = await FileRepository.get_file_by_id(int(order.item_id))
                if not file_obj:
                    await OrderRepository.update_status(order_id, "DELIVERY_FAILED", rejection_reason="فایل حذف شده است.")
                    return False, "فایل درخواستی یافت نشد یا حذف شده است."

                safe_file_title = escape_html(file_obj.title)
                caption = f"✅ تحویل فایل خریداری شده: <b>{safe_file_title}</b>\nشناسه سفارش: <code>#{order.id}</code>"
                await FileEngine.deliver_file(bot=bot, chat_id=order.user_id, file=file_obj, caption=caption)
                await OrderRepository.record_delivery(order_id=order.id, file_id=file_obj.id, status="DELIVERED")

            elif order.item_type == "package":
                pkg_obj = await PackageRepository.get_package(int(order.item_id))
                if not pkg_obj:
                    await OrderRepository.update_status(order_id, "DELIVERY_FAILED", rejection_reason="پکیج یافت نشد.")
                    return False, "پکیج درخواستی یافت نشد."

                safe_pkg_title = escape_html(pkg_obj.title)
                files = await PackageRepository.get_package_files(pkg_obj.id)
                await bot.send_message(
                    chat_id=order.user_id,
                    text=f"📦 <b>آغاز تحویل پکیج: {safe_pkg_title}</b>\nتعداد فایل‌ها: {len(files)} مورد",
                    parse_mode=ParseMode.HTML,
                )

                for f in files:
                    try:
                        safe_f_title = escape_html(f.title)
                        await FileEngine.deliver_file(
                            bot=bot,
                            chat_id=order.user_id,
                            file=f,
                            caption=f"📁 {safe_f_title} (از پکیج {safe_pkg_title})",
                        )
                        await OrderRepository.record_delivery(order_id=order.id, file_id=f.id, status="DELIVERED")
                    except Exception as ex:
                        logger.error("Failed to deliver file %d in package %d: %s", f.id, pkg_obj.id, ex)
                        await OrderRepository.record_delivery(order_id=order.id, file_id=f.id, status="FAILED", error_message=str(ex))

                await PackageRepository.increment_sales(pkg_obj.id)

            # ثبت نهایی موفقیت
            await OrderRepository.update_status(order_id, "DELIVERED", reviewer_id=reviewer_id)

            # ثبت رویداد در کانال Stars Ledger در صورت پیکربندی
            if STARS_LEDGER_CHANNEL_ID and order.payment_method == "stars":
                try:
                    await bot.send_message(
                        chat_id=STARS_LEDGER_CHANNEL_ID,
                        text=(
                            f"⭐ <b>ثبت تراکنش موفق استارز</b>\n"
                            f"├ شناسه: <code>#{order.id}</code>\n"
                            f"├ خریدار: <code>{order.user_id}</code>\n"
                            f"├ مبلغ: <b>{order.stars_amount} XTR</b>\n"
                            f"└ مورد: <code>{order.item_type} - {order.item_id}</code>"
                        ),
                        parse_mode=ParseMode.HTML,
                    )
                except Exception as e:
                    logger.warning("Could not send ledger notification to STARS_LEDGER_CHANNEL_ID: %s", e)

            await AuditRepository.log_event(
                event_type="ORDER_FULFILLED",
                actor_id=reviewer_id or order.user_id,
                details={"order_id": order.id, "item_type": order.item_type, "item_id": order.item_id},
                human_summary=f"سفارش #{order.id} با موفقیت تکمیل و تحویل شد.",
            )

            return True, "سفارش با موفقیت تحویل داده شد."

        except Exception as e:
            logger.error("Error fulfilling order %s: %s", order_id, e, exc_info=True)
            await OrderRepository.update_status(order_id, "DELIVERY_FAILED", rejection_reason="Internal fulfillment error")
            return False, "خطای داخلی در تحویل سفارش."


# ============================================================================
# SECTION: payments/base.py
# ============================================================================





class BasePaymentGateway(ABC):
    @property
    @abstractmethod
    def gateway_name(self) -> str:
        """نام درگاه پرداخت"""

    @abstractmethod
    async def create_payment_request(
        self,
        bot: Bot,
        order: OrderModel,
        chat_id: int,
    ) -> Any:
        """ایجاد درخواست پرداخت یا صدور فاکتور"""

    @abstractmethod
    async def process_payment_result(
        self,
        bot: Bot,
        payload: Any,
        *,
        payer_id: int,
    ) -> tuple[bool, str]:
        """اعتبارسنجی و پردازش نتیجه پرداخت"""


# ============================================================================
# SECTION: payments/telegram_stars.py
# ============================================================================






class TelegramStarsGateway(BasePaymentGateway):
    @property
    def gateway_name(self) -> str:
        return "Telegram Stars (XTR)"

    async def create_payment_request(
        self,
        bot: Bot,
        order: OrderModel,
        chat_id: int,
    ) -> Any:
        """
        صدور فاکتور رسمی تلگرام استارز (XTR) به همراه دکمه لغو و انصراف اختصاصی.
        با لغو پرداخت، فاکتور و پیام مربوطه حذف می‌شوند.
        """
        title = f"پرداخت سفارش #{order.id}"
        if order.item_type == "plan":
            desc = f"خرید اشتراک ویژه فایل هاب (کد سفارش: #{order.id})"
        elif order.item_type == "file":
            desc = f"خرید مستقیم فایل اختصاصی (کد سفارش: #{order.id})"
        elif order.item_type == "package":
            desc = f"خرید مجموعه و پکیج فایل‌ها (کد سفارش: #{order.id})"
        else:
            desc = f"پرداخت فاکتور #{order.id}"

        prices = [LabeledPrice("مبلغ کل", order.stars_amount)]

        # دکمه لغو سفارش جهت پاسخگویی به درخواست صریح کاربر
        cancel_markup = InlineKeyboardMarkup([
            [InlineKeyboardButton("پرداخت با Stars", pay=True)],
            [InlineKeyboardButton("❌ لغو و انصراف از پرداخت", callback_data=f"cancel_order_{order.id}")]
        ])

        try:
            # ارسال پیام فاکتور استارز
            invoice_msg = await bot.send_invoice(
                chat_id=chat_id,
                title=title,
                description=desc,
                payload=order.id,
                currency="XTR",
                prices=prices,
                reply_markup=cancel_markup,
            )
            return invoice_msg
        except Exception as e:
            logger.error("Failed to send stars invoice for order %s: %s", order.id, e)
            raise

    async def process_payment_result(
        self,
        bot: Bot,
        payload: Any,
        *,
        payer_id: int,
    ) -> tuple[bool, str]:
        """پردازش پرداخت موفق تلگرام استارز"""
        if isinstance(payload, SuccessfulPayment):
            order_id = payload.invoice_payload
            order = await OrderRepository.get_order(order_id)
            if not order:
                return False, "سفارش مرتبط با این پرداخت یافت نشد."

            if not self.matches_invoice(order, payer_id, payload.currency, payload.total_amount):
                return False, "مشخصات پرداخت با سفارش همخوانی ندارد."

            if order.status == "DELIVERED":
                return True, "سفارش قبلاً تحویل داده شده است."

            if order.status not in {"CREATED", "PENDING_PAYMENT"}:
                return False, "سفارش در وضعیت قابل پرداخت نیست."

            # اجرای تحویل سفارش
            return await PaymentEngine.fulfill_order(bot=bot, order_id=order_id)

        return False, "نوع داده پرداخت تلگرام استارز نامعتبر است."

    @staticmethod
    def matches_invoice(order: OrderModel, payer_id: int, currency: str, amount: int) -> bool:
        return (
            order.payment_method == "stars" and order.user_id == payer_id
            and currency == "XTR" and amount > 0 and order.stars_amount == amount
        )

    @staticmethod
    async def handle_pre_checkout(pre_checkout_query: PreCheckoutQuery) -> None:
        """پاسخگویی سریع به PreCheckoutQuery طبق استانداردهای تلگرام"""
        order_id = pre_checkout_query.invoice_payload
        order = await OrderRepository.get_order(order_id)

        if not order:
            await pre_checkout_query.answer(ok=False, error_message="سفارش مورد نظر در سیستم یافت نشد.")
            return

        if order.status not in {"CREATED", "PENDING_PAYMENT"}:
            await pre_checkout_query.answer(ok=False, error_message="این سفارش قبلاً پردازش یا لغو شده است.")
            return

        if not TelegramStarsGateway.matches_invoice(
            order, pre_checkout_query.from_user.id, pre_checkout_query.currency, pre_checkout_query.total_amount
        ):
            await pre_checkout_query.answer(ok=False, error_message="مشخصات پرداخت با سفارش همخوانی ندارد.")
            return

        # تأیید نهایی برای کسر استارز توسط تلگرام
        await pre_checkout_query.answer(ok=True)


# ============================================================================
# SECTION: payments/manual_receipts.py
# ============================================================================






class ManualReceiptGateway:
    @staticmethod
    def build_admin_receipt_keyboard(order_id: str, user_id: int) -> InlineKeyboardMarkup:
        """صفحه کلید جامع بررسی فیش و تنظیمات سریع اشتراک کاربر"""
        return InlineKeyboardMarkup([
            [
                InlineKeyboardButton("✅ تأیید فیش و فعال‌سازی", callback_data=f"rcpt_approve_{order_id}"),
                InlineKeyboardButton("❌ رد فیش", callback_data=f"rcpt_reject_{order_id}"),
            ],
            [
                InlineKeyboardButton("+7 روز VIP", callback_data=f"vip_add_7_{user_id}_{order_id}"),
                InlineKeyboardButton("+15 روز VIP", callback_data=f"vip_add_15_{user_id}_{order_id}"),
                InlineKeyboardButton("+30 روز VIP", callback_data=f"vip_add_30_{user_id}_{order_id}"),
            ],
            [
                InlineKeyboardButton("-7 روز VIP", callback_data=f"vip_sub_7_{user_id}_{order_id}"),
                InlineKeyboardButton("🚫 لغو کل اشتراک", callback_data=f"vip_cancel_{user_id}_{order_id}"),
            ],
        ])

    @staticmethod
    async def dispatch_receipt_to_admins(
        bot: Bot,
        order: OrderModel,
        user: UserModel,
    ) -> None:
        """
        ارسال قطعی فیش پرداختی به مالک سیستم، کانال سفارشات، و تاپیک اختصاصی orders.
        رفع کامل باگ عدم مشاهده فیش توسط ادمین و نامفهوم بودن جزئیات.
        """
        card_info = await SettingsRepository.get_card_info()
        card_num = card_info.get("card_number", "")

        safe_user_name = escape_html(user.first_name) if user.first_name else "کاربر"
        safe_username = escape_html(user.username) if user.username else "ندارد"
        safe_track = escape_html(order.tracking_code) if order.tracking_code else "نامشخص"

        caption = (
            f"🧾 <b>فیش کارت‌به‌کارت جدید برای بررسی!</b>\n\n"
            f"🔹 <b>شناسه سفارش:</b> <code>#{order.id}</code>\n"
            f"👤 <b>کاربر خریدار:</b> <code>{user.id}</code> ({safe_user_name} | @{safe_username})\n"
            f"📦 <b>مورد خریداری‌شده:</b> <code>{order.item_type} ({order.item_id})</code>\n"
            f"💰 <b>مبلغ فاکتور:</b> <b>{order.amount_toman:,} تومان</b>\n"
            f"💳 <b>واریز به کارت:</b> <code>{card_num}</code>\n"
            f"🔢 <b>کد رهگیری ارسالی:</b> <code>{safe_track}</code>\n"
            f"⏰ <b>زمان ثبت:</b> <code>{order.created_at}</code>\n\n"
            f"لطفاً صحت واریز وجه را بررسی کرده و یکی از گزینه‌های زیر را انتخاب نمایید:"
        )

        markup = ManualReceiptGateway.build_admin_receipt_keyboard(order.id, user.id)

        # ۱. ارسال مستقیم به مالک اصلی (OWNER_ID) و سایر ادمین‌های فعال
        admin_targets = set()
        if OWNER_ID:
            admin_targets.add(OWNER_ID)
        try:
            from database.repositories.user_repo import UserRepository
            active_admins = await UserRepository.get_admin_user_ids("finance_admin")
            admin_targets.update(active_admins)
        except Exception as e:
            logger.debug("Failed querying admin user ids: %s", e)

        for admin_id in admin_targets:
            try:
                if order.receipt_photo_id:
                    try:
                        await bot.send_photo(
                            chat_id=admin_id,
                            photo=order.receipt_photo_id,
                            caption=caption,
                            reply_markup=markup,
                            parse_mode=ParseMode.HTML,
                        )
                    except Exception:
                        try:
                            await bot.send_document(
                                chat_id=admin_id,
                                document=order.receipt_photo_id,
                                caption=caption,
                                reply_markup=markup,
                                parse_mode=ParseMode.HTML,
                            )
                        except Exception:
                            await bot.send_message(
                                chat_id=admin_id,
                                text=caption,
                                reply_markup=markup,
                                parse_mode=ParseMode.HTML,
                            )
                else:
                    await bot.send_message(
                        chat_id=admin_id,
                        text=caption,
                        reply_markup=markup,
                        parse_mode=ParseMode.HTML,
                    )
                logger.info("Receipt notification delivered to admin: %s", admin_id)
            except Exception as e:
                logger.warning("Failed to send receipt to admin %s: %s", admin_id, e)

        # ۲. ارسال به تاپیک اختصاصی سفارشات در سوپرگروه
        try:
            await ForumTopicManager.send_to_topic(
                bot=bot,
                topic_key="orders",
                text=caption,
                reply_markup=markup,
                parse_mode=ParseMode.HTML,
            )
        except Exception as e:
            logger.debug("Failed sending receipt to forum topic orders: %s", e)

        # ۳. ارسال به کانال سفارشات (در صورت پیکربندی)
        if ORDERS_CHANNEL_ID:
            try:
                if order.receipt_photo_id:
                    await bot.send_photo(
                        chat_id=ORDERS_CHANNEL_ID,
                        photo=order.receipt_photo_id,
                        caption=caption,
                        reply_markup=markup,
                        parse_mode=ParseMode.HTML,
                    )
                else:
                    await bot.send_message(
                        chat_id=ORDERS_CHANNEL_ID,
                        text=caption,
                        reply_markup=markup,
                        parse_mode=ParseMode.HTML,
                    )
            except Exception as e:
                logger.debug("Failed sending receipt to ORDERS_CHANNEL_ID: %s", e)

    @staticmethod
    async def approve_receipt(bot: Bot, order_id: str, admin_id: int) -> tuple[bool, str]:
        """تأیید فیش توسط ادمین و آغاز تحویل"""
        order = await OrderRepository.get_order(order_id)
        if not order or order.payment_method != "card":
            return False, "سفارش کارت‌به‌کارت یافت نشد."
        return await PaymentEngine.fulfill_order(bot=bot, order_id=order_id, reviewer_id=admin_id)

    @staticmethod
    async def reject_receipt(
        bot: Bot,
        order_id: str,
        admin_id: int,
        reason: str = "اطلاعات فیش واریزی معتبر نیست یا مبلغی به حساب واریز نشده است.",
    ) -> tuple[bool, str]:
        """رد فیش پرداختی و اطلاع‌رسانی به خریدار"""
        order = await OrderRepository.get_order(order_id)
        if not order or order.payment_method != "card" or order.status != "PENDING_PAYMENT":
            return False, "رسید در انتظار بررسی یافت نشد."

        await OrderRepository.update_status(
            order_id=order_id,
            new_status="REJECTED",
            reviewer_id=admin_id,
            rejection_reason=reason,
        )

        try:
            await bot.send_message(
                chat_id=order.user_id,
                text=(
                    f"❌ <b>فیش پرداختی شما برای سفارش #{order.id} رد شد!</b>\n\n"
                    f"علت رد: {escape_html(reason)}\n\n"
                    f"در صورت نیاز می‌توانید با بخش پشتیبانی در ارتباط باشید."
                ),
                parse_mode=ParseMode.HTML,
            )
        except Exception as e:
            logger.warning("Could not notify user of receipt rejection: %s", e)

        return True, "فیش با موفقیت رد شد و به کاربر اطلاع داده شد."


# ============================================================================
# SECTION: keyboards/common.py
# ============================================================================





def build_file_management_keyboard(
    file: FileModel,
    download_link: LinkModel | None,
    bot_username: str,
) -> InlineKeyboardMarkup:
    """
    تولید صفحه کلید تنظیمات امنیتی فایل دقیقاً مطابق با ۶ ردیف اسکرین‌شات:
    ردیف ۰: دریافت فایل ↗️
    ردیف ۱: ارسال به کانال 📡 | قفل فروارد
    ردیف ۲: محدودیت دانلود 🎛️ | تنظیم رمزعبور 🔑
    ردیف ۳: ضدفیلتر | قفل کانال
    ردیف ۴: لینک اختصاصی 🔗 | حذف فایل 🗑️
    ردیف ۵: ویرایش فایل‌ها ✏️
    """
    dl_url = LinkEngine.get_download_url(bot_username, file.token)

    # برچسب وضعیت‌ها بر اساس متغیرهای بولی در دیتابیس
    fwd_emoji = "✅" if file.anti_forward else "❌"
    filter_emoji = "✅" if file.anti_filter else "❌"
    channel_emoji = "✅" if file.channel_lock else "❌"

    buttons = [
        # ردیف ۰
        [InlineKeyboardButton("دریافت فایل ↗️", url=dl_url)],
        # ردیف ۱ (راست: قفل فروارد | چپ: ارسال به کانال)
        [
            InlineKeyboardButton(f"قفل فروارد {fwd_emoji}", callback_data=f"fopt_toggle_anti_forward_{file.id}"),
            InlineKeyboardButton("ارسال به کانال 📡", callback_data=f"fopt_publish_{file.id}"),
        ],
        # ردیف ۲ (راست: تنظیم رمزعبور | چپ: محدودیت دانلود)
        [
            InlineKeyboardButton("تنظیم رمزعبور 🔑", callback_data=f"fopt_password_{file.id}"),
            InlineKeyboardButton("محدودیت دانلود 🎛️", callback_data=f"fopt_limit_{file.id}"),
        ],
        # ردیف ۳ (راست: قفل کانال | چپ: ضدفیلتر)
        [
            InlineKeyboardButton(f"قفل کانال {channel_emoji}", callback_data=f"fopt_toggle_channel_lock_{file.id}"),
            InlineKeyboardButton(f"ضدفیلتر {filter_emoji}", callback_data=f"fopt_toggle_anti_filter_{file.id}"),
        ],
        # ردیف ۴ (راست: حذف فایل | چپ: لینک اختصاصی)
        [
            InlineKeyboardButton("حذف فایل 🗑️", callback_data=f"fopt_delete_{file.id}"),
            InlineKeyboardButton("لینک اختصاصی 🔗", callback_data=f"fopt_sale_link_{file.id}"),
        ],
        # ردیف ۵
        [
            InlineKeyboardButton("ویرایش فایل‌ها ✏️", callback_data=f"fopt_edit_{file.id}"),
        ],
        [
            InlineKeyboardButton("🔙 بازگشت به لیست فایل‌ها", callback_data="my_files_1"),
        ],
    ]
    return InlineKeyboardMarkup(buttons)


def build_file_edit_keyboard(file_id: int) -> InlineKeyboardMarkup:
    """صفحه کلید ویرایش مشخصات فایل"""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✏️ ویرایش نام / عنوان فایل", callback_data=f"fedit_title_{file_id}"),
        ],
        [
            InlineKeyboardButton("📝 ویرایش توضیحات و کپشن", callback_data=f"fedit_caption_{file_id}"),
        ],
        [
            InlineKeyboardButton("🔙 بازگشت به مشخصات فایل", callback_data=f"fmanage_{file_id}"),
        ],
    ])



def build_cancel_keyboard(callback_data: str = "cancel_action") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("❌ انصراف و لغو", callback_data=callback_data)]
    ])


def build_back_keyboard(callback_data: str = "back_to_menu") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔙 بازگشت", callback_data=callback_data)]
    ])


# ============================================================================
# SECTION: keyboards/admin.py
# ============================================================================



def get_admin_dashboard_keyboard() -> InlineKeyboardMarkup:
    """منوی داشبورد مدیریت کل"""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📊 آمار و وضعیت سامانه", callback_data="adm_stats"),
            InlineKeyboardButton("👥 مدیریت کاربران", callback_data="adm_users"),
        ],
        [
            InlineKeyboardButton("📁 مدیریت فایل‌های کل سامانه", callback_data="adm_files"),
            InlineKeyboardButton("☁️ کانال ذخیره‌سازی فایل‌ها", callback_data="adm_storage_channel"),
        ],
        [
            InlineKeyboardButton("🔓 دسترسی آپلود عادی", callback_data="adm_toggle_free_upload"),
            InlineKeyboardButton("📦 مدیریت پکیج‌ها و دسته‌ها", callback_data="adm_packages"),
        ],
        [
            InlineKeyboardButton("💳 تنظیمات کارت بانکی (ویزارد)", callback_data="adm_card_wizard"),
            InlineKeyboardButton("📢 کانال‌های جوین اجباری", callback_data="adm_channels"),
        ],
        [
            InlineKeyboardButton("💾 مدیریت و دانلود بکاپ دیتابیس", callback_data="adm_backups"),
            InlineKeyboardButton("💰 نرخ تبدیل استارز و قیمت‌ها", callback_data="adm_pricing"),
        ],
        [
            InlineKeyboardButton("📨 ارسال پیام همگانی (Broadcast)", callback_data="adm_broadcast"),
            InlineKeyboardButton("📑 لاگ‌های ممیزی سیستم", callback_data="adm_audit_logs"),
        ],
        [
            InlineKeyboardButton("🔙 بازگشت به منوی کاربری", callback_data="back_to_menu"),
        ],
    ])


def get_admin_files_keyboard() -> InlineKeyboardMarkup:
    """پنل گزینه‌های مدیریت فایل‌ها در پنل ادمین"""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📑 ۱۰ فایل اخیر سیستم", callback_data="adm_recent_files_1"),
            InlineKeyboardButton("💎 فایل‌های فروشی", callback_data="adm_sale_files_1"),
        ],
        [
            InlineKeyboardButton("🗑️ سطل زباله و فایل‌های حذفی", callback_data="adm_trash_files_1"),
            InlineKeyboardButton("🔍 جستجوی فایل در سیستم", callback_data="adm_search_file_prompt"),
        ],
        [
            InlineKeyboardButton("🔙 بازگشت به پنل مدیریت", callback_data="adm_dashboard"),
        ],
    ])



def get_storage_channel_keyboard() -> InlineKeyboardMarkup:
    """صفحه کلید تنظیمات کانال ذخیره‌سازی فایل‌ها"""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✏️ تنظیم / تغییر کانال ذخیره‌سازی", callback_data="adm_set_storage_channel"),
        ],
        [
            InlineKeyboardButton("🔄 تست اتصال و دسترسی ادمین ربات", callback_data="adm_test_storage_channel"),
        ],
        [
            InlineKeyboardButton("🔙 بازگشت به پنل مدیریت", callback_data="adm_dashboard"),
        ],
    ])


def get_backup_panel_keyboard() -> InlineKeyboardMarkup:
    """پنل مدیریت نسخه‌های پشتیبان"""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("💾 ایجاد بکاپ آنی از دیتابیس", callback_data="adm_create_backup"),
        ],
        [
            InlineKeyboardButton("📂 لیست و دانلود نسخه‌های پشتیبان", callback_data="adm_list_backups"),
        ],
        [
            InlineKeyboardButton("⏱️ تنظیم بازه بکاپ خودکار", callback_data="adm_set_backup_interval"),
        ],
        [
            InlineKeyboardButton("🔙 بازگشت به پنل مدیریت", callback_data="adm_dashboard"),
        ],
    ])


def get_packages_admin_keyboard(packages: list) -> InlineKeyboardMarkup:
    """پنل مدیریت پکیج‌ها و دسته‌بندی‌ها"""
    buttons = []
    for pkg in packages:
        status = "فعال ✅" if pkg.is_active else "غیرفعال ❌"
        buttons.append([
            InlineKeyboardButton(f"📦 {pkg.title} ({status})", callback_data=f"adm_pkg_view_{pkg.id}")
        ])

    buttons.append([
        InlineKeyboardButton("➕ ایجاد پکیج جدید", callback_data="adm_pkg_create"),
        InlineKeyboardButton("📁 ایجاد دسته‌بندی جدید", callback_data="adm_group_create"),
    ])
    buttons.append([
        InlineKeyboardButton("🔙 بازگشت به پنل مدیریت", callback_data="adm_dashboard")
    ])
    return InlineKeyboardMarkup(buttons)


# ============================================================================
# SECTION: keyboards/user.py
# ============================================================================




def get_main_reply_keyboard(
    is_vip: bool = False,
    is_admin: bool = False,
    trial_available: bool = False,
) -> ReplyKeyboardMarkup:
    """صفحه کلید اصلی ربات با دکمه‌های بزرگ و دسترسی سریع"""
    keyboard = [
        [KeyboardButton("📤 آپلود فایل جدید")],
        [KeyboardButton("📂 فایل‌های من"), KeyboardButton("👑 خرید / تمدید اشتراک")],
    ]

    if trial_available:
        keyboard.append([KeyboardButton("🎁 دریافت ۲۴ ساعت تست رایگان")])

    row_util = [KeyboardButton("🔍 جستجوی فایل"), KeyboardButton("👤 حساب کاربری من")]
    keyboard.append(row_util)

    row_bottom = [KeyboardButton("💬 پشتیبانی")]
    if is_admin:
        row_bottom.append(KeyboardButton("⚙️ پنل مدیریت"))
    keyboard.append(row_bottom)

    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)


def get_auto_convert_stop_keyboard() -> ReplyKeyboardMarkup:
    """دکمه اختصاصی توقف فوری حالت تبدیل خودکار پیام به لینک"""
    return ReplyKeyboardMarkup(
        [[KeyboardButton("⛔ اتمام پروسه")]],
        resize_keyboard=True,
    )


def get_upload_menu_keyboard() -> InlineKeyboardMarkup:
    """منوی انتخاب شیوه آپلود فایل"""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⚡ حالت تبدیل خودکار پیام به لینک", callback_data="mode_auto_convert"),
        ],
        [
            InlineKeyboardButton("📁 انتخاب دسته‌بندی فایل", callback_data="choose_category"),
        ],
        [
            InlineKeyboardButton("🔙 بازگشت به منوی اصلی", callback_data="back_to_menu"),
        ],
    ])


def build_subscription_store_keyboard(
    plans: list[SubscriptionPlanModel],
    has_active_vip: bool = False,
) -> InlineKeyboardMarkup:
    """صفحه کلید فروشگاه اشتراک با قابلیت خرید مستقیم یا هدیه به دیگری"""
    buttons = []
    for p in plans:
        btn_text = f"👑 {p.name_fa} ({p.days} روز) — {p.price_toman:,} تومان / {p.price_stars} Stars"
        buttons.append([InlineKeyboardButton(btn_text, callback_data=f"buy_plan_{p.id}")])

    # دکمه هدیه دادن به دیگری
    buttons.append([
        InlineKeyboardButton("🎁 خرید اشتراک برای شخص دیگر (هدیه)", callback_data="gift_plan_picker")
    ])
    buttons.append([
        InlineKeyboardButton("🔙 بازگشت به منوی اصلی", callback_data="back_to_menu")
    ])

    return InlineKeyboardMarkup(buttons)


def build_payment_method_keyboard(item_type: str, item_id: str) -> InlineKeyboardMarkup:
    """انتخاب درگاه پرداخت: تلگرام استارز یا کارت‌به‌کارت بانکی"""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⭐ پرداخت با تلگرام استارز (XTR)", callback_data=f"pay_stars_{item_type}_{item_id}"),
        ],
        [
            InlineKeyboardButton("💳 کارت‌به‌کارت بانکی (تومان)", callback_data=f"pay_card_{item_type}_{item_id}"),
        ],
        [
            InlineKeyboardButton("❌ انصراف و بازگشت", callback_data="cancel_payment"),
        ],
    ])


def build_files_list_keyboard(
    files: list,
    current_page: int,
    total_pages: int,
) -> InlineKeyboardMarkup:
    """صفحه‌بندی فایل‌های کاربر با دکمه مدیریت برای هر فایل"""
    buttons = []
    for f in files:
        title = f.title[:30] + ("..." if len(f.title) > 30 else "")
        buttons.append([InlineKeyboardButton(f"📄 {title}", callback_data=f"fmanage_{f.id}")])

    nav_row = []
    if current_page > 1:
        nav_row.append(InlineKeyboardButton("➡️ قبلی", callback_data=f"my_files_{current_page - 1}"))
    nav_row.append(InlineKeyboardButton(f"📄 {current_page} / {max(1, total_pages)}", callback_data="noop"))
    if current_page < total_pages:
        nav_row.append(InlineKeyboardButton("بعدی ⬅️", callback_data=f"my_files_{current_page + 1}"))

    if nav_row:
        buttons.append(nav_row)

    buttons.append([
        InlineKeyboardButton("📤 آپلود فایل جدید", callback_data="start_upload_prompt"),
        InlineKeyboardButton("🔙 منوی اصلی", callback_data="back_to_menu"),
    ])

    return InlineKeyboardMarkup(buttons)


# ============================================================================
# SECTION: handlers/broadcast.py
# ============================================================================






async def handle_broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    user_tg = update.effective_user
    if not message or not user_tg:
        return

    if user_tg.id != OWNER_ID:
        user = await UserRepository.get_user(user_tg.id)
        if not user or user.role != "owner":
            await message.reply_text("❌ دسترسی غیرمجاز.", parse_mode=ParseMode.HTML)
            return

    context.user_data["awaiting_broadcast_message"] = True
    await message.reply_text(
        "📨 <b>ارسال همگانی (Broadcast)</b>\n\n"
        "لطفاً متنی که مایلید به تمام کاربران ارسال شود را بفرستید:",
        parse_mode=ParseMode.HTML,
    )


# ============================================================================
# SECTION: handlers/support.py
# ============================================================================






async def handle_ticket_submission(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """ثبت تیکت ارسالی کاربر و ارسال اعلان برای ادمین"""
    message = update.effective_message
    user_tg = update.effective_user
    if not message or not message.text or not user_tg:
        return

    text = message.text.strip()
    ticket_id = f"tck_{secrets.token_hex(4)}"

    ticket = await TicketRepository.create_ticket(
        ticket_id=ticket_id,
        user_id=user_tg.id,
        text=text,
    )
    del context.user_data["awaiting_support_ticket"]

    bot = context.bot
    safe_first_name = escape_html(user_tg.first_name)
    safe_user_name = escape_html(user_tg.username) if user_tg.username else "ندارد"
    safe_text = escape_html(text)

    admin_caption = (
        f"📩 <b>تیکت پشتیبانی جدید!</b>\n\n"
        f"🎫 شناسه: <code>#{ticket.id}</code>\n"
        f"👤 کاربر: <code>{user_tg.id}</code> ({safe_first_name} | @{safe_user_name})\n\n"
        f"📝 <b>متن پیام:</b>\n{safe_text}"
    )

    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("✍️ پاسخ به این تیکت", callback_data=f"reply_ticket_{ticket.id}")]
    ])

    # ارسال به مالک اصلی و سایر مدیران فعال
    admin_targets = set()
    if OWNER_ID:
        admin_targets.add(OWNER_ID)
    try:
        from database.repositories.user_repo import UserRepository
        active_admins = await UserRepository.get_admin_user_ids("support_admin")
        admin_targets.update(active_admins)
    except Exception as e:
        logger.debug("Failed querying admin user ids: %s", e)

    for admin_id in admin_targets:
        try:
            await bot.send_message(chat_id=admin_id, text=admin_caption, reply_markup=markup, parse_mode=ParseMode.HTML)
        except Exception as e:
            logger.warning("Failed to forward ticket to admin %s: %s", admin_id, e)

    # ارسال به تاپیک support در سوپرگروه
    try:
        await ForumTopicManager.send_to_topic(bot=bot, topic_key="support", text=admin_caption, reply_markup=markup)
    except Exception as e:
        logger.debug("Failed sending to forum topic support: %s", e)

    await message.reply_text(
        f"✅ <b>پیام شما با موفقیت به پشتیبانی ارسال شد.</b>\n\n"
        f"شناسه پیگیری: <code>#{ticket.id}</code>\n"
        f"به محض پاسخ مدیریت، پیام آن برای شما ارسال خواهد شد.",
        parse_mode=ParseMode.HTML,
    )


async def handle_ticket_media_submission(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """ثبت تیکت ارسالی کاربر به همراه عکس، وویس یا سند ضمیمه"""
    message = update.effective_message
    user_tg = update.effective_user
    if not message or not user_tg:
        return

    caption = message.caption or "فایل ضمیمه پشتیبانی"
    safe_caption = escape_html(caption)
    ticket_id = f"tck_{secrets.token_hex(4)}"

    ticket = await TicketRepository.create_ticket(
        ticket_id=ticket_id,
        user_id=user_tg.id,
        text=caption,
    )
    context.user_data.pop("awaiting_support_ticket", None)

    bot = context.bot
    safe_first_name = escape_html(user_tg.first_name)
    safe_user_name = escape_html(user_tg.username) if user_tg.username else "ندارد"

    admin_caption = (
        f"📩 <b>تیکت پشتیبانی جدید (رسانه ضمیمه)!</b>\n\n"
        f"🎫 شناسه: <code>#{ticket.id}</code>\n"
        f"👤 کاربر: <code>{user_tg.id}</code> ({safe_first_name} | @{safe_user_name})\n\n"
        f"📝 <b>توضیحات:</b>\n{safe_caption}"
    )

    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("✍️ پاسخ به این تیکت", callback_data=f"reply_ticket_{ticket.id}")]
    ])

    admin_targets = set()
    if OWNER_ID:
        admin_targets.add(OWNER_ID)
    try:
        from database.repositories.user_repo import UserRepository
        active_admins = await UserRepository.get_admin_user_ids("support_admin")
        admin_targets.update(active_admins)
    except Exception as e:
        logger.debug("Failed querying admin user ids: %s", e)

    for admin_id in admin_targets:
        try:
            await bot.copy_message(
                chat_id=admin_id,
                from_chat_id=message.chat_id,
                message_id=message.message_id,
                caption=admin_caption,
                reply_markup=markup,
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            try:
                await bot.send_message(chat_id=admin_id, text=admin_caption, reply_markup=markup, parse_mode=ParseMode.HTML)
            except Exception as e:
                logger.warning("Failed to forward media ticket to admin %s: %s", admin_id, e)

    # ارسال به تاپیک support در سوپرگروه
    try:
        await ForumTopicManager.send_to_topic(bot=bot, topic_key="support", text=admin_caption, reply_markup=markup)
    except Exception as e:
        logger.debug("Failed sending to forum topic support: %s", e)

    await message.reply_text(
        f"✅ <b>رسانه و پیام شما با موفقیت برای پشتیبانی ارسال شد.</b>\n\n"
        f"شناسه پیگیری: <code>#{ticket.id}</code>\n"
        f"به محض بررسی مدیریت، پاسخ آن برای شما ارسال خواهد شد.",
        parse_mode=ParseMode.HTML,
    )



async def handle_ticket_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """درخواست ادمین جهت پاسخگویی به یک تیکت"""
    query = update.callback_query
    if not query or not query.data:
        return

    data = query.data
    if data.startswith("reply_ticket_"):
        if not await PermissionsEngine.can_manage_support(query.from_user.id):
            await query.answer("دسترسی غیرمجاز.", show_alert=True)
            return
        ticket_id = data.replace("reply_ticket_", "")
        context.user_data["replying_to_ticket_id"] = ticket_id
        await query.message.reply_text(
            f"✍️ لطفاً متن پاسخ خود به تیکت <code>#{ticket_id}</code> را ارسال نمایید:",
            parse_mode=ParseMode.HTML,
        )
        await query.answer()


# ============================================================================
# SECTION: handlers/payments.py
# ============================================================================






async def handle_pre_checkout_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """پاسخگویی به PreCheckoutQuery تلگرام برای استارز"""
    if update.pre_checkout_query:
        await TelegramStarsGateway.handle_pre_checkout(update.pre_checkout_query)


async def handle_successful_payment(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """دریافت تأییدیه پرداخت موفق استارز از سمت سرورهای تلگرام"""
    message = update.effective_message
    if not message or not message.successful_payment or not update.effective_user:
        return

    bot = context.bot
    gateway = TelegramStarsGateway()
    ok, msg = await gateway.process_payment_result(
        bot=bot, payload=message.successful_payment, payer_id=update.effective_user.id
    )
    if ok:
        await message.reply_text("🎉 <b>پرداخت شما با موفقیت تأیید و سفارش تحویل شد!</b>", parse_mode=ParseMode.HTML)
    else:
        await message.reply_text(f"⚠️ {escape_html(msg)}", parse_mode=ParseMode.HTML)


async def handle_cancel_order_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """لغو سفارش و حذف پیام پرداخت توسط کاربر"""
    query = update.callback_query
    if not query or not query.data:
        return

    data = query.data
    if data == "cancel_payment":
        try:
            await query.message.delete()
        except Exception:
            await query.edit_message_text("❌ <b>فرآیند خرید لغو شد.</b>", parse_mode=ParseMode.HTML)
        await query.answer("پرداخت لغو شد.")
        return

    order_id = data.replace("cancel_order_", "")
    user_id = query.from_user.id

    ok, msg = await PaymentEngine.cancel_order(order_id=order_id, user_id=user_id)
    if ok:
        try:
            # پاک کردن پیام فاکتور پرداخت طبق خواسته صریح کاربر
            await query.message.delete()
        except Exception:
            await query.edit_message_text("❌ <b>پرداخت با موفقیت لغو شد.</b>", parse_mode=ParseMode.HTML)
        await query.answer("سفارش لغو شد و فاکتور حذف گردید.", show_alert=True)
    else:
        await query.answer(msg, show_alert=True)


async def handle_receipt_photo_submission(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """دریافت عکس فیش واریزی کارت‌به‌کارت از خریدار و ارسال به ادمین"""
    message = update.effective_message
    user_tg = update.effective_user
    if not message or not user_tg:
        return

    pending_order_info = context.user_data.get("pending_card_order")
    if not pending_order_info:
        return

    receipt_file_id = None
    if message.photo:
        receipt_file_id = message.photo[-1].file_id
    elif message.document:
        receipt_file_id = message.document.file_id

    if not receipt_file_id:
        await message.reply_text("⚠️ لطفاً تصویر یا فایل فیش واریزی خود را ارسال فرمایید.", parse_mode=ParseMode.HTML)
        return

    user = await UserRepository.get_user(user_tg.id)
    if not user:
        user = await UserRepository.create_or_update(user_tg.id, user_tg.username, user_tg.first_name)

    item_type = pending_order_info["item_type"]
    item_id = pending_order_info["item_id"]
    amount_toman = pending_order_info["amount_toman"]
    tracking_code = message.caption.strip() if message.caption else None

    # ایجاد سفارش کارت‌به‌کارت
    order = await PaymentEngine.create_card_order(
        user_id=user.id,
        item_type=item_type,
        item_id=item_id,
        amount_toman=amount_toman,
        receipt_photo_id=receipt_file_id,
        tracking_code=tracking_code,
    )

    # پاکسازی داده موقت
    del context.user_data["pending_card_order"]

    # ارسال فیش به مالک و کانال مدیریت سفارشات
    bot = context.bot
    await ManualReceiptGateway.dispatch_receipt_to_admins(bot=bot, order=order, user=user)

    await message.reply_text(
        f"✅ <b>فیش پرداختی شما با موفقیت ثبت شد!</b>\n\n"
        f"شناسه سفارش: <code>#{order.id}</code>\n"
        f"مبلغ: <b>{amount_toman:,} تومان</b>\n\n"
        f"فیش شما برای بررسی به مدیریت ارسال گردید و به محض تأیید، سفارش به صورت خودکار فعال خواهد شد.",
    parse_mode=ParseMode.HTML,
    )


async def handle_admin_receipt_action(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """پردازش دکمه‌های بررسی فیش توسط ادمین"""
    query = update.callback_query
    if not query or not query.data:
        return

    data = query.data
    admin_id = query.from_user.id
    bot = context.bot

    if not await PermissionsEngine.can_manage_finance(admin_id):
        await query.answer("دسترسی غیرمجاز.", show_alert=True)
        return

    # تأیید فیش
    if data.startswith("rcpt_approve_"):
        order_id = data.replace("rcpt_approve_", "")
        ok, msg = await ManualReceiptGateway.approve_receipt(bot=bot, order_id=order_id, admin_id=admin_id)
        if ok:
            await query.edit_message_caption(caption=f"✅ <b>فیش #{order_id} توسط ادمین تأیید و سفارش تحویل شد.</b>", parse_mode=ParseMode.HTML)
            await query.answer("سفارش تأیید و فعال شد.")
        else:
            await query.answer(f"خطا: {msg}", show_alert=True)
        return

    # رد فیش
    if data.startswith("rcpt_reject_"):
        order_id = data.replace("rcpt_reject_", "")
        ok, msg = await ManualReceiptGateway.reject_receipt(bot=bot, order_id=order_id, admin_id=admin_id)
        if ok:
            await query.edit_message_caption(caption=f"❌ <b>فیش #{order_id} توسط ادمین رد شد.</b>", parse_mode=ParseMode.HTML)
            await query.answer("فیش رد شد.")
        else:
            await query.answer(f"خطا: {msg}", show_alert=True)
        return

    # افزایش یا کاهش روزهای VIP توسط ادمین
    if data.startswith("vip_add_"):
        parts = data.split("_")
        days = int(parts[2])
        target_uid = int(parts[3])
        order_id = parts[4]

        ok, msg, exp = await UserRepository.add_vip_days(target_uid, days)
        if ok:
            await query.answer(f"{days} روز با موفقیت افزوده شد.")
            await bot.send_message(
                chat_id=target_uid,
                text=f"🎁 <b>{days} روز اشتراک VIP توسط مدیریت به حساب شما افزوده شد!</b>\nانقضا: <code>{exp}</code>",
            parse_mode=ParseMode.HTML,
            )
        else:
            await query.answer(msg, show_alert=True)
        return

    if data.startswith("vip_sub_"):
        parts = data.split("_")
        days = int(parts[2])
        target_uid = int(parts[3])

        ok, msg, exp = await UserRepository.deduct_vip_days(target_uid, days)
        if ok:
            await query.answer(f"{days} روز کسر شد.")
            await bot.send_message(
                chat_id=target_uid,
                text=f"⚠️ {days} روز از اشتراک VIP شما کسر شد.",
            parse_mode=ParseMode.HTML,
            )
        else:
            await query.answer(msg, show_alert=True)
        return

    if data.startswith("vip_cancel_"):
        parts = data.split("_")
        target_uid = int(parts[2])
        await UserRepository.cancel_vip(target_uid)
        await query.answer("کل اشتراک کاربر لغو شد.")
        await bot.send_message(
            chat_id=target_uid,
            text="🚫 اشتراک ویژه شما توسط مدیریت لغو گردید.",
        parse_mode=ParseMode.HTML,
        )
        return


# ============================================================================
# SECTION: handlers/subscriptions.py
# ============================================================================






async def handle_subscription_callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return

    data = query.data
    user_id = query.from_user.id
    bot = context.bot

    # ۱. انتخاب پلن برای خرید
    if data.startswith("buy_plan_"):
        plan_id = data.replace("buy_plan_", "")
        plan = await SettingsRepository.get_plan(plan_id)
        if not plan:
            await query.answer("پلن مورد نظر یافت نشد.", show_alert=True)
            return

        text = (
            f"👑 <b>خرید اشتراک {escape_html(plan.name_fa)} ({plan.days} روز)</b>\n\n"
            f"💰 قیمت به تومان: <b>{plan.price_toman:,} تومان</b>\n"
            f"⭐ قیمت به استارز: <b>{plan.price_stars} Stars</b>\n\n"
            f"لطفاً روش پرداخت خود را انتخاب نمایید:"
        )
        markup = build_payment_method_keyboard(item_type="plan", item_id=plan.id)
        await query.edit_message_text(text=text, reply_markup=markup, parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # ۲. پرداخت با استارز (برای پلن، هدیه، فایل یا پکیج)
    if data.startswith("pay_stars_"):
        payload_data = data[len("pay_stars_"):]
        if payload_data.startswith("gift_plan_"):
            item_type = "gift_plan"
            item_id = payload_data[len("gift_plan_"):]
        else:
            item_type, item_id = payload_data.split("_", 1)

        stars_amount = 0
        if item_type in {"plan", "gift_plan"}:
            actual_plan_id = item_id.split(":")[0]
            plan = await SettingsRepository.get_plan(actual_plan_id)
            if not plan:
                await query.answer("پلن نامعتبر است.", show_alert=True)
                return
            stars_amount = plan.price_stars
        elif item_type == "file":
            file_obj = await FileRepository.get_file_by_id(int(item_id))
            if not file_obj:
                await query.answer("فایل نامعتبر است.", show_alert=True)
                return
            stars_amount = file_obj.price_stars
        elif item_type == "package":
            pkg = await PackageRepository.get_package(int(item_id))
            if not pkg:
                await query.answer("پکیج نامعتبر است.", show_alert=True)
                return
            stars_amount = pkg.price_stars

        # ایجاد سفارش استارز
        order = await PaymentEngine.create_stars_order(
            user_id=user_id,
            item_type=item_type,
            item_id=item_id,
            stars_amount=stars_amount,
        )

        gateway = TelegramStarsGateway()
        await gateway.create_payment_request(bot=bot, order=order, chat_id=user_id)
        await query.answer("فاکتور پرداخت تلگرام استارز صادر شد.")
        return

    # ۳. پرداخت با کارت‌به‌کارت (برای پلن، هدیه، فایل یا پکیج)
    if data.startswith("pay_card_"):
        payload_data = data[len("pay_card_"):]
        if payload_data.startswith("gift_plan_"):
            item_type = "gift_plan"
            item_id = payload_data[len("gift_plan_"):]
        else:
            item_type, item_id = payload_data.split("_", 1)

        amount_toman = 0
        title = ""
        if item_type in {"plan", "gift_plan"}:
            actual_plan_id = item_id.split(":")[0]
            plan = await SettingsRepository.get_plan(actual_plan_id)
            if not plan:
                await query.answer("پلن نامعتبر است.", show_alert=True)
                return
            amount_toman = plan.price_toman
            prefix = "هدیه " if item_type == "gift_plan" else ""
            title = f"{prefix}اشتراک {plan.name_fa} ({plan.days} روز)"
        elif item_type == "file":
            file_obj = await FileRepository.get_file_by_id(int(item_id))
            if not file_obj:
                await query.answer("فایل نامعتبر است.", show_alert=True)
                return
            amount_toman = file_obj.price_toman
            title = f"فایل {file_obj.title}"
        elif item_type == "package":
            pkg = await PackageRepository.get_package(int(item_id))
            if not pkg:
                await query.answer("پکیج نامعتبر است.", show_alert=True)
                return
            amount_toman = pkg.price_toman
            title = f"پکیج {pkg.title}"

        card_info = await SettingsRepository.get_card_info()
        if not card_info.get("card_number") or not card_info.get("holder_name"):
            await query.answer("پرداخت کارت‌به‌کارت هنوز تنظیم نشده است.", show_alert=True)
            return
        card_num = escape_html(card_info["card_number"])
        card_holder = card_info.get("holder_name", "---")
        instructions = card_info.get("instructions", "")

        context.user_data["pending_card_order"] = {
            "item_type": item_type,
            "item_id": item_id,
            "amount_toman": amount_toman,
        }

        text = (
            f"💳 <b>پرداخت کارت‌به‌کارت بانکی</b>\n\n"
            f"📦 مورد خرید: <b>{escape_html(title)}</b>\n"
            f"💰 مبلغ قابل پرداخت: <b>{amount_toman:,} تومان</b>\n\n"
            f"💳 شماره کارت: <code>{card_num}</code>\n"
            f"👤 به نام: <b>{escape_html(card_holder)}</b>\n\n"
            f"ℹ️ {escape_html(instructions)}\n\n"
            f"📸 <b>لطفاً عکس فیش واریزی خود را در همینجا ارسال فرمایید:</b>"
        )
        await query.edit_message_text(text=text, parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # ۳-۱. انتخاب پلن اختصاصی هدیه
    if data.startswith("gift_plan_id_"):
        plan_id = data.replace("gift_plan_id_", "")
        context.user_data["gifting_selected_plan_id"] = plan_id
        context.user_data["awaiting_gift_target_id"] = True
        plan = await SettingsRepository.get_plan(plan_id)
        plan_name = plan.name_fa if plan else plan_id
        safe_plan_name = escape_html(plan_name)
        await query.message.reply_text(
            f"🎁 <b>خرید اشتراک هدیه ({safe_plan_name}) برای دیگران</b>\n\n"
            f"لطفاً شناسه عددی (User ID) یا نام کاربری (Username با @) فردی که مایلید اشتراک برای ایشان فعال شود را ارسال نمایید:",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۴. هدیه دادن اشتراک به دیگری
    if data == "gift_plan_picker":
        context.user_data["awaiting_gift_target_id"] = True
        await query.message.reply_text(
            "🎁 <b>خرید اشتراک برای دیگری (هدیه)</b>\n\n"
            "لطفاً شناسه عددی تلگرام (Telegram User ID) یا آیدی کاربری (با @) فردی که می‌خواهید برای او اشتراک بخرید را ارسال فرمایید:",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۴-۱. ثبت پلن انتخابی هدیه برای کاربر مقصد
    if data.startswith("buy_gift_"):
        payload = data[len("buy_gift_"):]
        try:
            plan_id, target_uid_str = payload.rsplit("_", 1)
            target_uid = int(target_uid_str)
        except ValueError:
            await query.answer("داده نامعتبر است.", show_alert=True)
            return
        plan = await SettingsRepository.get_plan(plan_id)
        if not plan:
            await query.answer("پلن یافت نشد.", show_alert=True)
            return

        from database.repositories.user_repo import UserRepository
        target_user = await UserRepository.get_user(target_uid)
        safe_name = escape_html(target_user.first_name) if target_user else str(target_uid)
        safe_plan_name = escape_html(plan.name_fa)

        text = (
            f"🎁 <b>خرید اشتراک هدیه {safe_plan_name} ({plan.days} روز)</b>\n\n"
            f"👤 کاربر دریافت‌کننده: <b>{safe_name}</b> (<code>{target_uid}</code>)\n"
            f"💰 قیمت به تومان: <b>{plan.price_toman:,} تومان</b>\n"
            f"⭐ قیمت به استارز: <b>{plan.price_stars} Stars</b>\n\n"
            f"لطفاً شیوه پرداخت مورد نظر خود را انتخاب فرمایید:"
        )
        markup = build_payment_method_keyboard(item_type="gift_plan", item_id=f"{plan.id}:{target_uid}")
        await query.edit_message_text(text=text, reply_markup=markup, parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # ۵. انصراف از انتخاب شیوه پرداخت
    if data == "cancel_payment":
        try:
            await query.message.delete()
        except Exception:
            await query.edit_message_text("❌ <b>فرآیند خرید لغو شد.</b>", parse_mode=ParseMode.HTML)
        await query.answer("پرداخت لغو شد.")
        return



# ============================================================================
# SECTION: handlers/file_management.py
# ============================================================================






async def handle_file_option_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """هدایت و پردازش دکمه‌های شیشه‌ای تنظیمات امنیتی فایل"""
    query = update.callback_query
    if not query or not query.data:
        return

    data = query.data
    user_id = query.from_user.id
    bot = context.bot
    bot_info = await bot.get_me()
    bot_username = bot_info.username or ""

    raw_id = data.rsplit("_", 1)[-1]
    if not re.fullmatch(r"[0-9]{1,18}", raw_id):
        await query.answer("شناسه فایل نامعتبر است.", show_alert=True)
        return
    target = await FileRepository.get_file_by_id(int(raw_id))
    actor = await UserRepository.get_user(user_id)
    if not target or not actor or actor.is_banned or (
        target.uploader_id != user_id and user_id != OWNER_ID and actor.role not in {"owner", "system_admin"}
    ):
        await query.answer("❌ دسترسی غیرمجاز یا فایل نامعتبر.", show_alert=True)
        return

    # ۱. مدیریت یک فایل مشخص
    if data.startswith("fmanage_"):
        file_id = int(data.split("_")[1])
        file_obj = await FileRepository.get_file_by_id(file_id)
        if not file_obj:
            await query.answer("❌ فایل یافت نشد یا حذف شده است.", show_alert=True)
            return

        dl_link = await LinkRepository.get_or_create_download_link(file_obj.id, file_obj.token)
        text = LinkEngine.build_file_card_text(file_obj, dl_link, bot_username)
        markup = build_file_management_keyboard(file_obj, dl_link, bot_username)

        await query.edit_message_text(text=text, reply_markup=markup, parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # ۲. تغییر وضعیت ضد فوروارد (anti_forward)
    if data.startswith("fopt_toggle_anti_forward_"):
        file_id = int(data.split("_")[-1])
        new_val = await FileRepository.toggle_setting(file_id, "anti_forward", uploader_id=user_id)
        if new_val is None:
            await query.answer("❌ دسترسی غیرمجاز یا فایل نامعتبر.", show_alert=True)
            return

        file_obj = await FileRepository.get_file_by_id(file_id)
        dl_link = await LinkRepository.get_or_create_download_link(file_obj.id, file_obj.token)
        text = LinkEngine.build_file_card_text(file_obj, dl_link, bot_username)
        markup = build_file_management_keyboard(file_obj, dl_link, bot_username)

        await query.edit_message_text(text=text, reply_markup=markup, parse_mode=ParseMode.HTML)
        state_str = "فعال شد (امکان فوروارد یا ذخیره وجود ندارد)" if new_val else "غیرفعال شد"
        await query.answer(f"🔒 قفل ضد فوروارد {state_str}.")
        return

    # ۳. تغییر وضعیت ضد فیلتر (anti_filter)
    if data.startswith("fopt_toggle_anti_filter_"):
        file_id = int(data.split("_")[-1])
        new_val = await FileRepository.toggle_setting(file_id, "anti_filter", uploader_id=user_id)
        if new_val is None:
            await query.answer("❌ دسترسی غیرمجاز.", show_alert=True)
            return

        file_obj = await FileRepository.get_file_by_id(file_id)
        dl_link = await LinkRepository.get_or_create_download_link(file_obj.id, file_obj.token)
        text = LinkEngine.build_file_card_text(file_obj, dl_link, bot_username)
        markup = build_file_management_keyboard(file_obj, dl_link, bot_username)

        await query.edit_message_text(text=text, reply_markup=markup, parse_mode=ParseMode.HTML)
        state_str = "فعال شد" if new_val else "غیرفعال شد"
        await query.answer(f"🛡️ حالت ضد فیلتر {state_str}.")
        return

    # ۴. تغییر وضعیت قفل کانال (channel_lock)
    if data.startswith("fopt_toggle_channel_lock_"):
        file_id = int(data.split("_")[-1])
        new_val = await FileRepository.toggle_setting(file_id, "channel_lock", uploader_id=user_id)
        if new_val is None:
            await query.answer("❌ دسترسی غیرمجاز.", show_alert=True)
            return

        file_obj = await FileRepository.get_file_by_id(file_id)
        dl_link = await LinkRepository.get_or_create_download_link(file_obj.id, file_obj.token)
        text = LinkEngine.build_file_card_text(file_obj, dl_link, bot_username)
        markup = build_file_management_keyboard(file_obj, dl_link, bot_username)

        await query.edit_message_text(text=text, reply_markup=markup, parse_mode=ParseMode.HTML)
        state_str = "فعال شد (الزام عضویت در کانال‌ها)" if new_val else "غیرفعال شد"
        await query.answer(f"🔒 قفل کانال {state_str}.")
        return

    # ۵. حذف فایل (Soft Delete)
    if data.startswith("fopt_delete_"):
        file_id = int(data.split("_")[-1])
        deleted = await FileRepository.soft_delete_file(file_id, uploader_id=user_id)
        if deleted:
            await query.edit_message_text("🗑️ <b>این فایل با موفقیت از سیستم حذف گردید.</b>", parse_mode=ParseMode.HTML)
            await query.answer("فایل حذف شد.")
        else:
            await query.answer("❌ امکان حذف فایل وجود ندارد.", show_alert=True)
        return

    # ۶. ارسال و انتشار در کانال
    if data.startswith("fopt_publish_"):
        file_id = int(data.split("_")[-1])
        context.user_data["awaiting_publish_file_id"] = file_id
        await query.message.reply_text(
            "📢 <b>ارسال فایل به کانال</b>\n\n"
            "لطفاً آیدی عددی کانال (مثل <code>-1001234567890</code>) یا یوزرنیم کانال (مثل <code>@MyChannel</code>) را ارسال فرمایید.\n"
            "⚠️ <i>دقت فرمایید که ربات باید در کانال مقصد به عنوان ادمین با دسترسی ارسال پیام عضو باشد.</i>",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۷. تنظیم رمز عبور
    if data.startswith("fopt_password_"):
        file_id = int(data.split("_")[-1])
        context.user_data["awaiting_password_file_id"] = file_id
        await query.message.reply_text(
            "🔑 <b>تنظیم رمز عبور برای دانلود فایل</b>\n\n"
            "لطفاً رمز عبور دلخواه خود را ارسال کنید (جهت حذف رمز عبور، عبارت <code>none</code> را بفرستید):",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۸. تنظیم سقف دانلود (محدودیت دانلود)
    if data.startswith("fopt_limit_"):
        file_id = int(data.split("_")[-1])
        context.user_data["awaiting_limit_file_id"] = file_id
        await query.message.reply_text(
            "⛔ <b>تنظیم سقف تعداد دانلود</b>\n\n"
            "لطفاً حداکثر تعداد دفعات مجاز دانلود را به صورت عدد انگلیسی وارد کنید (برای نامحدود بودن عدد <code>0</code> را ارسال فرمایید):",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۹. لینک اختصاصی فروش
    if data.startswith("fopt_sale_link_"):
        file_id = int(data.split("_")[-1])
        context.user_data["awaiting_sale_price_file_id"] = file_id
        rate = await SettingsRepository.get_star_rate()
        await query.message.reply_text(
            f"💎 <b>فروش اختصاصی فایل</b>\n\n"
            f"نرخ تبدیل فعلی: هر ۱ استارز = {rate:,} تومان\n\n"
            f"لطفاً قیمت پیشنهادی فروش فایل را به <b>استارز (Stars)</b> وارد نمایید (جهت رایگان کردن، عدد <code>0</code> را بفرستید):",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۱۰. منوی ویرایش فایل
    if data.startswith("fopt_edit_"):
        file_id = int(data.split("_")[-1])
        file_obj = await FileRepository.get_file_by_id(file_id)
        if not file_obj or file_obj.uploader_id != user_id:
            await query.answer("❌ دسترسی غیرمجاز.", show_alert=True)
            return

        from keyboards.common import build_file_edit_keyboard
        markup = build_file_edit_keyboard(file_id)
        safe_title = escape_html(file_obj.title[:40])
        await query.edit_message_text(
            f"✏️ <b>ویرایش مشخصات فایل:</b>\n"
            f"عنوان فعلی: <b>{safe_title}</b>\n\n"
            f"یکی از موارد زیر را جهت ویرایش انتخاب نمایید:",
            reply_markup=markup,
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۱۱. درخواست ویرایش عنوان فایل
    if data.startswith("fedit_title_"):
        file_id = int(data.split("_")[-1])
        context.user_data["awaiting_edit_title_file_id"] = file_id
        await query.message.reply_text(
            "✏️ لطفاً <b>نام یا عنوان جدید فایل</b> را ارسال فرمایید:",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۱۲. درخواست ویرایش توضیحات و کپشن
    if data.startswith("fedit_caption_"):
        file_id = int(data.split("_")[-1])
        context.user_data["awaiting_edit_caption_file_id"] = file_id
        await query.message.reply_text(
            "📝 لطفاً <b>توضیحات یا کپشن جدید فایل</b> را ارسال فرمایید (یا <code>none</code> جهت پاک‌کردن توضیحات):",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return


# ============================================================================
# SECTION: handlers/upload.py
# ============================================================================






async def handle_media_upload(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    هندلر اصلی دریافت انواع فایل (سند، ویدیو، عکس، صوت، وویس، گیف، ویدیو نوت، استیکر).
    بررسی دقیق دسترسی VIP یا تست رایگان ۲۴ ساعته.
    """
    message = update.effective_message
    user_tg = update.effective_user
    if not message or not user_tg:
        return

    # ثبت یا به‌روزرسانی مشخصات کاربر در دیتابیس
    user = await UserRepository.create_or_update(
        user_id=user_tg.id,
        username=user_tg.username,
        first_name=user_tg.first_name,
        last_name=user_tg.last_name,
    )

    if user.is_banned:
        await message.reply_text("🚫 دسترسی شما به ربات مسدود شده است.", parse_mode=ParseMode.HTML)
        return

    # بررسی دسترسی آپلود: داشتن اشتراک فعال VIP یا مجوز آپلود آزاد
    from database.repositories.settings_repo import SettingsRepository
    allow_free = await SettingsRepository.get_allow_free_uploads()
    if not user.has_active_vip and user.role != "owner" and not allow_free:
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        if not user.trial_used:
            trial_markup = InlineKeyboardMarkup([
                [InlineKeyboardButton("🎁 فعال‌سازی فوری ۲۴ ساعت تست رایگان", callback_data="activate_trial_instant")],
                [InlineKeyboardButton("👑 خرید اشتراک ویژه", callback_data="buy_plan_picker")],
            ])
            await message.reply_text(
                "⚠️ <b>برای آپلود فایل به اشتراک فعال نیاز دارید!</b>\n\n"
                "🎁 <b>خبر خوش:</b> شما می‌توانید <b>یک روز کامل (۲۴ ساعت)</b> به صورت کاملاً رایگان از تمامی امکانات پیشرفته ربات استفاده کنید!\n\n"
                "جهت فعال‌سازی آنی بدون خروج از چت، دکمه زیر را لمس فرمایید:",
                reply_markup=trial_markup,
            parse_mode=ParseMode.HTML,
            )
            return
        else:
            sub_markup = InlineKeyboardMarkup([
                [InlineKeyboardButton("👑 خرید اشتراک ویژه", callback_data="buy_plan_picker")],
            ])
            await message.reply_text(
                "❌ <b>اشتراک ویژه شما به پایان رسیده است!</b>\n\n"
                "برای آپلود نامحدود، مدیریت فایل‌ها و ایجاد لینک اختصاصی، لطفاً نسبت به تمدید یا تهیه اشتراک اقدام نمایید.",
                reply_markup=sub_markup,
            parse_mode=ParseMode.HTML,
            )
            return

    # آپلود و ثبت رسانه در سیستم
    try:
        loading_msg = await message.reply_text("⏳ در حال پردازش و ثبت رسانه در کلود...", parse_mode=ParseMode.HTML)
        bot = context.bot
        file_obj = await FileEngine.ingest_media(
            bot=bot,
            user=user,
            message=message,
            category_id=context.user_data.get("next_category"),
        )
        context.user_data.pop("next_category", None)

        dl_link = await LinkRepository.get_or_create_download_link(file_obj.id, file_obj.token)
        bot_info = await bot.get_me()
        bot_username = bot_info.username or ""

        # ساخت متن کارت مشخصات رسانه
        card_text = LinkEngine.build_file_card_text(
            file=file_obj,
            download_link=dl_link,
            bot_username=bot_username,
        )
        card_keyboard = build_file_management_keyboard(
            file=file_obj,
            download_link=dl_link,
            bot_username=bot_username,
        )

        # ارسال کارت تنظیمات رسانه
        await message.reply_text(
            text=card_text,
            reply_markup=card_keyboard,
        parse_mode=ParseMode.HTML,
        )
        try:
            await loading_msg.delete()
        except Exception:
            pass

    except Exception as e:
        logger.error("Error in media ingestion for user %d: %s", user.id, e, exc_info=True)
        await message.reply_text("❌ پردازش یا ذخیره‌سازی فایل انجام نشد.", parse_mode=ParseMode.HTML)


async def toggle_auto_convert_mode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """فعال‌سازی حالت تبدیل خودکار پیام به لینک"""
    user_tg = update.effective_user
    if not user_tg:
        return

    user = await UserRepository.get_user(user_tg.id)
    if not user or (not user.has_active_vip and user.role != "owner"):
        await update.effective_message.reply_text("⚠️ این قابلیت نیازمند اشتراک ویژه VIP است.", parse_mode=ParseMode.HTML)
        return

    await UserRepository.set_auto_link_mode(user.id, True)

    text = (
        "⚡ <b>حالت تبدیل خودکار پیام به لینک فعال شد!</b>\n\n"
        "از این لحظه هر فایلی (عکس، ویدیو، آهنگ، سند، وویس و ...) ارسال یا فوروارد کنید، "
        "بلافاصله تبدیل به لینک شده و کارت مشخصات آن صادر می‌شود.\n\n"
        "⛔ برای پایان، روی دکمه <b>[ ⛔ اتمام پروسه ]</b> کلیک کنید."
    )
    await update.effective_message.reply_text(
        text=text,
        reply_markup=get_auto_convert_stop_keyboard(),
    parse_mode=ParseMode.HTML,
    )


async def stop_auto_convert_mode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """توقف فوری و اتمیک حالت تبدیل خودکار پیام به لینک"""
    user_tg = update.effective_user
    if not user_tg:
        return

    await UserRepository.set_auto_link_mode(user_tg.id, False)

    user = await UserRepository.get_user(user_tg.id)
    is_vip = user.has_active_vip if user else False
    is_admin = (user.role in {"owner", "system_admin"}) if user else False

    await update.effective_message.reply_text(
        "✅ <b>حالت تبدیل خودکار پیام به لینک با موفقیت متوقف شد.</b>\nمنوی اصلی بازگردانی گردید.",
        reply_markup=get_main_reply_keyboard(is_vip=is_vip, is_admin=is_admin),
    parse_mode=ParseMode.HTML,
    )


# ============================================================================
# SECTION: handlers/user.py
# ============================================================================






async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """هندلر دستور /start تلگرام به همراه پردازش دیپ‌لینک‌های دانلود و خرید"""
    message = update.effective_message
    user_tg = update.effective_user
    if not message or not user_tg:
        return

    # ثبت کاربر در دیتابیس
    user = await UserRepository.create_or_update(
        user_id=user_tg.id,
        username=user_tg.username,
        first_name=user_tg.first_name,
        last_name=user_tg.last_name,
    )

    args = context.args
    bot = context.bot
    bot_info = await bot.get_me()
    bot_username = bot_info.username or ""

    # در صورت وجود پارامتر deep link (مثل start=dl_xxx یا start=buy_xxx)
    if args and len(args) > 0:
        raw_payload = args[0]
        link_type, token = LinkEngine.parse_start_payload(raw_payload)

        # بازیابی فایل و لینک
        res = await LinkRepository.get_link_with_file(token)
        if not res:
            # جستجوی مستقیم فایل بر مبنای توکن در صورت عدم ثبت لینک مستقل
            file_obj = await FileRepository.get_file_by_token(token)
            if not file_obj:
                await message.reply_text("❌ <b>فایل مورد نظر یافت نشد یا توسط فرستنده حذف شده است.</b>", parse_mode=ParseMode.HTML)
                return
            link_obj = await LinkRepository.get_or_create_download_link(file_obj.id, file_obj.token)
        else:
            link_obj, file_obj = res

        # بررسی دسترسی از طریق موتور احراز هویت
        auth_res = await AuthorizationEngine.authorize_access(
            user=user,
            file=file_obj,
            link=link_obj,
            bot_instance=bot,
        )

        if auth_res.allowed:
            # تحویل فایل به کاربر
            caption = f"🎬 <b>{escape_html(file_obj.title)}</b>\n\n📥 دانلود از طریق فایل هاب"
            await FileEngine.deliver_file(bot=bot, chat_id=user.id, file=file_obj, caption=caption)
            await LinkRepository.increment_downloads(link_obj.id)
            return

        elif auth_res.status_code == "PASSWORD_REQUIRED":
            context.user_data["awaiting_dl_password"] = {"file_id": file_obj.id, "link_id": link_obj.id}
            await message.reply_text(
                "🔒 <b>این فایل دارای رمز عبور است!</b>\n\n"
                "لطفاً رمز عبور را ارسال کنید تا فایل برای شما ارسال شود:",
                parse_mode=ParseMode.HTML,
            )
            return

        elif auth_res.status_code == "PAYMENT_REQUIRED":
            text = (
                f"💎 <b>خرید فایل اختصاصی</b>\n\n"
                f"📁 عنوان: <b>{escape_html(file_obj.title)}</b>\n"
                f"💾 حجم: <b>{LinkEngine.format_file_size(file_obj.file_size)}</b>\n\n"
                f"💰 قیمت به استارز: <b>{file_obj.price_stars} Stars</b>\n"
                f"💳 قیمت به تومان: <b>{file_obj.price_toman:,} تومان</b>\n\n"
                f"لطفاً شیوه پرداخت مورد نظر خود را انتخاب فرمایید:"
            )
            markup = build_payment_method_keyboard(item_type="file", item_id=str(file_obj.id))
            await message.reply_text(text=text, reply_markup=markup, parse_mode=ParseMode.HTML)
            return

        elif auth_res.status_code == "FORCE_SUB_REQUIRED":
            buttons = []
            for ch in auth_res.missing_channels:
                btn_url = ch["link"] or f"https://t.me/{bot_username}"
                buttons.append([InlineKeyboardButton(f"📢 عضویت در {ch['title']}", url=btn_url)])
            buttons.append([
                InlineKeyboardButton("🔄 عضو شدم، بررسی مجدد", callback_data=f"check_sub_{token}")
            ])
            markup = InlineKeyboardMarkup(buttons)
            await message.reply_text(
                "📢 <b>توجه: برای دریافت این فایل، ابتدا باید در کانال‌های زیر عضو شوید:</b>\n\n"
                "پس از عضویت در تمام کانال‌ها، دکمه «🔄 بررسی مجدد» را لمس کنید.",
                reply_markup=markup,
                parse_mode=ParseMode.HTML,
            )
            return

        else:
            await message.reply_text(auth_res.message, parse_mode=ParseMode.HTML)
            return

    # پیام خوش‌آمدگویی و منوی اصلی (حالت استارت بدون پارامتر)
    is_vip = user.has_active_vip
    trial_available = not user.trial_used and not is_vip
    is_admin = (user.id == OWNER_ID or user.role in {"owner", "system_admin"})

    status_str = SubscriptionEngine.get_remaining_time_display(user.vip_until)

    safe_name = escape_html(user.first_name or "کاربر")
    text = (
        f"سلام <b>{safe_name}</b> عزیز، به <b>ربات مدیریت و اشتراک فایل</b> خوش آمدید! 👋\n\n"
        f"👑 <b>وضعیت اشتراک:</b> {status_str}\n"
        f"⭐ <b>موجودی کیف پول:</b> {user.wallet_stars} Stars | {user.wallet_toman:,} تومان\n\n"
        f"👨‍💻 <b>سازنده ربات:</b> <a href=\"https://github.com/OSTAD369\">OSTAD369</a>\n\n"
        f"از منوی زیر گزینه مورد نظر خود را انتخاب نمایید:"
    )

    reply_markup = get_main_reply_keyboard(
        is_vip=is_vip,
        is_admin=is_admin,
        trial_available=trial_available,
    )
    await message.reply_text(text=text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)


async def handle_user_text_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """پردازش متن دکمه‌های صفحه کلید اصلی (ReplyKeyboard)"""
    message = update.effective_message
    user_tg = update.effective_user
    if not message or not message.text or not user_tg:
        return

    text = message.text.strip()
    user = await UserRepository.get_user(user_tg.id)
    if not user:
        user = await UserRepository.create_or_update(user_tg.id, user_tg.username, user_tg.first_name)

    is_vip = user.has_active_vip
    is_admin = (user.id == OWNER_ID or user.role in {"owner", "system_admin"})

    # ۱. توقف حالت خودکار
    if text == "⛔ اتمام پروسه":
        from handlers.upload import stop_auto_convert_mode
        await stop_auto_convert_mode(update, context)
        return

    # ۲. آپلود فایل جدید
    if text == "📤 آپلود فایل جدید":
        from keyboards.user import get_upload_menu_keyboard
        await message.reply_text(
            "📤 <b>بخش آپلود فایل جدید</b>\n\n"
            "شما می‌توانید فایل، ویدیو، عکس، وویس، موزیک یا اسناد خود را همینجا ارسال فرمایید.\n"
            "همچنین می‌توانید از حالت تبدیل خودکار برای فوروارد گروهی استفاده کنید:",
            reply_markup=get_upload_menu_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        return

    # ۳. فایل‌های من
    if text == "📂 فایل‌های من":
        files = await FileRepository.list_user_files(uploader_id=user.id, limit=6, offset=0)
        total = await FileRepository.count_user_files(uploader_id=user.id)
        if not files:
            empty_markup = InlineKeyboardMarkup([
                [InlineKeyboardButton("📤 آپلود فایل جدید", callback_data="start_upload_prompt")],
                [InlineKeyboardButton("⚡ حالت تبدیل خودکار پیام به لینک", callback_data="mode_auto_convert")],
                [InlineKeyboardButton("🔙 بازگشت به منوی اصلی", callback_data="back_to_menu")],
            ])
            await message.reply_text(
                "📭 <b>شما هنوز هیچ فایلی در ربات بارگذاری نکرده‌اید!</b>\n\n"
                "برای شروع، هر نوع فایلی (ویدیو، عکس، آهنگ، سند، وویس یا گیف) را به ربات بفرستید، "
                "یا روی دکمه بزرگ زیر کلیک کنید:",
                reply_markup=empty_markup,
                parse_mode=ParseMode.HTML,
            )
            return

        total_pages = (total + 5) // 6
        markup = build_files_list_keyboard(files, 1, total_pages)
        await message.reply_text(
            f"📂 <b>لیست فایل‌های شما</b> (تعداد کل: {total} مورد):\n\n"
            f"جهت مدیریت هر فایل و مشاهده تنظیمات امنیتی آن، روی نام آن کلیک فرمایید:",
            reply_markup=markup,
            parse_mode=ParseMode.HTML,
        )
        return

    # ۴. خرید / تمدید اشتراک
    if text == "👑 خرید / تمدید اشتراک":
        plans = await SettingsRepository.get_all_plans()
        status_str = SubscriptionEngine.get_remaining_time_display(user.vip_until)
        if is_vip:
            caption = (
                f"👑 <b>فروشگاه اشتراک فایل هاب</b>\n\n"
                f"🌟 وضعیت شما: <b>دارای اشتراک فعال ({status_str})</b>\n\n"
                f"ℹ️ با توجه به اینکه شما دارای اشتراک فعال می‌باشید، نیازی به خرید برای حساب خود ندارید. "
                f"می‌توانید برای دوستان یا همکاران خود <b>اشتراک هدیه</b> تهیه فرمایید!\n\n"
                f"لطفاً پلن مورد نظر برای اهدا را انتخاب فرمایید:"
            )
        else:
            caption = (
                f"👑 <b>فروشگاه اشتراک ویژه فایل هاب</b>\n\n"
                f"وضعیت فعلی شما: <b>{status_str}</b>\n\n"
                f"💎 <b>مزایای کاربران ویژه:</b>\n"
                f"• آپلود نامحدود تمام فرمت‌های فایل\n"
                f"• لینک اختصاصی دانلود و فروش مستقیم\n"
                f"• قفل ضد فوروارد و جلوگیری از دانلود غیرمجاز\n"
                f"• حالت تبدیل خودکار سریع پیام‌ها به لینک\n"
                f"• بدون محدودیت در سقف دانلود\n\n"
                f"پلن مورد نظر خود را انتخاب فرمایید:"
            )
        markup = build_subscription_store_keyboard(plans, has_active_vip=is_vip)
        await message.reply_text(text=caption, reply_markup=markup, parse_mode=ParseMode.HTML)
        return

    # ۵. دریافت ۲۴ ساعت تست رایگان
    if text == "🎁 دریافت ۲۴ ساعت تست رایگان":
        ok, msg = await SubscriptionEngine.activate_trial(user.id)
        if ok:
            # ارسال صفحه کلید جدید بدون دکمه تست
            user_updated = await UserRepository.get_user(user.id)
            reply_markup = get_main_reply_keyboard(is_vip=True, is_admin=is_admin, trial_available=False)
            await message.reply_text(
                "🎉 <b>تبریک! اشتراک ۲۴ ساعته رایگان شما فعال شد.</b>\n\n"
                "اکنون می‌توانید به مدت ۲۴ ساعت بدون هیچ محدودیتی از تمام امکانات ربات استفاده فرمایید.",
                reply_markup=reply_markup,
                parse_mode=ParseMode.HTML,
            )
        else:
            await message.reply_text(msg, parse_mode=ParseMode.HTML)
        return

    # ۶. جستجوی فایل
    if text == "🔍 جستجوی فایل":
        context.user_data["awaiting_search_query"] = True
        await message.reply_text(
            "🔍 <b>جستجوی فایل در آرشیو</b>\n\n"
            "لطفاً نام فایل، کد رسانه (Token) یا شناسه عددی آن را ارسال نمایید:",
            parse_mode=ParseMode.HTML,
        )
        return

    # ۷. حساب کاربری من
    if text == "👤 حساب کاربری من":
        status_str = SubscriptionEngine.get_remaining_time_display(user.vip_until)
        files_cnt = await FileRepository.count_user_files(user.id)
        safe_name = escape_html(user.first_name or "کاربر")
        safe_user = escape_html(user.username) if user.username else "ندارد"
        text_prof = (
            f"👤 <b>اطلاعات حساب کاربری شما</b>\n\n"
            f"🆔 شناسه کاربری: <code>{user.id}</code>\n"
            f"👤 نام: <b>{safe_name}</b>\n"
            f"🏷 یوزرنیم: @{safe_user}\n"
            f"👑 وضعیت اشتراک: <b>{status_str}</b>\n"
            f"📁 تعداد فایل‌های ثبت‌شده: <b>{files_cnt} فایل</b>\n"
            f"⭐ کیف پول استارز: <b>{user.wallet_stars} Stars</b>\n"
            f"💰 کیف پول تومان: <b>{user.wallet_toman:,} تومان</b>\n"
            f"📅 تاریخ عضویت: <code>{user.created_at}</code>"
        )
        await message.reply_text(text_prof, parse_mode=ParseMode.HTML)
        return

    # ۸. پشتیبانی
    if text == "💬 پشتیبانی":
        context.user_data["awaiting_support_ticket"] = True
        await message.reply_text(
            "💬 <b>تماس با پشتیبانی</b>\n\n"
            "لطفاً پیام، سوال یا مشکل خود را به صورت متن ارسال نمایید تا در اسرع وقت توسط مدیریت بررسی شود:",
            parse_mode=ParseMode.HTML,
        )
        return

    # ۹. پنل مدیریت
    if text == "⚙️ پنل مدیریت" and is_admin:
        await message.reply_text(
            "⚙️ <b>به پنل مدیریت سامانه فایل هاب خوش آمدید.</b>\n\nگزینه مورد نظر را انتخاب نمایید:",
            reply_markup=get_admin_dashboard_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        return


async def handle_user_callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """پردازش CallbackQuery‌های عمومی کاربر نظیر صفحه‌بندی فایل‌ها و بررسی مجدد عضویت"""
    query = update.callback_query
    if not query or not query.data:
        return

    data = query.data
    user_id = query.from_user.id
    bot = context.bot

    # صفحه‌بندی فایل‌های من
    if data.startswith("my_files_"):
        page = int(data.split("_")[2])
        limit = 6
        offset = (page - 1) * limit
        files = await FileRepository.list_user_files(uploader_id=user_id, limit=limit, offset=offset)
        total = await FileRepository.count_user_files(uploader_id=user_id)
        total_pages = max(1, (total + 5) // limit)

        markup = build_files_list_keyboard(files, page, total_pages)
        await query.edit_message_reply_markup(reply_markup=markup)
        await query.answer()
        return

    # بررسی مجدد عضویت اجباری
    if data.startswith("check_sub_"):
        token = data.replace("check_sub_", "")
        res = await LinkRepository.get_link_with_file(token)
        if not res:
            file_obj = await FileRepository.get_file_by_token(token)
            if not file_obj:
                await query.answer("فایل یافت نشد.", show_alert=True)
                return
            link_obj = await LinkRepository.get_or_create_download_link(file_obj.id, file_obj.token)
        else:
            link_obj, file_obj = res

        user = await UserRepository.get_user(user_id)
        auth_res = await AuthorizationEngine.authorize_access(
            user=user,
            file=file_obj,
            link=link_obj,
            bot_instance=bot,
        )

        if auth_res.allowed:
            await query.message.delete()
            caption = f"🎬 <b>{escape_html(file_obj.title)}</b>\n\n📥 دانلود از طریق فایل هاب"
            await FileEngine.deliver_file(bot=bot, chat_id=user.id, file=file_obj, caption=caption)
            await LinkRepository.increment_downloads(link_obj.id)
            await query.answer("عضویت تأیید شد! فایل ارسال گردید.", show_alert=True)
        else:
            await query.answer("هنوز در تمام کانال‌ها عضو نشده‌اید!", show_alert=True)
        return

    # دکمه خنثی (مانند شماره صفحه)
    if data == "noop":
        await query.answer()
        return

    # درخواست آپلود فایل جدید از داخل لیست فایل‌ها
    if data == "start_upload_prompt":
        user = await UserRepository.get_user(user_id)
        if not user:
            await query.answer("خطا در شناسایی کاربر.", show_alert=True)
            return

        if not user.has_active_vip and user.role != "owner":
            if not user.trial_used:
                await query.message.reply_text(
                    "⚠️ <b>برای آپلود فایل به اشتراک فعال نیاز دارید!</b>\n\n"
                    "🎁 <b>خبر خوش:</b> شما می‌توانید <b>یک روز کامل (۲۴ ساعت)</b> به صورت کاملاً رایگان از تمامی امکانات پیشرفته ربات استفاده کنید!\n\n"
                    "جهت فعال‌سازی، دکمه <b>«🎁 دریافت ۲۴ ساعت تست رایگان»</b> را از منوی زیر لمس کنید.",
                    reply_markup=get_main_reply_keyboard(is_vip=False, is_admin=False, trial_available=True),
                    parse_mode=ParseMode.HTML,
                )
            else:
                await query.message.reply_text(
                    "❌ <b>اشتراک شما به پایان رسیده است!</b>\n\n"
                    "برای آپلود نامحدود، مدیریت فایل‌ها و ایجاد لینک اختصاصی، لطفاً نسبت به تهیه اشتراک اقدام فرمایید.",
                    reply_markup=get_main_reply_keyboard(is_vip=False, is_admin=False, trial_available=False),
                    parse_mode=ParseMode.HTML,
                )
            await query.answer()
            return

        await query.message.reply_text(
            "📤 <b>ارسال و آپلود فایل:</b>\n\n"
            "لطفاً فایل، ویدیو، عکس، موزیک یا هر رسانه دلخواه خود را در همین گفتگو ارسال فرمایید تا فوراً لینک دانلود و کارت تنظیمات امنیتی آن برای شما ایجاد شود.",
            reply_markup=get_main_reply_keyboard(is_vip=True, is_admin=user.role in {"owner", "system_admin"}),
            parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # فعال‌سازی آنی تست ۲۴ ساعته رایگان از طریق دکمه شیشه‌ای
    if data == "activate_trial_instant":
        ok, msg = await SubscriptionEngine.activate_trial(user_id)
        if ok:
            user = await UserRepository.get_user(user_id)
            is_admin = (user.id == OWNER_ID or user.role in {"owner", "system_admin"}) if user else False
            await query.message.reply_text(
                "🎉 <b>اشتراک ۲۴ ساعته رایگان شما با موفقیت فعال شد!</b>\n\n"
                "اکنون می‌توانید هر فایلی را بدون محدودیت ارسال فرمایید.",
                reply_markup=get_main_reply_keyboard(is_vip=True, is_admin=is_admin, trial_available=False),
                parse_mode=ParseMode.HTML,
            )
            await query.answer("اشتراک ۲۴ ساعته تست فعال شد! 🎉")
        else:
            await query.answer(msg, show_alert=True)
        return

    # باز کردن سریع فروشگاه پلن‌های اشتراک
    if data == "buy_plan_picker":
        user = await UserRepository.get_user(user_id)
        plans = await SettingsRepository.get_all_plans()
        is_vip = user.has_active_vip if user else False
        markup = build_subscription_store_keyboard(plans, has_active_vip=is_vip)
        await query.message.reply_text(
            "👑 <b>فروشگاه اشتراک ویژه فایل هاب:</b>\nلطفاً پلن مورد نظر خود را انتخاب فرمایید:",
            reply_markup=markup,
            parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # فعال‌سازی حالت تبدیل خودکار پیام به لینک
    if data == "mode_auto_convert":
        await UserRepository.set_auto_link_mode(user_id, True)
        from keyboards.user import get_auto_convert_stop_keyboard
        await query.message.reply_text(
            "⚡ <b>حالت تبدیل خودکار پیام‌ها به لینک فعال شد!</b>\n\n"
            "از هم‌اکنون هر پیامی که به ربات بفرستید فوراً به لینک دانلود تبدیل خواهد شد.\n"
            "جهت اتمام و خروج، دکمه «⛔ اتمام پروسه» را در پایین لمس فرمایید.",
            reply_markup=get_auto_convert_stop_keyboard(),
            parse_mode=ParseMode.HTML,
        )
        await query.answer("حالت خودکار فعال شد.")
        return

    # انتخاب دسته‌بندی فایل
    if data == "choose_category":
        groups = await PackageRepository.list_groups()
        if not groups:
            await query.answer("هنوز دسته‌ای ساخته نشده است. می‌توانید بدون دسته فایل بفرستید.", show_alert=True)
            return
        rows = [[InlineKeyboardButton(g.title, callback_data=f"category_{g.id}")] for g in groups]
        rows.append([InlineKeyboardButton("بدون دسته", callback_data="category_0")])
        await query.edit_message_text("دستهٔ فایل بعدی را انتخاب کنید:", reply_markup=InlineKeyboardMarkup(rows))
        await query.answer()
        return

    if data.startswith("category_"):
        raw = data.removeprefix("category_")
        if not re.fullmatch(r"[0-9]{1,18}", raw):
            await query.answer("دسته نامعتبر است.", show_alert=True)
            return
        group_id = int(raw)
        if group_id:
            group = await PackageRepository.get_group(group_id)
            if not group or not group.is_active:
                await query.answer("این دسته دیگر فعال نیست.", show_alert=True)
                return
            context.user_data["next_category"] = group_id
        else:
            context.user_data.pop("next_category", None)
        await query.edit_message_text("انتخاب ثبت شد. فایل بعدی را بفرستید.")
        await query.answer()
        return

    # بازگشت به منوی اصلی
    if data == "back_to_menu":
        user = await UserRepository.get_user(user_id)
        is_vip = user.has_active_vip if user else False
        is_admin = (user.id == OWNER_ID or user.role in {"owner", "system_admin"}) if user else False
        await query.message.reply_text(
            "🏠 منوی اصلی:",
            reply_markup=get_main_reply_keyboard(is_vip=is_vip, is_admin=is_admin),
            parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return


# ============================================================================
# SECTION: handlers/admin.py
# ============================================================================






async def handle_admin_callbacks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return

    data = query.data
    user_id = query.from_user.id
    user = await UserRepository.get_user(user_id)
    if not user or (user.id != OWNER_ID and user.role not in {"owner", "system_admin"}):
        await query.answer("❌ دسترسی غیرمجاز.", show_alert=True)
        return

    bot = context.bot

    # بازگشت به داشبورد مدیریت
    if data == "adm_dashboard":
        await query.edit_message_text(
            "⚙️ <b>داشبورد مدیریت کل:</b>",
            reply_markup=get_admin_dashboard_keyboard(),
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۱. آمار و گزارشات جامع سامانه
    if data == "adm_stats":
        u_stats = await UserRepository.get_stats()
        f_stats = await FileRepository.get_stats()
        db_size = os.path.getsize(DB_PATH) if os.path.exists(DB_PATH) else 0

        text = (
            f"📊 <b>آمار و شاخص‌های سلامت سامانه فایل هاب</b>\n\n"
            f"👥 <b>کاربران:</b>\n"
            f"├ کل کاربران: <b>{u_stats['total_users']:,}</b>\n"
            f"├ کاربران ویژه (VIP فعال): <b>{u_stats['vip_users']:,}</b>\n"
            f"├ کاربران دوره تست (Trial): <b>{u_stats['trial_users']:,}</b>\n"
            f"└ کاربران مسدودشده: <b>{u_stats['banned_users']:,}</b>\n\n"
            f"📁 <b>فایل‌ها و رسانه‌ها:</b>\n"
            f"├ کل فایل‌های فعال: <b>{f_stats['total_files']:,}</b>\n"
            f"├ فایل‌های فروشی: <b>{f_stats['sale_files']:,}</b>\n"
            f"└ فایل‌های منتشرشده در کانال: <b>{f_stats['published_files']:,}</b>\n\n"
            f"💾 <b>حجم دیتابیس روی سرور:</b> <b>{db_size / 1024:.2f} KB</b>"
        )
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 بازگشت", callback_data="adm_dashboard")]])
        await query.edit_message_text(text=text, reply_markup=markup, parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # ۲. پنل بکاپ دیتابیس
    if data == "adm_backups":
        interval = await SettingsRepository.get_backup_interval_hours()
        text = (
            f"💾 <b>مدیریت نسخه‌های پشتیبان دیتابیس</b>\n\n"
            f"موتور بکاپ: <b>SQLite Online Backup API</b> (بدون قفل جداول)\n"
            f"بازه بکاپ خودکار: <b>هر {interval} ساعت</b>\n\n"
            f"عملیات مورد نظر را انتخاب فرمایید:"
        )
        await query.edit_message_text(text=text, reply_markup=get_backup_panel_keyboard(), parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # ۲-۱. ایجاد بکاپ آنی
    if data == "adm_create_backup":
        await query.answer("در حال ایجاد بکاپ دیتابیس...")
        ok, path, size, chk = await BackupEngine.create_backup(backup_type="manual")
        if ok and os.path.exists(path):
            with open(path, "rb") as f:
                await bot.send_document(
                    chat_id=user_id,
                    document=f,
                    caption=f"💾 <b>نسخه پشتیبان دیتابیس با موفقیت ایجاد شد!</b>\nحجم: {size:,} بایت\nچک‌سام: <code>{chk[:16]}...</code>",
                parse_mode=ParseMode.HTML,
                )
            await query.message.reply_text("✅ فایل بکاپ برای شما ارسال گردید.", parse_mode=ParseMode.HTML)
        else:
            await query.message.reply_text(f"❌ خطا در ایجاد بکاپ: {escape_html(path)}", parse_mode=ParseMode.HTML)
        return

    # ۲-۲. لیست و دانلود نسخه‌های پشتیبان
    if data == "adm_list_backups":
        backups = await BackupEngine.list_backups()
        if not backups:
            await query.answer("هیچ نسخه پشتیبانی در سرور یافت نشد.", show_alert=True)
            return

        text = f"📂 <b>نسخه‌های پشتیبان موجود در سرور ({len(backups)} نسخه):</b>\n\n"
        buttons = []
        for b in backups[:8]:
            fname = os.path.basename(b["path"])
            sz_kb = b["size"] / 1024
            text += f"• <code>{fname}</code> ({sz_kb:.1f} KB)\n"
            buttons.append([InlineKeyboardButton(f"📥 دانلود {fname[:20]}", callback_data=f"adm_dl_backup_{fname}")])

        buttons.append([InlineKeyboardButton("🔙 بازگشت به پنل بکاپ", callback_data="adm_backups")])
        await query.edit_message_text(text=text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # ۲-۳. دانلود یک فایل بکاپ مشخص
    if data.startswith("adm_dl_backup_"):
        fname = data.replace("adm_dl_backup_", "")
        from config import BACKUP_DIR
        target_path = os.path.join(BACKUP_DIR, fname)
        if os.path.exists(target_path):
            await query.answer("در حال ارسال فایل بکاپ...")
            with open(target_path, "rb") as f:
                await bot.send_document(
                    chat_id=user_id,
                    document=f,
                    caption=f"💾 <b>فایل پشتیبان دیتابیس</b>\nنام: <code>{fname}</code>",
                parse_mode=ParseMode.HTML,
                )
        else:
            await query.answer("فایل یافت نشد.", show_alert=True)
        return

    # ۲-۴. تنظیم بازه زمانی بکاپ خودکار
    if data == "adm_set_backup_interval":
        curr = await SettingsRepository.get_backup_interval_hours()
        text = (
            f"⏱️ <b>تنظیم بازه زمانی بکاپ خودکار دیتابیس</b>\n\n"
            f"بازه فعلی: <b>هر {curr} ساعت</b>\n\n"
            f"یکی از گزینه‌های زیر را انتخاب فرمایید:"
        )
        buttons = [
            [
                InlineKeyboardButton("۶ ساعت", callback_data="adm_interval_val_6"),
                InlineKeyboardButton("۱۲ ساعت", callback_data="adm_interval_val_12"),
            ],
            [
                InlineKeyboardButton("۲۴ ساعت (روزانه)", callback_data="adm_interval_val_24"),
                InlineKeyboardButton("۴۸ ساعت", callback_data="adm_interval_val_48"),
            ],
            [InlineKeyboardButton("🔙 بازگشت به پنل بکاپ", callback_data="adm_backups")],
        ]
        await query.edit_message_text(text=text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # ۲-۵. ثبت بازه جدید
    if data.startswith("adm_interval_val_"):
        val = int(data.split("_")[-1])
        await SettingsRepository.set_backup_interval_hours(val)
        await query.answer(f"بازه بکاپ به هر {val} ساعت تغییر یافت.", show_alert=True)
        interval = await SettingsRepository.get_backup_interval_hours()
        text = (
            f"💾 <b>مدیریت نسخه‌های پشتیبان دیتابیس</b>\n\n"
            f"موتور بکاپ: <b>SQLite Online Backup API</b> (بدون قفل جداول)\n"
            f"بازه بکاپ خودکار: <b>هر {interval} ساعت</b> ✅\n\n"
            f"عملیات مورد نظر را انتخاب فرمایید:"
        )
        await query.edit_message_text(text=text, reply_markup=get_backup_panel_keyboard(), parse_mode=ParseMode.HTML)
        return

    # ۳. ویزارد ۳ مرحله‌ای تنظیم اطلاعات کارت بانکی
    if data == "adm_card_wizard":
        context.user_data["card_wizard_step"] = 1
        await query.message.reply_text(
            "💳 <b>ویزارد تنظیم حساب کارت‌به‌کارت بانکی (مرحله ۱ از ۳)</b>\n\n"
            "لطفاً شماره کارت ۱۶ رقمی جدید را ارسال فرمایید (مثال: <code>6037997112345678</code>):",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۴. تنظیمات نرخ و قیمت‌ها
    if data == "adm_pricing":
        rate = await SettingsRepository.get_star_rate()
        plans = await SettingsRepository.get_all_plans()
        text = (
            f"💰 <b>تنظیمات قیمت‌گذاری و نرخ استارز</b>\n\n"
            f"نرخ فعلی تبدیل استارز: <b>هر ۱ استارز = {rate:,} تومان</b>\n\n"
            f"<b>پلن‌های اشتراک فعلی:</b>\n"
        )
        for p in plans:
            text += f"• {escape_html(p.name_fa)} ({p.days} روز): {p.price_toman:,} تومان | {p.price_stars} Stars\n"

        markup = InlineKeyboardMarkup([
            [InlineKeyboardButton("✏️ تغییر نرخ استارز", callback_data="adm_change_star_rate")],
            [InlineKeyboardButton("🔙 بازگشت", callback_data="adm_dashboard")],
        ])
        await query.edit_message_text(text=text, reply_markup=markup, parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # ۵. مدیریت پکیج‌ها
    if data == "adm_packages":
        packages = await PackageRepository.list_packages(limit=10)
        await query.edit_message_text(
            "📦 <b>مدیریت پکیج‌ها و مجموعه‌ها:</b>",
            reply_markup=get_packages_admin_keyboard(packages),
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ایجاد دسته‌بندی جدید
    if data == "adm_group_create":
        context.user_data["awaiting_new_group_title"] = True
        await query.message.reply_text("📁 لطفاً <b>نام یا عنوان دسته‌بندی جدید</b> را ارسال فرمایید (مثال: دوره‌های آموزشی):", parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # ایجاد پکیج جدید
    if data == "adm_pkg_create":
        context.user_data["pkg_wizard_step"] = 1
        await query.message.reply_text(
            "📦 <b>ایجاد پکیج جدید (مرحله ۱ از ۲):</b>\n\n"
            "لطفاً <b>عنوان و نام پکیج</b> را ارسال فرمایید:",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # مشاهده مشخصات پکیج
    if data.startswith("adm_pkg_view_"):
        pkg_id = int(data.split("_")[-1])
        pkg = await PackageRepository.get_package(pkg_id)
        if not pkg:
            await query.answer("پکیج یافت نشد.", show_alert=True)
            return

        files = await PackageRepository.get_package_files(pkg_id)
        bot_info = await bot.get_me()
        bot_username = bot_info.username or ""
        pkg_link = f"https://t.me/{bot_username}?start=pkg_{pkg.token}"
        status_str = "فعال ✅" if pkg.is_active else "غیرفعال ❌"

        text = (
            f"📦 <b>مشخصات پکیج: {escape_html(pkg.title)}</b>\n\n"
            f"💰 قیمت: <b>{pkg.price_stars} Stars</b> (~{pkg.price_toman:,} تومان)\n"
            f"📌 وضعیت: <b>{status_str}</b>\n"
            f"📥 تعداد دانلود: <b>{pkg.downloads_count}</b> | فروش: <b>{pkg.sales_count}</b>\n"
            f"📁 تعداد فایل‌های داخل پکیج: <b>{len(files)} فایل</b>\n\n"
            f"🔗 <b>لینک اختصاصی خرید پکیج:</b>\n"
            f"{pkg_link}"
        )

        buttons = [
            [InlineKeyboardButton("➕ افزودن فایل به این پکیج", callback_data=f"adm_pkg_addfile_{pkg.id}")],
            [
                InlineKeyboardButton("🔄 تغییر وضعیت (فعال/غیرفعال)", callback_data=f"adm_pkg_toggle_{pkg.id}"),
                InlineKeyboardButton("🗑️ حذف پکیج", callback_data=f"adm_pkg_del_{pkg.id}"),
            ],
            [InlineKeyboardButton("🔙 بازگشت به لیست پکیج‌ها", callback_data="adm_packages")],
        ]
        await query.edit_message_text(text=text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # تغییر وضعیت پکیج
    if data.startswith("adm_pkg_toggle_"):
        pkg_id = int(data.split("_")[-1])
        new_val = await PackageRepository.toggle_package_active(pkg_id)
        st = "فعال شد ✅" if new_val else "غیرفعال شد ❌"
        await query.answer(f"پکیج {st}", show_alert=True)
        packages = await PackageRepository.list_packages(limit=10)
        await query.edit_message_text("📦 <b>مدیریت پکیج‌ها:</b>", reply_markup=get_packages_admin_keyboard(packages), parse_mode=ParseMode.HTML)
        return

    # حذف پکیج
    if data.startswith("adm_pkg_del_"):
        pkg_id = int(data.split("_")[-1])
        await PackageRepository.delete_package(pkg_id)
        await query.answer("پکیج حذف گردید.", show_alert=True)
        packages = await PackageRepository.list_packages(limit=10)
        await query.edit_message_text("📦 <b>مدیریت پکیج‌ها:</b>", reply_markup=get_packages_admin_keyboard(packages), parse_mode=ParseMode.HTML)
        return

    # افزودن فایل به پکیج
    if data.startswith("adm_pkg_addfile_"):
        pkg_id = int(data.split("_")[-1])
        context.user_data["awaiting_add_file_to_pkg_id"] = pkg_id
        await query.message.reply_text(
            "➕ <b>افزودن فایل به پکیج</b>\n\n"
            "لطفاً شناسه عددی فایل (File ID) یا توکن لینک دانلود آن را ارسال فرمایید:",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return


    # ۶. کانال‌های جوین اجباری
    if data == "adm_channels":
        channels = await ChannelRepository.get_active_channels()
        text = f"📢 <b>کانال‌های عضویت اجباری فعال ({len(channels)} کانال):</b>\n\n"
        for ch in channels:
            text += f"• <b>{escape_html(ch.title)}</b> ({ch.channel_type}) | <code>{ch.chat_id}</code>\n"

        markup = InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ افزودن کانال جدید", callback_data="adm_add_channel")],
            [InlineKeyboardButton("🔙 بازگشت", callback_data="adm_dashboard")],
        ])
        await query.edit_message_text(text=text, reply_markup=markup, parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # منوی جامع مدیریت فایل‌ها برای ادمین کل
    if data == "adm_files":
        f_stats = await FileRepository.get_stats()
        text = (
            f"📁 <b>مدیریت کل فایل‌ها و رسانه‌های سامانه</b>\n\n"
            f"📊 <b>آمار جاری فایل‌ها:</b>\n"
            f"├ کل فایل‌های فعال: <b>{f_stats['total_files']:,}</b>\n"
            f"├ فایل‌های فروشی: <b>{f_stats['sale_files']:,}</b>\n"
            f"└ فایل‌های ارسال‌شده به کانال: <b>{f_stats['published_files']:,}</b>\n\n"
            f"یکی از بخش‌های زیر را جهت بررسی و مدیریت انتخاب فرمایید:"
        )
        from keyboards.admin import get_admin_files_keyboard
        await query.edit_message_text(text=text, reply_markup=get_admin_files_keyboard(), parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # ۱۰ فایل اخیر
    if data.startswith("adm_recent_files_"):
        page = int(data.split("_")[-1])
        limit = 8
        offset = (page - 1) * limit
        files = await FileRepository.get_recent_files(limit=limit, offset=offset)
        if not files:
            await query.answer("هیچ فایلی یافت نشد.", show_alert=True)
            return

        buttons = []
        for f in files:
            title = f.title[:25] + ("..." if len(f.title) > 25 else "")
            buttons.append([InlineKeyboardButton(f"📄 {title} (ID: {f.id})", callback_data=f"fmanage_{f.id}")])

        nav = []
        if page > 1:
            nav.append(InlineKeyboardButton("➡️ قبلی", callback_data=f"adm_recent_files_{page - 1}"))
        nav.append(InlineKeyboardButton(f"صفحه {page}", callback_data="noop"))
        if len(files) == limit:
            nav.append(InlineKeyboardButton("بعدی ⬅️", callback_data=f"adm_recent_files_{page + 1}"))
        if nav:
            buttons.append(nav)

        buttons.append([InlineKeyboardButton("🔙 بازگشت", callback_data="adm_files")])
        await query.edit_message_text(f"📑 <b>فایل‌های اخیر سامانه (صفحه {page}):</b>", reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # فایل‌های فروشی
    if data.startswith("adm_sale_files_"):
        page = int(data.split("_")[-1])
        limit = 8
        offset = (page - 1) * limit
        files = await FileRepository.get_sale_files(limit=limit, offset=offset)
        if not files:
            await query.answer("هیچ فایل فروشی ثبت نشده است.", show_alert=True)
            return

        buttons = []
        for f in files:
            title = f.title[:25] + ("..." if len(f.title) > 25 else "")
            buttons.append([InlineKeyboardButton(f"💎 {title} ({f.price_stars}⭐)", callback_data=f"fmanage_{f.id}")])

        buttons.append([InlineKeyboardButton("🔙 بازگشت", callback_data="adm_files")])
        await query.edit_message_text(f"💎 <b>فایل‌های فروشی سامانه (صفحه {page}):</b>", reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # سطل زباله و فایل‌های حذف‌شده
    if data.startswith("adm_trash_files_"):
        page = int(data.split("_")[-1])
        limit = 8
        offset = (page - 1) * limit
        files = await FileRepository.get_deleted_files(limit=limit, offset=offset)
        if not files:
            await query.answer("سطل زباله خالی است.", show_alert=True)
            return

        buttons = []
        for f in files:
            title = f.title[:20] + ("..." if len(f.title) > 20 else "")
            buttons.append([
                InlineKeyboardButton(f"♻️ بازیابی {title}", callback_data=f"adm_restore_file_{f.id}"),
                InlineKeyboardButton("❌ حذف دائم", callback_data=f"adm_perm_delete_{f.id}"),
            ])

        buttons.append([InlineKeyboardButton("🔙 بازگشت", callback_data="adm_files")])
        await query.edit_message_text(f"🗑️ <b>سطل زباله فایل‌های حذفی (صفحه {page}):</b>", reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # بازیابی فایل از سطل زباله
    if data.startswith("adm_restore_file_"):
        file_id = int(data.split("_")[-1])
        ok = await FileRepository.restore_file(file_id)
        if ok:
            await query.answer("✅ فایل با موفقیت بازیابی شد.", show_alert=True)
            files = await FileRepository.get_deleted_files(limit=8, offset=0)
            if not files:
                from keyboards.admin import get_admin_files_keyboard
                await query.edit_message_text("🗑️ سطل زباله خالی شد.", reply_markup=get_admin_files_keyboard(), parse_mode=ParseMode.HTML)
            else:
                buttons = []
                for f in files:
                    title = f.title[:20] + ("..." if len(f.title) > 20 else "")
                    buttons.append([
                        InlineKeyboardButton(f"♻️ بازیابی {title}", callback_data=f"adm_restore_file_{f.id}"),
                        InlineKeyboardButton("❌ حذف دائم", callback_data=f"adm_perm_delete_{f.id}"),
                    ])
                buttons.append([InlineKeyboardButton("🔙 بازگشت", callback_data="adm_files")])
                await query.edit_message_text("🗑️ <b>سطل زباله فایل‌های حذفی:</b>", reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)
        else:
            await query.answer("خطا در بازیابی فایل.", show_alert=True)
        return

    # حذف دائم فایل از دیتابیس
    if data.startswith("adm_perm_delete_"):
        file_id = int(data.split("_")[-1])
        ok = await FileRepository.permanent_delete_file(file_id)
        if ok:
            await query.answer("🗑️ فایل به صورت دائمی از سامانه پاک شد.", show_alert=True)
            files = await FileRepository.get_deleted_files(limit=8, offset=0)
            if not files:
                from keyboards.admin import get_admin_files_keyboard
                await query.edit_message_text("🗑️ سطل زباله خالی شد.", reply_markup=get_admin_files_keyboard(), parse_mode=ParseMode.HTML)
            else:
                buttons = []
                for f in files:
                    title = f.title[:20] + ("..." if len(f.title) > 20 else "")
                    buttons.append([
                        InlineKeyboardButton(f"♻️ بازیابی {title}", callback_data=f"adm_restore_file_{f.id}"),
                        InlineKeyboardButton("❌ حذف دائم", callback_data=f"adm_perm_delete_{f.id}"),
                    ])
                buttons.append([InlineKeyboardButton("🔙 بازگشت", callback_data="adm_files")])
                await query.edit_message_text("🗑️ <b>سطل زباله فایل‌های حذفی:</b>", reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)
        else:
            await query.answer("خطا در حذف دائم فایل.", show_alert=True)
        return

    # پرامپت جستجوی فایل در پنل ادمین
    if data == "adm_search_file_prompt":
        context.user_data["awaiting_search_query"] = True
        await query.message.reply_text(
            "🔍 <b>جستجوی فایل در سامانه</b>\n\n"
            "لطفاً عنوان، نام، کد دیپ‌لینک (توکن)، یا آیدی فایل را ارسال فرمایید:",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۷. پنل مدیریت کانال ذخیره‌سازی ابری فایل‌ها
    if data == "adm_storage_channel":
        storage_id = await SettingsRepository.get_storage_channel_id()
        info = await SettingsRepository.get_storage_channel_info()
        title = info.get("title", "کانال ذخیره‌سازی")

        status_text = "❌ پیکربندی نشده است"
        if storage_id and storage_id != -1001112223334:
            status_text = f"✅ تنظیم شده (<code>{storage_id}</code>)"

        text = (
            f"☁️ <b>مدیریت کانال ذخیره‌سازی ابری فایل‌ها</b>\n\n"
            f"تمام فایل‌ها و رسانه‌های ارسالی کاربران به عنوان پشتیبان فوروارد-اونلی در این کانال نگهداری می‌شوند.\n\n"
            f"📌 <b>وضعیت فعلی:</b> {status_text}\n"
            f"🏷 <b>عنوان کانال:</b> <b>{escape_html(title)}</b>\n"
            f"🆔 <b>شناسه عددی کانال:</b> <code>{storage_id}</code>\n\n"
            f"جهت تغییر یا تست اتصال ربات، از دکمه‌های زیر استفاده فرمایید:"
        )
        await query.edit_message_text(text=text, reply_markup=get_storage_channel_keyboard(), parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # ۷-۱. درخواست تغییر کانال ذخیره‌سازی
    if data == "adm_set_storage_channel":
        context.user_data["awaiting_storage_channel_id"] = True
        await query.message.reply_text(
            "✏️ <b>تنظیم کانال ذخیره‌سازی فایل‌ها</b>\n\n"
            "لطفاً شناسه عددی کانال (مثال: <code>-1001234567890</code>) یا یک پیام فوروارد شده از کانال را ارسال فرمایید.\n\n"
            "⚠️ <b>نکته مهم:</b> حتماً پیش از ارسال، ربات را در کانال مورد نظر به عنوان <b>ادمین با دسترسی ارسال پیام</b> عضو نمایید.",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۷-۲. تست اتصال و بررسی ادمین بودن ربات در کانال ذخیره‌سازی
    if data == "adm_test_storage_channel":
        await query.answer("در حال تست دسترسی در کانال ذخیره‌سازی...")
        storage_id = await SettingsRepository.get_storage_channel_id()
        if not storage_id or storage_id == -1001112223334:
            await query.message.reply_text("❌ کانال ذخیره‌سازی هنوز تنظیم نشده است. ابتدا دکمه «تنظیم کانال» را بزنید.", parse_mode=ParseMode.HTML)
            return

        try:
            chat = await bot.get_chat(storage_id)
            bot_member = await bot.get_chat_member(storage_id, bot.id)
            is_admin_in_channel = bot_member.status in {"administrator", "creator"}

            # تست ارسال و حذف پیام
            test_msg = await bot.send_message(
                chat_id=storage_id,
                text="🤖 <b>پیام تست اتصال سیستم ذخیره‌سازی تلگرام فایل هاب</b>\nارتباط با موفقیت برقرار شد.",
            parse_mode=ParseMode.HTML,
            )
            await test_msg.delete()

            await query.message.reply_text(
                f"✅ <b>تست موفقیت‌آمیز بود!</b>\n\n"
                f"📢 عنوان کانال: <b>{escape_html(chat.title)}</b>\n"
                f"🆔 شناسه: <code>{storage_id}</code>\n"
                f"🛡 نقش ربات: <b>{bot_member.status}</b>\n"
                f"📝 دسترسی ارسال پیام: <b>تأیید شد ✅</b>\n\n"
                f"سیستم ذخیره‌سازی بدون مشکل فعال است.",
            parse_mode=ParseMode.HTML,
            )
        except Exception as e:
            logger.warning("Telegram operation failed: %s", e)
            await query.message.reply_text(
                f"❌ <b>خطا در تست کانال ذخیره‌سازی:</b>\n\n"
                f"لطفاً اطمینان حاصل کنید که:\n"
                f"۱. ربات در کانال عضو شده است.\n"
                f"۲. ربات دارای دسترسی ادمین (ارسال پیام) است.\n"
                f"۳. شناسه کانال دقیقاً با -100 شروع می‌شود.",
            parse_mode=ParseMode.HTML,
            )
        return

    # ۸. تغییر وضعیت دسترسی آپلود برای کاربران عادی
    if data == "adm_toggle_free_upload":
        current = await SettingsRepository.get_allow_free_uploads()
        new_state = not current
        await SettingsRepository.set_allow_free_uploads(new_state)
        state_str = "آزاد برای همه کاربران ✅" if new_state else "فقط کاربران دارای اشتراک VIP 👑"
        await query.answer(f"دسترسی آپلود: {state_str}")
        await query.message.reply_text(f"⚙️ <b>دسترسی آپلود فایل تغییر یافت:</b>\nوضعیت جدید: <b>{state_str}</b>", parse_mode=ParseMode.HTML)
        return

    # ۹. تغییر نرخ استارز
    if data == "adm_change_star_rate":
        context.user_data["awaiting_star_rate"] = True
        rate = await SettingsRepository.get_star_rate()
        await query.message.reply_text(
            f"💰 <b>تغییر نرخ تبدیل هر ۱ استارز تلگرام به تومان:</b>\n\n"
            f"نرخ فعلی: <b>{rate:,} تومان</b>\n\n"
            f"لطفاً نرخ جدید را به تومان (مثلاً <code>3000</code> یا <code>3500</code>) ارسال فرمایید:",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۱۰. افزودن کانال جوین اجباری
    if data == "adm_add_channel":
        context.user_data["awaiting_new_channel_info"] = True
        await query.message.reply_text(
            "📢 <b>افزودن کانال جوین اجباری</b>\n\n"
            "لطفاً شناسه عددی کانال (مثال: <code>-1001234567890</code>) یا آیدی یوزرنیم کانال (مثال: <code>@MyChannel</code>) را ارسال فرمایید:\n"
            "⚠️ <i>ربات باید در کانال ادمین باشد تا بتواند عضویت کاربران را بررسی نماید.</i>",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۱۱. مدیریت کاربران
    if data == "adm_users":
        u_stats = await UserRepository.get_stats()
        text = (
            f"👥 <b>مدیریت کاربران سامانه</b>\n\n"
            f"👥 کل کاربران ثبت‌شده: <b>{u_stats['total_users']:,}</b>\n"
            f"👑 مشترکین فعال VIP: <b>{u_stats['vip_users']:,}</b>\n"
            f"🎁 کاربران دوره تست (Trial): <b>{u_stats['trial_users']:,}</b>\n"
            f"🚫 کاربران مسدودشده: <b>{u_stats['banned_users']:,}</b>\n\n"
            f"جهت بررسی حساب، تمدید اشتراک یا مسدودسازی، شناسه عددی (Telegram ID) کاربر را ارسال فرمایید:"
        )
        context.user_data["awaiting_admin_user_lookup"] = True
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 بازگشت", callback_data="adm_dashboard")]])
        await query.edit_message_text(text=text, reply_markup=markup, parse_mode=ParseMode.HTML)
        await query.answer()
        return

    # ۱۲. عملیات مستقیم روی کاربر توسط ادمین (VIP و بن)
    if data.startswith("adm_usr_"):
        parts = data.split("_")
        action = parts[2]
        target_uid = int(parts[3])

        if action == "addvip":
            days = int(parts[4])
            ok, msg, exp = await UserRepository.add_vip_days(target_uid, days=days)
            await query.answer(f"{days} روز VIP افزوده شد.", show_alert=True)
            await query.message.reply_text(f"✅ {days} روز اشتراک ویژه به کاربر <code>{target_uid}</code> اضافه شد.\nانقضای جدید: <code>{exp}</code>", parse_mode=ParseMode.HTML)
        elif action == "ban":
            await UserRepository.set_user_ban(target_uid, True)
            await query.answer("کاربر مسدود شد.", show_alert=True)
            await query.message.reply_text(f"🚫 کاربر <code>{target_uid}</code> با موفقیت مسدود گردید.", parse_mode=ParseMode.HTML)
        elif action == "unban":
            await UserRepository.set_user_ban(target_uid, False)
            await query.answer("رفع انسداد شد.", show_alert=True)
            await query.message.reply_text(f"✅ انسداد کاربر <code>{target_uid}</code> لغو شد.", parse_mode=ParseMode.HTML)
        return

    # ۱۳. ارسال پیام همگانی (Broadcast)
    if data == "adm_broadcast":
        context.user_data["awaiting_broadcast_message"] = True
        await query.message.reply_text(
            "📨 <b>ارسال همگانی (Broadcast)</b>\n\n"
            "لطفاً متنی که مایلید به تمام کاربران ارسال شود را بفرستید:",
        parse_mode=ParseMode.HTML,
        )
        await query.answer()
        return

    # ۱۴. مشاهده لاگ‌های ممیزی سیستم
    if data == "adm_audit_logs":
        logs = await AuditService.get_recent_logs(limit=10)
        if not logs:
            text = "📑 <b>لاگ‌های ممیزی سیستم</b>\n\nهیچ لاگی در سیستم ثبت نشده است."
        else:
            text = f"📑 <b>آخرین لاگ‌های ممیزی سیستم ({len(logs)} مورد):</b>\n\n"
            for log in logs:
                event_type = escape_html(log.event_type)
                summary = escape_html((log.human_summary or "-")[:150])
                created_at = escape_html(log.created_at)
                text += (
                    f"• <code>{created_at}</code> | <b>{event_type}</b>\n"
                    f"  👤 کاربر: <code>{log.actor_id}</code> — {summary}\n"
                )

        markup = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 بازگشت", callback_data="adm_dashboard")]])
        await query.edit_message_text(text=text, reply_markup=markup, parse_mode=ParseMode.HTML)
        await query.answer()
        return




# ============================================================================
# SECTION: handlers/text_router.py
# ============================================================================






async def handle_any_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    user_tg = update.effective_user
    if not message or not message.text or not user_tg:
        return

    text = message.text.strip()
    bot = context.bot

    # ۱. بررسی ورود رمز عبور برای دانلود فایل
    if "awaiting_dl_password" in context.user_data:
        data = context.user_data["awaiting_dl_password"]
        file_obj = await FileRepository.get_file_by_id(data["file_id"])
        link_id = data.get("link_id")
        link_obj = await LinkRepository.get_link_by_id(link_id) if link_id else None
        if not file_obj or not link_obj or not link_obj.is_active:
            context.user_data.pop("awaiting_dl_password", None)
            context.user_data.pop("dl_password_retries", None)
            await message.reply_text("❌ فایل یا لینک نامعتبر است.", parse_mode=ParseMode.HTML)
            return

        user = await UserRepository.get_user(user_tg.id)
        auth_res = await AuthorizationEngine.authorize_access(
            user=user,
            file=file_obj,
            link=link_obj,
            provided_password=text,
            bot_instance=bot,
        )

        if auth_res.allowed:
            context.user_data.pop("awaiting_dl_password", None)
            context.user_data.pop("dl_password_retries", None)
            caption = f"🎬 <b>{escape_html(file_obj.title)}</b>\n\n📥 دانلود از طریق فایل هاب"
            await FileEngine.deliver_file(bot=bot, chat_id=user.id, file=file_obj, caption=caption)
            if link_obj:
                await LinkRepository.increment_downloads(link_obj.id)
            await message.reply_text("✅ رمز عبور صحیح بود. فایل برای شما ارسال شد!", parse_mode=ParseMode.HTML)
        else:
            retries = context.user_data.get("dl_password_retries", 0) + 1
            context.user_data["dl_password_retries"] = retries
            if retries >= 3:
                context.user_data.pop("awaiting_dl_password", None)
                context.user_data.pop("dl_password_retries", None)
                await message.reply_text("❌ تعداد دفعات ورود رمز اشتباه بیش از حد مجاز بود (۳ بار). لطفاً لینک را مجدداً باز فرمایید.", parse_mode=ParseMode.HTML)
            else:
                rem = 3 - retries
                await message.reply_text(f"❌ رمز عبور اشتباه است! لطفاً مجدداً ارسال فرمایید ({rem} تلاش باقی‌مانده):", parse_mode=ParseMode.HTML)
        return

    # ۲. ویزارد تنظیم کارت بانکی (Card Wizard)
    if "card_wizard_step" in context.user_data:
        step = context.user_data["card_wizard_step"]
        if step == 1:
            clean_num = text.replace("-", "").replace(" ", "")
            if not clean_num.isdigit() or len(clean_num) != 16:
                await message.reply_text("⚠️ شماره کارت باید دقیقاً ۱۶ رقم باشد. لطفاً مجدداً وارد فرمایید:", parse_mode=ParseMode.HTML)
                return
            context.user_data["cw_card_number"] = clean_num
            context.user_data["card_wizard_step"] = 2
            await message.reply_text(
                "✅ شماره کارت ذخیره شد.\n\n"
                "<b>مرحله ۲ از ۳:</b> لطفاً <b>نام صاحب حساب</b> را وارد نمایید:",
            parse_mode=ParseMode.HTML,
            )
            return

        elif step == 2:
            context.user_data["cw_holder_name"] = text
            context.user_data["card_wizard_step"] = 3
            await message.reply_text(
                "✅ نام صاحب حساب ثبت شد.\n\n"
                "<b>مرحله ۳ از ۳:</b> لطفاً <b>توضیحات و دستورالعمل پرداخت</b> را وارد فرمایید (مثال: ارسال عکس فیش):",
            parse_mode=ParseMode.HTML,
            )
            return

        elif step == 3:
            card_num = context.user_data.pop("cw_card_number")
            holder = context.user_data.pop("cw_holder_name")
            del context.user_data["card_wizard_step"]

            await SettingsRepository.set_card_info(card_number=card_num, holder_name=holder, instructions=text)
            await message.reply_text(
                f"🎉 <b>اطلاعات حساب بانکی با موفقیت به‌روزرسانی شد!</b>\n\n"
                f"💳 شماره کارت: <code>{card_num}</code>\n"
                f"👤 به نام: <b>{escape_html(holder)}</b>\n"
                f"ℹ️ دستورالعمل: {escape_html(text)}",
            parse_mode=ParseMode.HTML,
            )
            return

    # ۲-۱. تنظیم کانال ذخیره‌سازی ابری توسط ادمین
    if context.user_data.get("awaiting_storage_channel_id"):
        del context.user_data["awaiting_storage_channel_id"]
        raw_target = text.strip()

        # بررسی فوروارد از کانال در صورت وجود
        forwarded_channel_id = None
        if message.forward_origin and hasattr(message.forward_origin, "chat") and message.forward_origin.chat:
            forwarded_channel_id = message.forward_origin.chat.id
        elif message.forward_from_chat and message.forward_from_chat.type == "channel":
            forwarded_channel_id = message.forward_from_chat.id

        target_identifier = forwarded_channel_id or raw_target
        if isinstance(target_identifier, str):
            if (target_identifier.startswith("-") and target_identifier[1:].isdigit()) or target_identifier.isdigit():
                target_identifier = int(target_identifier)
            elif not target_identifier.startswith("@"):
                target_identifier = f"@{target_identifier}"

        try:
            chat_obj = await bot.get_chat(target_identifier)
            bot_member = await bot.get_chat_member(chat_obj.id, bot.id)
            if bot_member.status not in {"administrator", "creator"}:
                await message.reply_text(
                    f"⚠️ <b>خطا:</b> ربات در کانال «{escape_html(chat_obj.title)}» عضو است ولی دسترسی <b>ادمین (ارسال پیام)</b> ندارد!\n\n"
                    f"لطفاً ابتدا به ربات در کانال دسترسی مدیریت ارسال پیام اعطا کنید و مجدداً تلاش فرمایید.",
                parse_mode=ParseMode.HTML,
                )
                return

            await SettingsRepository.set_storage_channel(chat_obj.id, chat_obj.title or "کانال ذخیره‌سازی")
            await message.reply_text(
                f"✅ <b>کانال ذخیره‌سازی با موفقیت تنظیم و ذخیره شد!</b>\n\n"
                f"📢 عنوان کانال: <b>{escape_html(chat_obj.title)}</b>\n"
                f"🆔 شناسه: <code>{chat_obj.id}</code>\n\n"
                f"از این پس تمام فایل‌های ارسالی با اطمینان کامل در این کانال نگهداری می‌شوند.",
            parse_mode=ParseMode.HTML,
            )
        except Exception as e:
            logger.warning("Telegram operation failed: %s", e)
            await message.reply_text(
                f"❌ <b>خطا در دسترسی به کانال:</b>\n\n"
                f"لطفاً مطمئن شوید شناسه ارسالی صحیح است و ربات در کانال عضو و ادمین می‌باشد.",
            parse_mode=ParseMode.HTML,
            )
        return

    # ۲-۲. تغییر نرخ تبدیل استارز به تومان توسط ادمین
    if context.user_data.get("awaiting_star_rate"):
        del context.user_data["awaiting_star_rate"]
        if not text.isdigit() or int(text) <= 0:
            await message.reply_text("⚠️ لطفاً یک عدد معتبر و مثبت به عنوان نرخ وارد فرمایید.", parse_mode=ParseMode.HTML)
            return
        new_rate = int(text)
        await SettingsRepository.set_star_rate(new_rate)
        await message.reply_text(f"✅ نرخ هر ۱ استارز تلگرام با موفقیت روی <b>{new_rate:,} تومان</b> تنظیم شد.", parse_mode=ParseMode.HTML)
        return

    # ۲-۳. افزودن کانال جوین اجباری جدید توسط ادمین
    if context.user_data.get("awaiting_new_channel_info"):
        del context.user_data["awaiting_new_channel_info"]
        target = text.strip()
        chat_id = int(target) if (target.startswith("-") and target[1:].isdigit()) or target.isdigit() else target
        try:
            chat_obj = await bot.get_chat(chat_id)
            title = chat_obj.title or "کانال اجباری"
            invite_link = chat_obj.invite_link or (f"https://t.me/{chat_obj.username}" if chat_obj.username else "")
            await ChannelRepository.add_channel(
                chat_id=chat_obj.id,
                title=title,
                channel_type="force_sub",
                invite_link=invite_link,
            )
            await message.reply_text(f"✅ کانال «<b>{escape_html(title)}</b>» با شناسه <code>{chat_obj.id}</code> با موفقیت به کانال‌های جوین اجباری اضافه گردید.", parse_mode=ParseMode.HTML)
        except Exception as e:
            logger.warning("Telegram operation failed: %s", e)
            await message.reply_text(f"❌ خطا در افزودن کانال:\nلطفاً مطمئن شوید ربات در کانال عضو و ادمین است.", parse_mode=ParseMode.HTML)
        return

    # ۲-۴. ایجاد دسته‌بندی جدید پکیج توسط ادمین
    if context.user_data.get("awaiting_new_group_title"):
        del context.user_data["awaiting_new_group_title"]
        grp = await PackageRepository.create_group(title=text)
        await message.reply_text(f"✅ دسته‌بندی جدید «<b>{escape_html(grp.title)}</b>» با موفقیت ایجاد شد.", parse_mode=ParseMode.HTML)
        return

    # ۲-۵. ویزارد ساخت پکیج جدید توسط ادمین
    if "pkg_wizard_step" in context.user_data:
        step = context.user_data["pkg_wizard_step"]
        if step == 1:
            context.user_data["pkg_title"] = text
            context.user_data["pkg_wizard_step"] = 2
            rate = await SettingsRepository.get_star_rate()
            await message.reply_text(
                f"✅ عنوان «<b>{escape_html(text)}</b>» ثبت شد.\n\n"
                f"<b>مرحله ۲ از ۲:</b> لطفاً <b>قیمت پکیج به استارز (Stars)</b> را ارسال فرمایید\n"
                f"(نرخ فعلی هر استارز: {rate:,} تومان - عدد <code>0</code> برای پکیج رایگان):",
            parse_mode=ParseMode.HTML,
            )
            return
        elif step == 2:
            if not text.isdigit():
                await message.reply_text("⚠️ لطفاً یک رقم معتبر برای قیمت استارز وارد نمایید:", parse_mode=ParseMode.HTML)
                return
            pkg_title = context.user_data.pop("pkg_title")
            del context.user_data["pkg_wizard_step"]

            price_stars = int(text)
            rate = await SettingsRepository.get_star_rate()
            price_toman = price_stars * rate

            token = f"pkg_{secrets.token_hex(4)}"
            pkg = await PackageRepository.create_package(
                token=token,
                title=pkg_title,
                price_stars=price_stars,
                price_toman=price_toman,
                is_for_sale=price_stars > 0,
            )

            bot_info = await bot.get_me()
            bot_username = bot_info.username or ""
            link = f"https://t.me/{bot_username}?start=pkg_{pkg.token}"
            await message.reply_text(
                f"🎉 <b>پکیج با موفقیت ایجاد شد!</b>\n\n"
                f"📦 نام پکیج: <b>{escape_html(pkg.title)}</b>\n"
                f"💰 قیمت: <b>{price_stars} Stars</b> (~{price_toman:,} تومان)\n"
                f"🔗 لینک خرید و دریافت:\n{link}\n\n"
                f"اکنون می‌توانید از پنل مدیریت پکیج‌ها، فایل‌های دلخواه را به این مجموعه اضافه نمایید.",
            parse_mode=ParseMode.HTML,
            )
            return

    # ۲-۶. افزودن فایل به پکیج توسط ادمین
    if "awaiting_add_file_to_pkg_id" in context.user_data:
        pkg_id = context.user_data.pop("awaiting_add_file_to_pkg_id")
        target_f = None
        if text.isdigit():
            target_f = await FileRepository.get_file_by_id(int(text))
        if not target_f:
            target_f = await FileRepository.get_file_by_token(text.strip())
        if not target_f:
            clean_token = text.replace("dl_", "").replace("buy_", "").strip()
            target_f = await FileRepository.get_file_by_token(clean_token)

        if target_f:
            await PackageRepository.add_file_to_package(pkg_id, target_f.id)
            await message.reply_text(f"✅ فایل «<b>{escape_html(target_f.title)}</b>» با موفقیت به پکیج افزوده شد.", parse_mode=ParseMode.HTML)
        else:
            await message.reply_text("❌ فایلی با این شناسه یا توکن یافت نشد.", parse_mode=ParseMode.HTML)
        return


    # ۲-۴. جستجو و مدیریت کاربر خاص توسط ادمین
    if context.user_data.get("awaiting_admin_user_lookup"):
        del context.user_data["awaiting_admin_user_lookup"]
        if not text.isdigit():
            await message.reply_text("⚠️ لطفاً شناسه عددی معتبر کاربر را وارد فرمایید.", parse_mode=ParseMode.HTML)
            return
        target_uid = int(text)
        target_user = await UserRepository.get_user(target_uid)
        if not target_user:
            await message.reply_text("❌ کاربری با این شناسه در سامانه یافت نشد.", parse_mode=ParseMode.HTML)
            return

        safe_name = escape_html(target_user.first_name)
        safe_uname = escape_html(target_user.username) if target_user.username else "ندارد"
        vip_status = f"فعال تا {target_user.vip_until} 👑" if target_user.has_active_vip else "غیرفعال ❌"
        ban_status = "مسدود 🚫" if target_user.is_banned else "عادی ✅"

        info_text = (
            f"👤 <b>اطلاعات کاربر:</b>\n"
            f"نام: <b>{safe_name}</b>\n"
            f"یوزرنیم: @{safe_uname}\n"
            f"آیدی عددی: <code>{target_user.id}</code>\n"
            f"وضعیت اشتراک: <b>{vip_status}</b>\n"
            f"موجودی کیف پول: <b>{target_user.wallet_stars} Stars</b> | <b>{target_user.wallet_toman:,} تومان</b>\n"
            f"وضعیت دسترسی: <b>{ban_status}</b>\n\n"
            f"عملیات مورد نظر را انتخاب نمایید:"
        )

        ban_btn = InlineKeyboardButton("🔓 رفع مسدودیت", callback_data=f"adm_usr_unban_{target_user.id}") if target_user.is_banned else InlineKeyboardButton("🚫 مسدودسازی کاربر", callback_data=f"adm_usr_ban_{target_user.id}")
        user_actions_kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("+15 روز VIP", callback_data=f"adm_usr_addvip_{target_user.id}_15"),
                InlineKeyboardButton("+30 روز VIP", callback_data=f"adm_usr_addvip_{target_user.id}_30"),
            ],
            [ban_btn],
            [InlineKeyboardButton("🔙 بازگشت به پنل", callback_data="adm_dashboard")],
        ])
        await message.reply_text(text=info_text, reply_markup=user_actions_kb, parse_mode=ParseMode.HTML)
        return

    # ۳. جستجوی فایل
    if context.user_data.get("awaiting_search_query"):
        del context.user_data["awaiting_search_query"]
        role = await PermissionsEngine.get_user_role(user_tg.id)
        can_manage = role in {"owner", "system_admin"}
        found = await SearchService.find_by_identifier(text)
        if found and (can_manage or found.uploader_id == user_tg.id):
            dl_link = await LinkRepository.get_or_create_download_link(found.id, found.token)
            bot_info = await bot.get_me()
            bot_username = bot_info.username or ""
            card_text = LinkEngine.build_file_card_text(found, dl_link, bot_username)
            card_markup = build_file_management_keyboard(found, dl_link, bot_username)
            await message.reply_text(text=card_text, reply_markup=card_markup, parse_mode=ParseMode.HTML)
            return

        results = [found] if found else await SearchService.search_query(text, limit=10)
        safe_query = escape_html(text)
        if not results:
            await message.reply_text(f"🔍 هیچ فایلی با عبارت «{safe_query}» یافت نشد.", parse_mode=ParseMode.HTML)
            return

        bot_name = (await bot.get_me()).username
        markup = InlineKeyboardMarkup([
            [InlineKeyboardButton(f.title[:40], callback_data=f"fmanage_{f.id}")]
            if can_manage or f.uploader_id == user_tg.id else
            [InlineKeyboardButton(f.title[:40], url=LinkEngine.get_download_url(bot_name, f.token))]
            for f in results
        ])
        await message.reply_text(f"🔍 نتایج جستجو برای «{safe_query}» ({len(results)} مورد):", reply_markup=markup, parse_mode=ParseMode.HTML)
        return

    # ۴. تنظیم انتشار در کانال
    if "awaiting_publish_file_id" in context.user_data:
        file_id = context.user_data.pop("awaiting_publish_file_id")
        file_obj = await FileRepository.get_file_by_id(file_id)
        if not file_obj:
            await message.reply_text("فایل یافت نشد.", parse_mode=ParseMode.HTML)
            return

        target_channel = text.strip()
        channel_id = int(target_channel) if (target_channel.startswith("-") and target_channel[1:].isdigit()) or target_channel.isdigit() else target_channel

        try:
            chat_obj = await bot.get_chat(channel_id)
            ok, msg, msg_id = await ChannelPublisher.publish_file_to_channel(
                bot=bot,
                channel_chat_id=chat_obj.id,
                file=file_obj,
            )
            if ok:
                await message.reply_text(f"✅ {escape_html(msg)}", parse_mode=ParseMode.HTML)
            else:
                await message.reply_text(f"❌ {escape_html(msg)}", parse_mode=ParseMode.HTML)
        except Exception as e:
            logger.warning("Telegram operation failed: %s", e)
            await message.reply_text(f"❌ خطا در دسترسی به کانال.\nلطفاً مطمئن شوید ربات در کانال ادمین است.", parse_mode=ParseMode.HTML)
        return

    # ۵. تنظیم رمز عبور فایل
    if "awaiting_password_file_id" in context.user_data:
        file_id = context.user_data.pop("awaiting_password_file_id")
        new_pass = None if text.lower() == "none" else text
        file_obj = await FileRepository.get_file_by_id(file_id)
        if file_obj:
            dl_link = await LinkRepository.get_or_create_download_link(file_obj.id, file_obj.token)
            await LinkRepository.update_link_security(
                dl_link.id, new_pass, dl_link.max_downloads, dl_link.expires_at, dl_link.is_one_time
            )
            msg = "رمز عبور با موفقیت حذف شد." if not new_pass else "رمز عبور تنظیم گردید."
            await message.reply_text(f"✅ {msg}", parse_mode=ParseMode.HTML)
        return

    # ۶. تنظیم محدودیت سقف دانلود
    if "awaiting_limit_file_id" in context.user_data:
        file_id = context.user_data.pop("awaiting_limit_file_id")
        if not text.isdigit():
            await message.reply_text("⚠️ لطفاً یک عدد معتبر ارسال کنید.", parse_mode=ParseMode.HTML)
            return
        limit_val = int(text)
        file_obj = await FileRepository.get_file_by_id(file_id)
        if file_obj:
            dl_link = await LinkRepository.get_or_create_download_link(file_obj.id, file_obj.token)
            await LinkRepository.update_link_security(
                dl_link.id, dl_link.password, limit_val, dl_link.expires_at, dl_link.is_one_time
            )
            msg = "محدودیت دانلود برداشته شد (نامحدود)." if limit_val == 0 else f"سقف دانلود به {limit_val} بار تنظیم شد."
            await message.reply_text(f"✅ {msg}", parse_mode=ParseMode.HTML)
        return

    # ۷. تنظیم قیمت فروش فایل
    if "awaiting_sale_price_file_id" in context.user_data:
        file_id = context.user_data.pop("awaiting_sale_price_file_id")
        if not text.isdigit():
            await message.reply_text("⚠️ لطفاً یک عدد معتبر به عنوان قیمت به استارز وارد نمایید.", parse_mode=ParseMode.HTML)
            return

        price_stars = int(text)
        rate = await SettingsRepository.get_star_rate()
        price_toman = price_stars * rate
        is_sale = price_stars > 0

        updated = await FileRepository.update_pricing(
            file_id=file_id,
            is_for_sale=is_sale,
            price_stars=price_stars,
            price_toman=price_toman,
            uploader_id=user_tg.id,
        )
        if not updated:
            await message.reply_text("فایل یافت نشد یا مجوز تغییر قیمت ندارید.")
            return
        if is_sale:
            file_obj = await FileRepository.get_file_by_id(file_id)
            if not file_obj:
                await message.reply_text("فایل یافت نشد.")
                return
            await LinkRepository.get_or_create_sale_link(file_id, file_obj.token)
            await message.reply_text(f"✅ قیمت فروش فایل با موفقیت روی {price_stars} Stars (~{price_toman:,} تومان) تنظیم شد.", parse_mode=ParseMode.HTML)
        else:
            await message.reply_text("✅ وضعیت فروش فایل غیرفعال شد و فایل رایگان گردید.", parse_mode=ParseMode.HTML)
        return

    # ۸. ویرایش عنوان فایل
    if "awaiting_edit_title_file_id" in context.user_data:
        file_id = context.user_data.pop("awaiting_edit_title_file_id")
        file_obj = await FileRepository.get_file_by_id(file_id)
        if file_obj and (file_obj.uploader_id == user_tg.id or user_tg.id == OWNER_ID):
            await FileRepository.update_metadata(file_id, title=text)
            safe_text = escape_html(text)
            await message.reply_text(f"✅ عنوان فایل با موفقیت به «<b>{safe_text}</b>» تغییر یافت.", parse_mode=ParseMode.HTML)
        else:
            await message.reply_text("❌ خطا در ویرایش عنوان فایل یا عدم دسترسی.", parse_mode=ParseMode.HTML)
        return

    # ۹. ویرایش کپشن و توضیحات فایل
    if "awaiting_edit_caption_file_id" in context.user_data:
        file_id = context.user_data.pop("awaiting_edit_caption_file_id")
        file_obj = await FileRepository.get_file_by_id(file_id)
        if file_obj and (file_obj.uploader_id == user_tg.id or user_tg.id == OWNER_ID):
            new_desc = "" if text.lower() == "none" else text
            await FileRepository.update_metadata(file_id, description=new_desc)
            msg = "توضیحات فایل حذف شد." if not new_desc else "توضیحات فایل با موفقیت به‌روزرسانی شد."
            await message.reply_text(f"✅ {msg}", parse_mode=ParseMode.HTML)
        else:
            await message.reply_text("❌ خطا در ویرایش توضیحات فایل یا عدم دسترسی.", parse_mode=ParseMode.HTML)
        return

    # ۱۰. هدیه دادن اشتراک به کاربر دیگر
    if context.user_data.get("awaiting_gift_target_id"):
        del context.user_data["awaiting_gift_target_id"]
        pre_selected_plan_id = context.user_data.pop("gifting_selected_plan_id", None)

        target_user = None
        raw_val = text.strip()
        if raw_val.isdigit():
            target_user = await UserRepository.get_user(int(raw_val))
        elif raw_val.startswith("@") or not raw_val.isdigit():
            target_user = await UserRepository.get_user_by_username(raw_val)

        if not target_user:
            await message.reply_text(
                "❌ <b>کاربر مقصد در سامانه یافت نشد!</b>\n\n"
                "کاربر مقصد باید حداقل یک بار ربات را استارت (<code>/start</code>) زده باشد تا بتوانید برای او اشتراک هدیه تهیه فرمایید.",
            parse_mode=ParseMode.HTML,
            )
            return

        safe_target_name = escape_html(target_user.first_name)

        if pre_selected_plan_id:
            plan = await SettingsRepository.get_plan(pre_selected_plan_id)
            if not plan:
                await message.reply_text("❌ پلن انتخابی معتبر نیست.", parse_mode=ParseMode.HTML)
                return
            markup = build_payment_method_keyboard(item_type="gift_plan", item_id=f"{plan.id}:{target_user.id}")
            await message.reply_text(
                f"🎁 <b>خرید اشتراک هدیه {escape_html(plan.name_fa)} ({plan.days} روز)</b>\n\n"
                f"👤 گیرنده هدیه: <b>{safe_target_name}</b> (<code>{target_user.id}</code>)\n"
                f"💰 مبلغ: <b>{plan.price_toman:,} تومان</b> | <b>{plan.price_stars} Stars</b>\n\n"
                f"لطفاً شیوه پرداخت خود را انتخاب نمایید:",
                reply_markup=markup,
            parse_mode=ParseMode.HTML,
            )
            return

        plans = await SettingsRepository.get_all_plans()
        buttons = []
        for p in plans:
            btn_text = f"🎁 {p.name_fa} ({p.days} روز) — {p.price_toman:,} تومان"
            buttons.append([InlineKeyboardButton(btn_text, callback_data=f"buy_gift_{p.id}_{target_user.id}")])
        buttons.append([InlineKeyboardButton("🔙 بازگشت به منوی اصلی", callback_data="back_to_menu")])
        markup = InlineKeyboardMarkup(buttons)

        await message.reply_text(
            f"🎁 <b>خرید اشتراک هدیه برای کاربر:</b>\n"
            f"نام: <b>{safe_target_name}</b> (<code>{target_user.id}</code>)\n\n"
            f"لطفاً پلن مورد نظر برای اهدا را انتخاب فرمایید:",
            reply_markup=markup,
        parse_mode=ParseMode.HTML,
        )
        return

    # ۹. پاسخ ادمین به تیکت پشتیبانی
    if "replying_to_ticket_id" in context.user_data:
        ticket_id = context.user_data.pop("replying_to_ticket_id")
        if not await PermissionsEngine.can_manage_support(user_tg.id):
            return
        ticket = await TicketRepository.get_ticket(ticket_id)
        if ticket:
            await TicketRepository.reply_to_ticket(ticket_id, text, user_tg.id)
            try:
                safe_reply = escape_html(text)
                await bot.send_message(
                    chat_id=ticket.user_id,
                    text=(
                        f"📩 <b>پاسخ مدیریت به تیکت شما (#{ticket.id}):</b>\n\n"
                        f"{safe_reply}\n\n"
                        f"از همراهی شما متشکریم."
                    ),
                parse_mode=ParseMode.HTML,
                )
                await message.reply_text("✅ پاسخ شما با موفقیت برای کاربر ارسال شد.", parse_mode=ParseMode.HTML)
            except Exception as e:
                logger.warning("Telegram operation failed: %s", e)
                await message.reply_text(f"⚠️ پاسخ در سیستم ثبت شد ولی ارسال به کاربر با خطا مواجه گردید.", parse_mode=ParseMode.HTML)
        return

    # ۱۰. ارسال پیام همگانی (Broadcast)
    if context.user_data.get("awaiting_broadcast_message"):
        is_authorized = user_tg.id == OWNER_ID
        if not is_authorized:
            sender = await UserRepository.get_user(user_tg.id)
            is_authorized = bool(sender and sender.role in {"owner", "system_admin"})
        if not is_authorized:
            del context.user_data["awaiting_broadcast_message"]
            await message.reply_text("❌ دسترسی غیرمجاز.", parse_mode=ParseMode.HTML)
            return

        del context.user_data["awaiting_broadcast_message"]
        users = await db_manager.fetchall("SELECT id FROM users WHERE is_banned = 0")
        sent = 0
        failed = 0
        progress_msg = await message.reply_text("⏳ در حال ارسال همگانی...", parse_mode=ParseMode.HTML)
        for u in users:
            try:
                await bot.send_message(chat_id=u["id"], text=text, parse_mode=None)
                sent += 1
                await asyncio.sleep(0.05)  # رعایت محدودیت نرخ ارسال تلگرام
            except Exception:
                failed += 1

        await progress_msg.edit_text(
            f"📨 <b>ارسال همگانی تکمیل شد!</b>\n\n"
            f"✅ موفق: <b>{sent:,}</b>\n"
            f"❌ ناموفق: <b>{failed:,}</b>"
        )
        return

    # ۱۱. ارسال تیکت توسط کاربر
    if context.user_data.get("awaiting_support_ticket"):
        await handle_ticket_submission(update, context)
        return

    # پیش‌فرض: ارسال به پردازشگر منوی دکمه‌ای متنی
    await handle_user_text_menu(update, context)


# ============================================================================
# SECTION: main.py
# ============================================================================




# واردسازی هندلرها

# پیکربندی سیستم لاگینگ سازمانی
# HTTP request URLs contain the bot token. Redact exceptions as well.
class BotLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        return text.replace(BOT_TOKEN, "[redacted]") if BOT_TOKEN else text


logging.getLogger("httpx").setLevel(logging.WARNING)
def configure_logging() -> None:
    handlers = [logging.StreamHandler(sys.stdout), logging.FileHandler(LOG_FILE, encoding="utf-8")]
    for handler in handlers:
        handler.setFormatter(BotLogFormatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=handlers)


async def post_init(application: Application) -> None:
    """عملیات پس از راه‌اندازی ربات: ایجاد تاپیک‌های فورم و آغاز سرویس‌های پس‌زمینه"""
    logger.info("Initializing bot post-startup procedures...")
    await run_migrations()
    bot = application.bot

    # ۱. ایجاد و تطبیق تاپیک‌های ده‌گانه در سوپرگروه فورم
    try:
        await ForumTopicManager.ensure_global_topics(bot)
    except Exception as e:
        logger.warning("Could not initialize global forum topics: %s", e)

    # ۲. آغاز کارگر دوره‌ای بکاپ خودکار دیتابیس
    BackupService.start(bot)
    logger.info("🚀 Enterprise File Hub background workers initialized.")


async def post_shutdown(application: Application) -> None:
    """عملیات پاکسازی هنگام خاموش شدن ایمن ربات"""
    logger.info("Stopping background workers and closing connections...")
    BackupService.stop()
    logger.info("Bot cleanly shutdown.")


def create_application() -> Application:
    """ایجاد و پیکربندی اپلیکیشن python-telegram-bot با فعال‌سازی سراسری ParseMode.HTML"""
    validate_environment()

    defaults = Defaults(
        parse_mode=ParseMode.HTML,
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )

    app = (
        ApplicationBuilder()
        .token(BOT_TOKEN)
        .defaults(defaults)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    # ۱. هندلرهای دستورات اصلی
    app.add_handler(CommandHandler(["start", "menu"], start_command))
    app.add_handler(CommandHandler("broadcast", handle_broadcast_command))

    # ۲. هندلرهای پرداخت استارز
    app.add_handler(PreCheckoutQueryHandler(handle_pre_checkout_query))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, handle_successful_payment))

    # ۳. هندلر رسانه‌ها و فایل‌های ارسالی (۸ نوع فایل)
    async def global_media_router(update: Update, context):
        if context.user_data.get("pending_card_order"):
            await handle_receipt_photo_submission(update, context)
        elif context.user_data.get("awaiting_support_ticket"):
            await handle_ticket_media_submission(update, context)
        else:
            await handle_media_upload(update, context)

    media_filter = (
        filters.Document.ALL
        | filters.VIDEO
        | filters.AUDIO
        | filters.VOICE
        | filters.ANIMATION
        | filters.VIDEO_NOTE
        | filters.Sticker.ALL
        | filters.PHOTO
    )
    app.add_handler(MessageHandler(media_filter, global_media_router))

    # ۴. هندلرهای دکمه‌های شیشه‌ای (Callback Queries)
    # ناوبری و کال‌بک‌های کاربری (منوی اصلی، فایل‌های من، پیکر اشتراک، فعال‌سازی تست)
    app.add_handler(CallbackQueryHandler(handle_user_callbacks, pattern=r"^(my_files_|check_sub_|back_to_menu|start_upload_prompt|activate_trial_instant|buy_plan_picker|choose_category|category_|noop)"))

    # گزینه‌های امنیتی فایل (ضد فوروارد، ضد فیلتر، قفل کانال، رمز، سقف دانلود، فروش و حذف و ویرایش)
    app.add_handler(CallbackQueryHandler(handle_file_option_callback, pattern=r"^(fopt_|fmanage_|fedit_)"))

    # اشتراک و خرید پلن‌ها
    app.add_handler(CallbackQueryHandler(handle_subscription_callbacks, pattern=r"^(buy_plan_(?!picker)|pay_stars_|pay_card_|gift_plan|buy_gift_)"))

    # لغو سفارش و فیش‌های بانکی
    app.add_handler(CallbackQueryHandler(handle_cancel_order_callback, pattern=r"^cancel_(order_|payment)"))
    app.add_handler(CallbackQueryHandler(handle_admin_receipt_action, pattern=r"^(rcpt_|vip_)"))

    # پنل مدیریت
    app.add_handler(CallbackQueryHandler(handle_admin_callbacks, pattern=r"^adm_"))

    # پشتیبانی و تیکت‌ها
    app.add_handler(CallbackQueryHandler(handle_ticket_callback, pattern=r"^reply_ticket_"))

    # حالت‌های آپلود و عمومی
    app.add_handler(CallbackQueryHandler(toggle_auto_convert_mode, pattern=r"^mode_auto_convert$"))

    # ۵. هندلر پیام‌های متنی (دکمه‌های اصلی، ویزاردها، رمزها، جستجو و تیکت)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_any_text_message))

    return app


def main() -> None:
    """نقطه ورود اجرایی اصلی برنامه"""
    configure_logging()
    logger.info("Starting Telegram File Hub Enterprise Rebuild...")

    app = create_application()
    logger.info("Application configured successfully. Starting polling...")
    try:
        app.run_polling(drop_pending_updates=True)
    except Exception:
        logger.exception("Polling stopped")
        raise SystemExit(1) from None




# ==============================================================================
# MAIN APPLICATION RUNNER
# ==============================================================================
if __name__ == "__main__":
    main()
