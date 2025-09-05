# -*- coding: utf-8 -*-
"""
Bot: Leak Osint Search Bot (Professional Version)
- Arabic UI (لوحة مستخدم ولوحة ادمن)
- Admin panel to manage users, settings, maintenance, and broadcast
- Users can search and receive results as a TXT file
- Config persisted in config.json
- Credits added to messages and TXT files: https://t.me/AA_bA

Notes:
- Replace BOT_TOKEN with your bot token from @BotFather OR set environment variable BOT_TOKEN.
- On first run, if no admins configured, the first user who runs /admin becomes super admin automatically.
- API settings (api_token, api_url, lang, limit) can be adjusted from the admin panel.
"""

import os
import io
import json
import time
import threading
import datetime
import re
from typing import Dict, Any, List, Optional

import requests
from random import randint
try:
    import telebot
    from telebot.types import (
        InlineKeyboardMarkup,
        InlineKeyboardButton,
        ReplyKeyboardMarkup,
        KeyboardButton,
        CallbackQuery,
        Message,
        InputFile,
    )
except ModuleNotFoundError:
    input("المكتبات غير مثبّتة. ثبّت المكتبة عبر الأمر: pip install pytelegrambotapi requests")
    raise

# ==========================
# Constants and defaults
# ==========================
CREDITS = "المبرمج: https://t.me/AA_bA"
DEFAULT_API_URL = "https://leakosintapi.com/"
DEFAULT_LANG = "ar"
DEFAULT_LIMIT = 300

# IMPORTANT: Set your tokens
BOT_TOKEN = os.getenv("BOT_TOKEN", "1430897969:AAFy4zP5ijbf1sV-duUSTWATPBGnuTLLotQ")  # ضع توكن البوت هنا أو عبر متغيّر بيئي
DEFAULT_API_TOKEN = os.getenv("LEAKOSINT_API_TOKEN", "1427779208:44qPpcdJ")  # ضع توكن Leakosint هنا أو عبر متغيّر بيئي

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
LOG_PATH = os.path.join(BASE_DIR, "bot.log")

# AI web suggestions constants and session storage
AI_WEB_KB_PREFIX = "aiweb_pick:"
AI_WEB_MORE_PREFIX = "aiweb_more:"
AI_PAGE_SIZE = 8
ai_web_sessions: Dict[str, Dict[str, Any]] = {}

# Forced subscription settings
CHANNEL_USERNAME = os.getenv("SUB_CHANNEL", "@frank_tools")  # قناة الاشتراك الإجباري
CHANNEL_URL = os.getenv("SUB_CHANNEL_URL", "https://t.me/frank_tools")

# ==========================
# Config Store
# ==========================
class ConfigStore:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        self._data = self._load()

    def _default(self) -> Dict[str, Any]:
        return {
            "api_url": DEFAULT_API_URL,
            "api_token": DEFAULT_API_TOKEN,
            "lang": DEFAULT_LANG,
            "limit": DEFAULT_LIMIT,
            "maintenance": False,
            "require_whitelist": False,  # إذا كانت True لا يستطيع استخدام البوت إلا من في whitelist
            "admins": [],                # قائمة معرفات الأدمن
            "whitelist": [],             # المستخدمون المسموح لهم (إن كان require_whitelist=True) — تُستخدم VIP أيضًا
            "banned": [],                # المستخدمون المحظورون
            "users": [],                 # جميع المستخدمين الذين بدأوا البوت
            "blocked_terms": [],         # كلمات/أرقام ممنوعة من البحث (يُديرها الأدمن)
            "paid_mode": False,          # الوضع المدفوع: عند التفعيل، لا يعمل إلا للمفعلين
            "profiles": {},              # تخزين بروفايل المستخدمين {user_id: {username, first_name, last_name}}
            "vip": {},                   # {user_id: expiry_ts}
            "free_disabled": False       # تمكين/إيقاف النسخة المجانية
        }

    def _load(self) -> Dict[str, Any]:
        if not os.path.exists(self.path):
            data = self._default()
            self._save_internal(data)
            return data
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            # في حال تلف الملف
            data = self._default()
            self._save_internal(data)
            return data

    def _save_internal(self, data: Dict[str, Any]):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def save(self):
        with self._lock:
            self._save_internal(self._data)

    def get(self, key: str, default=None):
        with self._lock:
            return self._data.get(key, default)

    def set(self, key: str, value):
        with self._lock:
            self._data[key] = value
            self._save_internal(self._data)

    def update(self, payload: Dict[str, Any]):
        with self._lock:
            self._data.update(payload)
            self._save_internal(self._data)

    # Convenience helpers
    def is_admin(self, user_id: int) -> bool:
        with self._lock:
            return int(user_id) in self._data.get("admins", [])

    def add_admin_if_empty(self, user_id: int) -> bool:
        # إذا لا يوجد أدمن، أول من يفتح /admin يصبح Super Admin
        with self._lock:
            if not self._data.get("admins"):
                self._data["admins"] = [int(user_id)]
                self._save_internal(self._data)
                return True
            return False

    def add_user_if_new(self, user_id: int, profile: Optional[Dict[str, Any]] = None):
        with self._lock:
            users = set(self._data.get("users", []))
            if int(user_id) not in users:
                users.add(int(user_id))
                self._data["users"] = list(users)
            # حفظ البروفايل
            if profile:
                profiles = self._data.get("profiles", {}) or {}
                profiles[str(int(user_id))] = profile
                self._data["profiles"] = profiles
            self._save_internal(self._data)

    def is_banned(self, user_id: int) -> bool:
        with self._lock:
            return int(user_id) in self._data.get("banned", [])

    def is_whitelisted(self, user_id: int) -> bool:
        with self._lock:
            # VIP إذا لديه اشتراك ساري المفعول
            vip: Dict[str, Any] = self._data.get("vip", {}) or {}
            now_ts = int(time.time())
            if str(int(user_id)) in vip and int(vip[str(int(user_id))]) > now_ts:
                return True
            # خلاف ذلك نعتمد على القائمة البيضاء اليدوية فقط
            return int(user_id) in self._data.get("whitelist", [])

    def require_whitelist(self) -> bool:
        with self._lock:
            return bool(self._data.get("require_whitelist", False))

    def allow_user(self, user_id: int):
        with self._lock:
            wl = set(self._data.get("whitelist", []))
            wl.add(int(user_id))
            self._data["whitelist"] = list(wl)
            self._save_internal(self._data)

    # VIP helpers
    def vip_set(self, user_id: int, expiry_ts: int):
        with self._lock:
            vip = self._data.get("vip", {}) or {}
            vip[str(int(user_id))] = int(expiry_ts)
            self._data["vip"] = vip
            # لا نضيف إلى القائمة البيضاء لضمان العودة التلقائية إلى النسخة المجانية عند انتهاء الاشتراك
            self._save_internal(self._data)

    def vip_remove(self, user_id: int):
        with self._lock:
            vip = self._data.get("vip", {}) or {}
            vip.pop(str(int(user_id)), None)
            self._data["vip"] = vip
            self._save_internal(self._data)

    def vip_get_expiry(self, user_id: int) -> Optional[int]:
        with self._lock:
            vip = self._data.get("vip", {}) or {}
            val = vip.get(str(int(user_id)))
            return int(val) if val is not None else None

    def remove_allowed(self, user_id: int):
        with self._lock:
            wl = set(self._data.get("whitelist", []))
            if int(user_id) in wl:
                wl.remove(int(user_id))
            self._data["whitelist"] = list(wl)
            self._save_internal(self._data)

    def ban_user(self, user_id: int):
        with self._lock:
            banned = set(self._data.get("banned", []))
            banned.add(int(user_id))
            self._data["banned"] = list(banned)
            self._save_internal(self._data)

    def unban_user(self, user_id: int):
        with self._lock:
            banned = set(self._data.get("banned", []))
            if int(user_id) in banned:
                banned.remove(int(user_id))
            self._data["banned"] = list(banned)
            self._save_internal(self._data)


cfg = ConfigStore(CONFIG_PATH)

# ==========================
# Logging helper
# ==========================
_log_lock = threading.RLock()

def log_line(text: str):
    try:
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] {text}\n"
        with _log_lock:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line)
        # Notify admins as well (safe)
        try:
            b = globals().get("bot", None)
            if b is not None:
                admins: List[int] = cfg.get("admins", []) or []
                for admin_id in admins:
                    try:
                        b.send_message(admin_id, f"🧾 {line.rstrip('\n')}")
                    except Exception:
                        continue
        except Exception:
            pass
    except Exception:
        pass

# ==========================
# Access control
# ==========================

def user_has_access(user_id: int) -> bool:
    if cfg.is_banned(user_id):
        return False
    # إيقاف النسخة المجانية يقيّد غير VIP
    if bool(cfg.get("free_disabled")) and not cfg.is_whitelisted(user_id):
        return False
    # إن كان الوضع المدفوع مفعلًا، يجب أن يكون المستخدم ضمن whitelist
    if bool(cfg.get("paid_mode")) and not cfg.is_whitelisted(user_id):
        return False
    # شرط القائمة البيضاء العام
    if cfg.require_whitelist() and not cfg.is_whitelisted(user_id):
        return False
    return True


def is_member_of_channel(user_id: int) -> bool:
    try:
        member = bot.get_chat_member(CHANNEL_USERNAME, user_id)
        return member.status in ("member", "administrator", "creator")
    except Exception:
        # في حال فشل الاستعلام عن القناة لأي سبب، اعتبره غير مشترك
        return False

# ==========================
# External API integration
# ==========================

def fetch_report_from_api(query: str) -> Optional[List[str]]:
    """Call LeakOsint API and return a list of text blocks for databases."""
    api_url = cfg.get("api_url", DEFAULT_API_URL)
    api_token = cfg.get("api_token", DEFAULT_API_TOKEN)
    limit = int(cfg.get("limit", DEFAULT_LIMIT))
    lang = cfg.get("lang", DEFAULT_LANG)

    data = {"token": api_token, "request": query.split("\n")[0], "limit": limit, "lang": lang}
    try:
        response = requests.post(api_url, json=data, timeout=30)
        resp = response.json()
    except Exception as e:
        log_line(f"API error: {e}")
        return None

    if isinstance(resp, dict) and "Error code" in resp:
        log_line(f"API returned error: {resp.get('Error code')}")
        return None

    # Expecting structure similar to previous implementation
    result_texts: List[str] = []
    try:
        # نجمع كل سجل (حساب) كسطر/كتلة مستقلة
        for database_name, db_content in (resp.get("List", {}) or {}).items():
            if database_name == "No results found":
                continue
            data_list = (db_content or {}).get("Data", []) or []
            for report_data in data_list:
                rec_lines: List[str] = []
                for column_name, value in (report_data or {}).items():
                    rec_lines.append(f"{column_name}: {value}")
                txt = "\n".join(rec_lines).strip()
                if txt:
                    result_texts.append(txt)
    except Exception as e:
        log_line(f"Parse error: {e}")
        return None

    return result_texts if result_texts else None


def compose_txt_from_reports(reports: List[str], query: str) -> str:
    header = [
        "نتيجة البحث",
        f"الاستعلام: {query}",
        f"التاريخ: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "----------------------------------------",
        "",
    ]
    body_lines: List[str] = []
    for idx, block in enumerate(reports, start=1):
        if not block:
            continue
        body_lines.append(f"[#{idx}]\n{block}")
        body_lines.append("")  # فاصل بسيط بين السجلات
    # إزالة آخر فاصل إن وجد
    if body_lines and body_lines[-1] == "":
        body_lines.pop()
    footer = ["", CREDITS]
    return "\n".join(header + body_lines + footer)

# ==========================
# Bot UI
# ==========================

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")

# User main keyboard

def user_main_kb() -> ReplyKeyboardMarkup:
    kb = ReplyKeyboardMarkup(resize_keyboard=True)
    kb.add(KeyboardButton("🔎 بحث"), KeyboardButton("🤖 ذكاء اصطناعي"))
    kb.add(KeyboardButton("👤 حسابي"), KeyboardButton("ℹ️ مساعدة"))
    return kb


def force_subscribe_kb() -> InlineKeyboardMarkup:
    mk = InlineKeyboardMarkup(row_width=1)
    mk.add(
        InlineKeyboardButton("📢 الاشتراك بالقناة", url=CHANNEL_URL),
        InlineKeyboardButton("✅ فحص الاشتراك", callback_data="check_subscription"),
    )
    return mk

# Admin inline keyboards

def admin_main_kb() -> InlineKeyboardMarkup:
    mk = InlineKeyboardMarkup(row_width=2)
    maint = "تشغيل" if cfg.get("maintenance", False) else "إيقاف"
    paid = "مفعل" if cfg.get("paid_mode", False) else "موقوف"
    mk.add(
        InlineKeyboardButton("📊 الإحصائيات", callback_data="admin_stats"),
        InlineKeyboardButton("👥 إدارة المستخدمين", callback_data="admin_users"),
        InlineKeyboardButton("🛠️ الإعدادات", callback_data="admin_settings"),
        InlineKeyboardButton("📣 بث", callback_data="admin_broadcast"),
        InlineKeyboardButton(f"🧰 وضع الصيانة: {maint}", callback_data="admin_toggle_maint"),
        InlineKeyboardButton(f"💳 الوضع المدفوع: {paid}", callback_data="admin_toggle_paid"),
        InlineKeyboardButton("📁 السجل", callback_data="admin_logs"),
        InlineKeyboardButton("🧼 مسح السجل", callback_data="admin_clear_logs"),
        InlineKeyboardButton("⭐ إدارة VIP", callback_data="admin_vip_panel"),
    )
    return mk


def admin_users_kb() -> InlineKeyboardMarkup:
    mk = InlineKeyboardMarkup(row_width=2)
    mk.add(
        InlineKeyboardButton("➕ السماح لمستخدم", callback_data="admin_user_allow"),
        InlineKeyboardButton("➖ إزالة من السماح", callback_data="admin_user_remove_allow"),
        InlineKeyboardButton("🚫 حظر مستخدم", callback_data="admin_user_ban"),
        InlineKeyboardButton("✅ إلغاء الحظر", callback_data="admin_user_unban"),
        InlineKeyboardButton("📝 القائمة البيضاء", callback_data="admin_user_list_allow"),
        InlineKeyboardButton("📝 المحظورون", callback_data="admin_user_list_banned"),
        InlineKeyboardButton("⭐ تفعيل VIP", callback_data="admin_vip_activate"),
        InlineKeyboardButton("♻️ تمديد/تحديث VIP", callback_data="admin_vip_extend"),
        InlineKeyboardButton("🗑️ إلغاء VIP", callback_data="admin_vip_cancel"),
        InlineKeyboardButton("🔙 رجوع", callback_data="admin_back_main"),
    )
    return mk


def admin_settings_kb() -> InlineKeyboardMarkup:
    req_wl = "تشغيل" if cfg.get("require_whitelist", False) else "إيقاف"
    mk = InlineKeyboardMarkup(row_width=2)
    mk.add(
        InlineKeyboardButton("🌐 اللغة", callback_data="admin_set_lang"),
        InlineKeyboardButton("#️⃣ الحد الأقصى للنتائج", callback_data="admin_set_limit"),
        InlineKeyboardButton("🔑 api_token", callback_data="admin_set_api_token"),
        InlineKeyboardButton("🔗 api_url", callback_data="admin_set_api_url"),
        InlineKeyboardButton("🚫 الكلمات/الأرقام المحظورة", callback_data="admin_blocked_terms"),
        InlineKeyboardButton(f"🧾 شرط القائمة البيضاء: {req_wl}", callback_data="admin_toggle_require_wl"),
        InlineKeyboardButton("⭕ إيقاف النسخة المجانية" if not cfg.get("free_disabled", False) else "✅ تشغيل النسخة المجانية", callback_data="admin_toggle_free"),
        InlineKeyboardButton("🔙 رجوع", callback_data="admin_back_main"),
    )
    return mk


def back_kb(target: str) -> InlineKeyboardMarkup:
    mk = InlineKeyboardMarkup(row_width=1)
    mk.add(InlineKeyboardButton("🔙 رجوع", callback_data=target))
    return mk

# ==========================
# State management for admin prompts
# ==========================
# pending_actions[user_id] = {"action": str, "data": any}

pending_actions: Dict[int, Dict[str, Any]] = {}

# ==========================
# Handlers: User
# ==========================

# Prefix for AI web suggestion buttons
AI_WEB_KB_PREFIX = "ai_web_pick:"


def ai_refine_query_ar(text: str) -> str:
    """
    Use Groq (if available) to refine Arabic user text into concise search keywords.
    Falls back to the original text if Groq or API key isn't available.
    """
    import os
    try:
        from groq import Groq  # pip install groq
    except Exception:
        return text

    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        return text

    try:
        client = Groq(api_key=api_key)
        prompt = (
            "حلّل النص العربي وأخرج كلمات بحث قصيرة ومباشرة (3-8 كلمات) للعثور على مواقع مناسبة. "
            "أعد الكلمات مفصولة بفواصل فقط دون شرح.\n\n"
            f"النص: {text}"
        )
        resp = client.chat.completions.create(
            model="llama3-8b-8192",
            messages=[
                {"role": "system", "content": "You are a helpful assistant that creates concise web search keywords."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            max_tokens=64,
        )
        out = resp.choices[0].message.content.strip()
        return out or text
    except Exception:
        return text


def ai_find_sites_ar(text: str, max_sites: int = 6) -> List[str]:
    """
    ترشيح مواقع ذات صلة عالية بالنص العربي:
    - إن تضمّن النص دومينًا، نعيده مباشرةً.
    - نولّد استعلامات متعددة (النص الأصلي + صياغة ذكية + كلمات: موقع رسمي/شراء/متجر).
    - نجلب نتائج DDG وننقّيها وفق صلة العنوان/الوصف بالكلمات ووجود محتوى عربي.
    - نستبعد نطاقات غير ذات صلة (سوشيال ميديا/محركات البحث...)
    """
    refined = text  # لا نستخدم صقل تلقائي؛ التزم بنص المستخدم

    # DuckDuckGo search (prefer ddgs, fallback to legacy package)
    try:
        try:
            from ddgs import DDGS  # pip install ddgs
        except Exception:
            from duckduckgo_search import DDGS  # legacy fallback
        from urllib.parse import urlparse
    except Exception:
        return []

    try:
        # 1) إذا النص يحوي دومين واضح، أعده مباشرة
        doms_in_text = []
        try:
            doms_in_text = re.findall(r"([a-z0-9][a-z0-9-]*\.[a-z]{2,})", text, flags=re.IGNORECASE)
        except Exception:
            doms_in_text = []
        if doms_in_text:
            norm = []
            for d in doms_in_text:
                d = d.lower()
                if d.startswith("www."):
                    d = d[4:]
                if d and "." in d and d not in norm:
                    norm.append(d)
            return norm[:max_sites]

        # 2) إعداد كلمات مفتاحية بسيطة من النص
        raw_tokens = re.split(r"\s+|,|؛|،|\.|!|\?", text)
        stop = {"انا","اريد","بحث","عن","على","في","من","الى","مع","هذا","هذه","ذلك","ثم","او","و","يا","لو","هل","الي","إلى","من","عن","اذا","ليه","ليش"}
        keywords = [t.strip().lower() for t in raw_tokens if len(t.strip()) >= 3 and t.strip().lower() not in stop]
        keywords = keywords[:8]  # لا نطيل

        # 3) توليد عدّة استعلامات
        queries = []
        base_q = text.strip()
        if base_q:
            queries.append(base_q)
        if refined and refined.lower() != base_q.lower():
            queries.append(refined)
        # لا نضيف توسعات تلقائية مثل "موقع رسمي/شراء/متجر"

        # 4) إعداد قوائم الحجب والتقييم
        blocked_hosts = {
            "facebook.com","x.com","twitter.com","youtube.com","youtu.be","pinterest.com","reddit.com",
            "wikipedia.org","instagram.com","tiktok.com","linkedin.com","telegram.me","t.me",
            "medium.com","quora.com","duckduckgo.com","google.com","bing.com"
        }

        def contains_arabic(s: str) -> bool:
            try:
                return bool(re.search(r"[\u0600-\u06FF]", s or ""))
            except Exception:
                return False

        def relevance_score(title: str, body: str) -> int:
            # درجة صلة أدق للنصوص مثل: "ابحث عن موقع عراقي اسمه تسديد خاص بالدفع الالكتروني"
            score = 0
            title_l = (title or "").lower()
            body_l = (body or "").lower()
            blob = f"{title_l}\n{body_l}"

            # 1) لا نضيف تفضيل للغة — الالتزام بنص المستخدم فقط

            # 2) تطابق الكلمات المفتاحية
            for kw in keywords:
                if kw and kw in blob:
                    score += 2

            # 3) أنماط الاسم: "اسمه <كلمة>" أو وجود كلمة "تسديد" ذاتها
            m = re.search(r"اسمه\s+([\u0600-\u06FFA-Za-z0-9_-]{2,})", text)
            if m:
                name_kw = m.group(1).strip().lower()
                if name_kw and (name_kw in title_l or name_kw in body_l):
                    score += 4
            # التحقق من كلمات مرشّحة مباشرة من نص المستخدم حرفيًا (بدون تفضيلات مسبقة)
            for kw in [t for t in re.findall(r"[\u0600-\u06FFA-Za-z0-9_-]{3,}", text) if t not in {"ابحث","عن","على","في","من","الى","إلى","مع"}]:
                if kw.lower() in blob:
                    score += 1

            # 4) (ملغي) لا نستخدم تلميحات مجال الدفع الإلكتروني حتى لا نُفضّل مجالًا دون آخر

            # 5) (ملغي) لا نفضّل نطاقات معينة مثل .iq — الاختيار فقط وفق النص
            return score

        # 5) تنفيذ البحث وجمع الدومينات ذات الصلة فقط
        scored = []  # (score, domain)
        seen = set()
        with DDGS() as ddgs:
            for q in queries:
                for r in ddgs.text(q, region="xa-ar", safesearch="moderate", max_results=max_sites * 10):
                    url = (r.get("href") or r.get("url") or r.get("link") or "").strip()
                    title = (r.get("title") or "").strip()
                    body = (r.get("body") or r.get("snippet") or "").strip()
                    if not url:
                        continue
                    try:
                        host = urlparse(url).netloc.lower()
                        if host.startswith("www."):
                            host = host[4:]
                        if not host or "." not in host:
                            continue
                        if any(host == b or host.endswith("." + b) for b in blocked_hosts):
                            continue
                        s = relevance_score(title, body)
                        # لا نفضّل نطاقات بعينها مثل .iq — الالتزام بطلب المستخدم
                        # شرط صلة أدنى
                        if s < 2:
                            continue
                        if host in seen:
                            continue
                        seen.add(host)
                        scored.append((s, host))
                    except Exception:
                        continue

        # ترجيح الأعلى صلة
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [h for _, h in scored[:max_sites]]
    except Exception:
        return []

@bot.message_handler(commands=["start"])
def handle_start(message: Message):
    # تخزين بروفايل المستخدم عند أول تواصل
    profile = {
        "username": f"@{message.from_user.username}" if message.from_user.username else None,
        "first_name": message.from_user.first_name,
        "last_name": message.from_user.last_name,
    }
    cfg.add_user_if_new(message.from_user.id, profile)
    if cfg.get("maintenance") and not cfg.is_admin(message.from_user.id):
        bot.reply_to(message, "🚧 البوت تحت الصيانة حاليًا. نرجو المحاولة لاحقًا.\n" + CREDITS)
        return

    # بناء نص ترحيبي محسّن مع توضيح نوع الاشتراك والفروقات
    exp = cfg.vip_get_expiry(message.from_user.id)
    is_vip = bool(exp and exp > int(time.time()))
    status_line = (
        f"حالتك: ⭐ VIP — ينتهي في {datetime.datetime.fromtimestamp(exp).strftime('%Y-%m-%d %H:%M')}\n\n"
        if is_vip else
        "حالتك: مجانية — 10 نتائج لكل بحث.\n"
    )
    benefits = (
        "⚖️ الفروقات:\n\n"
        "- مجانية: تستلم حتى 10 حسابات فقط في ملف TXT لكل عملية بحث.\n"
        "- ⭐ المدفوعة: نتائج غير محدودة، أولوية في التنفيذ.\n\n"
        "للترقية إلى VIP، \nراسل المطوّر عبر الضغط هنا(https://t.me/AA_bA)."
    )
    text = (
        "مرحبًا بك 👋\n"
        "أنا بوت احترافي للبحث في قواعد البيانات وإرسال النتائج على هيئة ملف TXT.\n\n"
        + status_line + benefits 
    )
    # فحص الاشتراك الإجباري قبل عرض الواجهة
    if not is_member_of_channel(message.from_user.id):
        bot.send_message(
            message.chat.id,
            "⚠️ لا يمكنك استخدام البوت قبل الاشتراك في القناة المطلوبة.",
            reply_markup=force_subscribe_kb(),
        )
        return
    bot.send_message(message.chat.id, text, reply_markup=user_main_kb())


@bot.message_handler(commands=["help"])
def handle_help(message: Message):
    if not is_member_of_channel(message.from_user.id):
        bot.reply_to(message, "⚠️ اشترك أولًا بالقناة ثم اضغط فحص الاشتراك.", reply_markup=force_subscribe_kb())
        return
    help_text = (
        "ℹ️ المساعدة\n"
        "يمكنك البحث عن البيانات التالية:\n"
        "📧 البحث بالبريد الإلكتروني\n"
        "├ example@gmail.com - بحث بالبريد الكامل\n"
        "├ example@ - بحث دون اعتبار النطاق\n"
        "└ @gmail.com - بحث ضمن نطاق محدد\n"
        "👤 البحث بالاسم أو اللقب\n"
        "├ Petrov\n"
        "├ Petrov Maxim\n"
        "├ Petrov Sergeevich\n"
        "├ Maxim Sergeevich\n"
        "├ Petrov Maxim Sergeevich\n"
        "└ ShadowPlayer228\n"
        "� البحث برقم الهاتف\n"
        "├ +79002206090\n"
        "├ 79002206090\n"
        "└ 89002206090\n"
        "🔑 البحث بكلمة المرور\n"
        "└ 123qwe\n"
        "🚗 البحث عن سيارة\n"
        "├ O999МУ777 - بحث عن سيارات في روسيا\n"
        "├ ВО4561АХ - بحث عن سيارات عبر قانون المخالفات\n"
        "└ XTA21150053965897 - بحث برقم الهيكل (VIN)\n"
        "✈️ البحث عن حساب تيليجرام\n"
        "├ Petrov Ivan - بالاسم والكنية\n"
        "├ 314159265 - بالمعرّف (ID)\n"
        "└ Petivan - باسم المستخدم (username)\n"
        "� البحث عن حساب فيسبوك\n"
        "├ Petrov Ivan - بالاسم\n"
        "└ 314159265 - بالمعرّف (ID)\n"
        "🌟 البحث عن حساب فكونتاكتي (VK)\n"
        "├ Petrov Ivan - بالاسم والكنية\n"
        "└ 314159265 - بالمعرّف (ID)\n"
        "📸 البحث عن حساب إنستغرام\n"
        "├ Petrov Ivan - بالاسم والكنية\n"
        "└ 314159265 - بالمعرّف (ID)\n"
        "📍 البحث بعنوان IP\n"
        "└ 127.0.0.1\n"
        "📃 بحث جماعي عبر ملف (ترميز UTF-8)، سطر لكل طلب.\n"
        "الطلبات المركّبة بأي صيغة مدعومة:\n"
        "├ Petrov 79002206090\n"
        "├ Maxim Sergeevich 127.0.0.1\n"
        "├ Petrov Maxim Sergeevich 02/16/1995\n"
        "├ ShadowPlayer228 example@gmail.com\n"
        "├ Maxim Sergeevich Moscow\n"
        "├ example@gmail.com 123qwe\n"
        "└ ShadowPlayer228 16.08.1994\n"
        "يمكنك أيضًا البحث بعدة طلبات دفعةً واحدة؛ ضع كل طلب في سطر مستقل ليتم تنفيذها بالتوازي.\n"
        + CREDITS
    )
    bot.reply_to(message, help_text)


@bot.message_handler(commands=["vip"])
def handle_vip(message: Message):
    user_id = message.from_user.id
    exp = cfg.vip_get_expiry(user_id)
    if exp and exp > int(time.time()):
        dt = datetime.datetime.fromtimestamp(exp).strftime('%Y-%m-%d %H:%M')
        bot.reply_to(message, f"حالتك: ⭐ VIP\nتاريخ الانتهاء: {dt}\nيمكنك الاستمتاع بعدد غير محدود من النتائج.\n" + CREDITS)
    else:
        bot.reply_to(message, (
            "حالتك: مجانية.\n"
            "تحصل على 10 نتائج فقط لكل بحث.\n"
            "للترقية إلى VIP، راسل المطور: https://t.me/AA_bA\n"
        ) + CREDITS)


@bot.message_handler(commands=["admin"])
def handle_admin_cmd(message: Message):
    user_id = message.from_user.id
    cfg.add_user_if_new(user_id)

    # If no admins yet, the first /admin makes this user the super admin
    just_made_admin = cfg.add_admin_if_empty(user_id)

    if not cfg.is_admin(user_id):
        bot.reply_to(message, "هذه المنطقة مخصصة للمدراء فقط.")
        return

    title = "لوحة الادمن الرئيسية" + (" (تم تعيينك مديرًا)" if just_made_admin else "")
    summary = admin_summary_text()
    bot.send_message(message.chat.id, f"{title}\n\n{summary}\n\n" + CREDITS, reply_markup=admin_main_kb())


def admin_summary_text() -> str:
    users = cfg.get("users", []) or []
    admins = cfg.get("admins", []) or []
    banned = cfg.get("banned", []) or []
    whitelist = cfg.get("whitelist", []) or []
    return (
        "📊 ملخص سريع:\n"
        f"- عدد المستخدمين: {len(users)}\n"
        f"- عدد الأدمن: {len(admins)}\n"
        f"- المحظورون: {len(banned)}\n"
        f"- القائمة البيضاء (VIP): {len(whitelist)}\n"
        f"- وضع الصيانة: {'مفعل' if cfg.get('maintenance') else 'غير مفعل'}\n"
        f"- النسخة المجانية: {'مفعلة' if not cfg.get('free_disabled') else 'موقوفة'}\n"
        f"- الوضع المدفوع: {'مفعل' if cfg.get('paid_mode') else 'موقوف'}\n"
        f"- شرط القائمة البيضاء: {'مفعل' if cfg.get('require_whitelist') else 'غير مفعل'}\n"
        f"- اللغة: {cfg.get('lang')} | limit: {cfg.get('limit')}\n"
    )


@bot.message_handler(func=lambda m: m.text == "👤 حسابي")
def handle_account(message: Message):
    user_id = message.from_user.id
    profile = {
        "username": f"@{message.from_user.username}" if message.from_user.username else None,
        "first_name": message.from_user.first_name,
        "last_name": message.from_user.last_name,
    }
    cfg.add_user_if_new(user_id, profile)
    status_parts = []
    status_parts.append(f"معرفك: {user_id}")
    status_parts.append(f"الوصول: {'مسموح' if user_has_access(user_id) else 'مرفوض'}")
    status_parts.append(f"محظور: {'نعم' if cfg.is_banned(user_id) else 'لا'}")
    status_parts.append(f"ضمن القائمة البيضاء: {'نعم' if cfg.is_whitelisted(user_id) else 'لا'}")
    status_parts.append(f"شرط القائمة البيضاء: {'مفعل' if cfg.get('require_whitelist') else 'غير مفعل'}")
    bot.reply_to(message, "\n".join(status_parts) + "\n" + CREDITS)


@bot.message_handler(func=lambda m: m.text == "ℹ️ مساعدة")
def handle_help_btn(message: Message):
    if not is_member_of_channel(message.from_user.id):
        bot.reply_to(message, "⚠️ اشترك أولًا بالقناة ثم اضغط فحص الاشتراك.", reply_markup=force_subscribe_kb())
        return
    # نص مساعدة احترافي ومختصر
    exp = cfg.vip_get_expiry(message.from_user.id)
    is_vip = bool(exp and exp > int(time.time()))
    status_line = (
        f"حالتك: ⭐ VIP — ينتهي في {datetime.datetime.fromtimestamp(exp).strftime('%Y-%m-%d %H:%M')}\n"
        if is_vip else
        "حالتك: مجانية — 10 نتائج لكل بحث.\n"
    )
    txt = (
        "ℹ️ المساعدة — دليل سريع\n\n"
        + status_line +
        "طريقة الاستخدام:\n"
        "1) اضغط \"🔎 بحث\" ثم أرسل عبارة البحث (إيميل، اسم، رقم، IP، ...).\n"
        "2) سيصلك ملف TXT بنتائج مطابقة.\n"
        "3) استخدم \"🤖 ذكاء اصطناعي\" للحصول على ترشيحات مواقع ذات صلة (اختياري).\n\n"
        "الخطط:\n"
        "- مجانية: حتى 10 حسابات في كل عملية بحث.\n"
        "- ⭐ VIP: نتائج غير محدودة وأولوية في التنفيذ. للترقية راسل المطور: https://t.me/AA_bA\n\n"
        "ملاحظات:\n"
        "- قد تُحجب بعض الاستعلامات إذا تضمنت كلمات أو أرقام محظورة.\n"
        "- تأكد من الاشتراك في القناة المطلوبة لتتمكن من استخدام البوت.\n"
    )
    bot.reply_to(message, txt)


@bot.message_handler(func=lambda m: m.text == "🔎 بحث")
def handle_search_request(message: Message):
    user_id = message.from_user.id
    if not is_member_of_channel(user_id):
        bot.reply_to(message, "⚠️ لا يمكنك استخدام البوت قبل الاشتراك في القناة.", reply_markup=force_subscribe_kb())
        return
    if cfg.get("maintenance") and not cfg.is_admin(user_id):
        bot.reply_to(message, "🚧 البوت تحت الصيانة حاليًا. نرجو المحاولة لاحقًا.\n" + CREDITS)
        return
    if not user_has_access(user_id):
        bot.reply_to(message, "⚠️ عذرًا، لا تملك صلاحية استخدام هذا البوت حاليًا.")
        return
    pending_actions[user_id] = {"action": "await_search"}
    bot.reply_to(message, "✍️ أرسل الآن عبارة البحث (إيميل، رقم، اسم، IP...).")


@bot.message_handler(func=lambda m: m.text == "🤖 ذكاء اصطناعي")
def handle_ai_button(message: Message):
    user_id = message.from_user.id
    if not is_member_of_channel(user_id):
        bot.reply_to(message, "⚠️ اشترك أولًا بالقناة ثم اضغط فحص الاشتراك.", reply_markup=force_subscribe_kb())
        return
    if cfg.get("maintenance") and not cfg.is_admin(user_id):
        bot.reply_to(message, "🚧 البوت تحت الصيانة حاليًا. نرجو المحاولة لاحقًا.\n" + CREDITS)
        return
    pending_actions[user_id] = {"action": "await_ai_query"}
    bot.reply_to(message, "🤖 أرسل العبارة للحصول على ترشيحات مواقع ذات صلة. سيتم عرض النتائج كأزرار قابلة للنقر.")


@bot.message_handler(content_types=["text"])
def handle_text(message: Message):
    user_id = message.from_user.id
    text = message.text or ""

    # Handle admin pending actions first
    if user_id in pending_actions:
        action = pending_actions[user_id].get("action")
        if action == "await_search":
            # تحقق من الكلمات/الأرقام المحظورة قبل تنفيذ البحث
            blocked = [str(x).strip() for x in (cfg.get("blocked_terms", []) or []) if str(x).strip()]
            lowered = text.lower()
            if any(term.lower() in lowered for term in blocked):
                pending_actions.pop(user_id, None)
                bot.reply_to(message, "هذا الاستعلام يحتوي على كلمات/أرقام محظورة ولا يمكن البحث به.")
                return
            pending_actions.pop(user_id, None)
            do_search_and_send(message, text)
            return
        if action == "await_ai_query":
            pending_actions.pop(user_id, None)
            # نفّذ اقتراحات المواقع كجلسة أزرار قابلة للتصفّح
            sites = ai_find_sites_ar(text, max_sites=AI_PAGE_SIZE * 3)
            if not sites:
                bot.reply_to(message, "لم أعثر على مواقع مناسبة لهذه العبارة.")
                return
            session_id = f"{message.chat.id}:{message.message_id}:{int(time.time())}"
            ai_web_sessions[session_id] = {"sites": sites, "page": 0, "query": text}
            def page_markup(sess_id: str, page: int) -> InlineKeyboardMarkup:
                mk = InlineKeyboardMarkup(row_width=2)
                start = page * AI_PAGE_SIZE
                end = start + AI_PAGE_SIZE
                chunk = sites[start:end]
                for domain in chunk:
                    mk.add(InlineKeyboardButton(domain, callback_data=f"{AI_WEB_KB_PREFIX}{domain}"))
                if end < len(sites):
                    mk.add(InlineKeyboardButton("➡️ المزيد", callback_data=f"{AI_WEB_MORE_PREFIX}{sess_id}:{page+1}"))
                mk.add(InlineKeyboardButton("إلغاء", callback_data=f"{AI_WEB_KB_PREFIX}cancel"))
                return mk
            bot.reply_to(message, "اختر موقعًا للانتقال إليه:", reply_markup=page_markup(session_id, 0))
            return
        elif action == "admin_allow_user":
            pending_actions.pop(user_id, None)
            try:
                target_id = int(text.strip())
                cfg.allow_user(target_id)
                bot.reply_to(message, f"تم السماح للمستخدم: {target_id}")
            except Exception:
                bot.reply_to(message, "معرف غير صالح.")
            return
        elif action == "admin_remove_allowed":
            pending_actions.pop(user_id, None)
            try:
                target_id = int(text.strip())
                cfg.remove_allowed(target_id)
                bot.reply_to(message, f"تمت إزالة المستخدم من السماح: {target_id}")
            except Exception:
                bot.reply_to(message, "معرف غير صالح.")
            return
        elif action == "admin_ban_user":
            pending_actions.pop(user_id, None)
            try:
                target_id = int(text.strip())
                cfg.ban_user(target_id)
                bot.reply_to(message, f"تم حظر المستخدم: {target_id}")
            except Exception:
                bot.reply_to(message, "معرف غير صالح.")
            return
        elif action == "admin_unban_user":
            pending_actions.pop(user_id, None)
            try:
                target_id = int(text.strip())
                cfg.unban_user(target_id)
                bot.reply_to(message, f"تم إلغاء حظر المستخدم: {target_id}")
            except Exception:
                bot.reply_to(message, "معرف غير صالح.")
            return
        elif action == "admin_broadcast":
            pending_actions.pop(user_id, None)
            do_broadcast(user_id, text)
            return
        elif action == "admin_set_limit":
            pending_actions.pop(user_id, None)
            try:
                new_limit = int(text.strip())
                cfg.set("limit", max(1, new_limit))
                bot.reply_to(message, f"تم تحديث limit إلى: {new_limit}")
            except Exception:
                bot.reply_to(message, "رقم غير صالح.")
            return
        elif action == "admin_set_lang":
            pending_actions.pop(user_id, None)
            cfg.set("lang", text.strip() or DEFAULT_LANG)
            bot.reply_to(message, f"تم تحديث اللغة إلى: {cfg.get('lang')}")
            return
        elif action == "admin_set_api_token":
            pending_actions.pop(user_id, None)
            cfg.set("api_token", text.strip())
            bot.reply_to(message, "تم تحديث api_token.")
            return
        elif action == "admin_set_api_url":
            pending_actions.pop(user_id, None)
            cfg.set("api_url", text.strip() or DEFAULT_API_URL)
            bot.reply_to(message, f"تم تحديث api_url إلى: {cfg.get('api_url')}")
            return
        elif action == "admin_bt_add":
            pending_actions.pop(user_id, None)
            term = text.strip()
            if not term:
                bot.reply_to(message, "نص فارغ.")
                return
            blocked = set(cfg.get("blocked_terms", []) or [])
            blocked.add(term)
            cfg.set("blocked_terms", list(blocked))
            bot.reply_to(message, f"تمت إضافة '{term}' إلى القائمة المحظورة.")
            return
        elif action == "admin_bt_remove":
            pending_actions.pop(user_id, None)
            term = text.strip()
            blocked = set(cfg.get("blocked_terms", []) or [])
            if term in blocked:
                blocked.remove(term)
                cfg.set("blocked_terms", list(blocked))
                bot.reply_to(message, f"تمت إزالة '{term}' من القائمة المحظورة.")
            else:
                # جرّب إزالة بدون حساسية الأحرف
                lowered = {b.lower(): b for b in blocked}
                if term.lower() in lowered:
                    real = lowered[term.lower()]
                    blocked.remove(real)
                    cfg.set("blocked_terms", list(blocked))
                    bot.reply_to(message, f"تمت إزالة '{real}' من القائمة المحظورة.")
                else:
                    bot.reply_to(message, "العنصر غير موجود في القائمة.")
            return
        elif action == "admin_vip_activate":
            pending_actions.pop(user_id, None)
            try:
                parts = text.strip().split()
                if len(parts) != 2:
                    bot.reply_to(message, "صيغة غير صحيحة. أرسل: user_id ثم المدة (7 أو 14 أو 30) يوم.")
                    return
                target_id = int(parts[0])
                days = int(parts[1])
                if days not in (7, 14, 30):
                    bot.reply_to(message, "المدة يجب أن تكون 7 أو 14 أو 30 يوم.")
                    return
                exp = int(time.time()) + days * 86400
                cfg.vip_set(target_id, exp)
                dt = datetime.datetime.fromtimestamp(exp).strftime('%Y-%m-%d %H:%M')
                bot.reply_to(message, f"تم تفعيل VIP للمستخدم {target_id} حتى {dt}.")
                try:
                    bot.send_message(target_id, f"✅ تم تفعيل اشتراك ⭐ VIP لك حتى {dt}. استمتع بعدد غير محدود من النتائج.\n" + CREDITS)
                except Exception:
                    pass
            except Exception:
                bot.reply_to(message, "قيمة غير صحيحة. مثال: 123456789 14")
            return
        elif action == "admin_vip_extend":
            pending_actions.pop(user_id, None)
            try:
                parts = text.strip().split()
                if len(parts) != 2:
                    bot.reply_to(message, "صيغة غير صحيحة. أرسل: user_id ثم المدة لإضافة أيام (7 أو 14 أو 30).")
                    return
                target_id = int(parts[0])
                days = int(parts[1])
                if days not in (7, 14, 30):
                    bot.reply_to(message, "المدة يجب أن تكون 7 أو 14 أو 30 يوم.")
                    return
                curr = cfg.vip_get_expiry(target_id) or int(time.time())
                if curr < int(time.time()):
                    curr = int(time.time())
                exp = curr + days * 86400
                cfg.vip_set(target_id, exp)
                dt = datetime.datetime.fromtimestamp(exp).strftime('%Y-%m-%d %H:%M')
                bot.reply_to(message, f"تم تمديد VIP للمستخدم {target_id} حتى {dt}.")
                try:
                    bot.send_message(target_id, f"♻️ تم تمديد اشتراك ⭐ VIP حتى {dt}.\n" + CREDITS)
                except Exception:
                    pass
            except Exception:
                bot.reply_to(message, "قيمة غير صحيحة. مثال: 123456789 7")
            return
        elif action == "admin_vip_cancel":
            pending_actions.pop(user_id, None)
            try:
                target_id = int(text.strip())
                cfg.vip_remove(target_id)
                bot.reply_to(message, f"تم إلغاء اشتراك VIP للمستخدم {target_id}.")
                try:
                    bot.send_message(target_id, "❌ تم إلغاء اشتراك VIP. تم الرجوع إلى النسخة المجانية (10 نتائج).\n" + CREDITS)
                except Exception:
                    pass
            except Exception:
                bot.reply_to(message, "معرف غير صالح.")
            return

    # If no pending action: نفّذ البحث مباشرة من أي نص
    # تجنب معالجة الأوامر
    if text.startswith("/"):
        return
    # تجنب تكرار معالجة أزرار الواجهة (تمتلك معالجاتها الخاصة)
    if text in ("👤 حسابي", "ℹ️ مساعدة", "🔎 بحث"):
        return
    # فحص الاشتراك الإجباري
    if not is_member_of_channel(user_id):
        bot.reply_to(message, "⚠️ اشترك أولًا بالقناة ثم اضغط فحص الاشتراك.", reply_markup=force_subscribe_kb())
        return

    # AI web suggestions (only if intent indicates websites)
    want_sites = False
    try:
        # كلمات تدل على نية البحث عن موقع/متجر
        if re.search(r"(?:^|\b)(?:موقع|مواقع|دومين|domain|site|متجر|شراء|بيع|بطاقات|كروت|شحن)(?:\b|$)", text, flags=re.IGNORECASE):
            want_sites = True
        # أو إذا وُجد نمط دومين داخل النص
        elif re.search(r"[a-z0-9][a-z0-9-]*\.[a-z]{2,}", text, flags=re.IGNORECASE):
            want_sites = True
    except Exception:
        want_sites = False

    # تم إلغاء نمط التشغيل الخاص بالذكاء الاصطناعي داخل النصوص. استخدم زر "🤖 ذكاء اصطناعي".

    # تم إلغاء التشغيل التلقائي لاقتراحات المواقع. لتفعيل الذكاء الاصطناعي استخدم زر "🤖 ذكاء اصطناعي" فقط.
    # لا شيء هنا الآن.

    # تحقق من الكلمات/الأرقام المحظورة قبل تنفيذ البحث
    blocked = [str(x).strip() for x in (cfg.get("blocked_terms", []) or []) if str(x).strip()]
    lowered = text.lower()
    if any(term.lower() in lowered for term in blocked):
        bot.reply_to(message, "هذا الاستعلام يحتوي على كلمات/أرقام محظورة ولا يمكن البحث به.")
        return
    # نفّذ البحث مباشرة
    do_search_and_send(message, text)


def do_search_and_send(message: Message, query: str, requester_id: Optional[int] = None, requester_username: Optional[str] = None):
    user_id = requester_id or message.from_user.id
    if cfg.get("maintenance") and not cfg.is_admin(user_id):
        bot.reply_to(message, "🚧 البوت تحت الصيانة حاليًا. نرجو المحاولة لاحقًا.\n" + CREDITS)
        return
    if not user_has_access(user_id):
        bot.reply_to(message, "عذرًا، لا تملك صلاحية البحث.")
        return

    bot.send_chat_action(message.chat.id, "typing")
    uname = requester_username or (f"@{message.from_user.username}" if getattr(message.from_user, "username", None) else None)
    who = uname or str(user_id)
    log_line(f"Search request by {who}: '{query}'")

    # تحديد حد النتائج حسب النسخة
    exp = cfg.vip_get_expiry(user_id)
    is_vip = bool(exp and exp > int(time.time()))
    base_reports = fetch_report_from_api(query) or []
    if not base_reports:
        log_line(f"No results for {who}: '{query}'")
        bot.reply_to(message, "لم يتم العثور على نتائج أو حدث خطأ.\n" + CREDITS)
        return
    reports = base_reports if is_vip else base_reports[:10]  # 10 فقط للنسخة المجانية

    txt = compose_txt_from_reports(reports, query)
    file_name = f"search_{int(time.time())}.txt"
    bio = io.BytesIO(txt.encode("utf-8"))
    bio.name = file_name
    try:
        cap = (
            f"تم توليد ملف النتائج للاستعلام: {query}\n"
            + ("نسختك: VIP (مفتوحة).\n" if is_vip else "نسختك: مجانية (10 نتائج).\n")
            + CREDITS
        )
        bot.send_document(message.chat.id, document=bio, caption=cap)
        log_line(f"Search done for {who}: '{query}' -> {len(reports)}/{len(base_reports)} blocks")
    except Exception as e:
        log_line(f"Failed to send txt to {who}: {e}")
        bot.reply_to(message, "تعذر إرسال الملف.")


# ==========================
# Handlers: Admin callbacks
# ==========================

@bot.callback_query_handler(func=lambda c: c.data == "check_subscription")
def handle_check_subscription(call: CallbackQuery):
    user_id = call.from_user.id
    if is_member_of_channel(user_id):
        bot.answer_callback_query(call.id, "تم التحقق: أنت مشترك ✅")
        try:
            bot.edit_message_text(
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                text="تم التحقق من الاشتراك. يمكنك الآن استخدام البوت.\n" + CREDITS,
                reply_markup=user_main_kb(),
            )
        except Exception:
            bot.send_message(call.message.chat.id, "تم التحقق من الاشتراك. يمكنك الآن استخدام البوت.\n" + CREDITS, reply_markup=user_main_kb())
    else:
        bot.answer_callback_query(call.id, "لا تزال غير مشترك ❌")


@bot.callback_query_handler(func=lambda c: c.data and (c.data.startswith(AI_WEB_KB_PREFIX) or c.data.startswith(AI_WEB_MORE_PREFIX)))
def handle_ai_web_buttons(call: CallbackQuery):
    user_id = call.from_user.id
    if not is_member_of_channel(user_id):
        bot.answer_callback_query(call.id, "اشترك أولًا")
        return
    data = call.data

    # زر الإلغاء
    if data == f"{AI_WEB_KB_PREFIX}cancel":
        bot.answer_callback_query(call.id, "تم الإلغاء")
        try:
            bot.edit_message_text(chat_id=call.message.chat.id, message_id=call.message.message_id, text="تم الإلغاء.")
        except Exception:
            pass
        return

    # زر المزيد
    if data.startswith(AI_WEB_MORE_PREFIX):
        try:
            # الشكل: aiweb_more:<session_id>:<page>
            rest = data[len(AI_WEB_MORE_PREFIX):]
            sess_id, page_str = rest.rsplit(":", 1)
            page = int(page_str)
            sess = ai_web_sessions.get(sess_id)
            if not sess:
                bot.answer_callback_query(call.id, "انتهت الجلسة، أعد الإرسال")
                return
            sites = sess.get("sites", [])
            start = page * AI_PAGE_SIZE
            end = start + AI_PAGE_SIZE
            chunk = sites[start:end]
            mk = InlineKeyboardMarkup(row_width=2)
            for domain in chunk:
                mk.add(InlineKeyboardButton(domain, callback_data=f"{AI_WEB_KB_PREFIX}{domain}"))
            if end < len(sites):
                mk.add(InlineKeyboardButton("➡️ المزيد", callback_data=f"{AI_WEB_MORE_PREFIX}{sess_id}:{page+1}"))
            mk.add(InlineKeyboardButton("إلغاء", callback_data=f"{AI_WEB_KB_PREFIX}cancel"))
            # تحديث الرسالة
            try:
                bot.edit_message_reply_markup(chat_id=call.message.chat.id, message_id=call.message.message_id, reply_markup=mk)
            except Exception:
                try:
                    bot.edit_message_text(chat_id=call.message.chat.id, message_id=call.message.message_id, text="اختر موقعًا للبحث عنه:", reply_markup=mk)
                except Exception:
                    pass
            bot.answer_callback_query(call.id)
            return
        except Exception:
            bot.answer_callback_query(call.id, "خطأ")
            return

    # اختيار موقع
    if data.startswith(AI_WEB_KB_PREFIX):
        domain = data[len(AI_WEB_KB_PREFIX):]
        if not domain:
            bot.answer_callback_query(call.id, "غير صالح")
            return
        msg = call.message
        try:
            bot.edit_message_text(
                chat_id=msg.chat.id,
                message_id=msg.message_id,
                text=f"جارٍ البحث عن: {domain}\n" + CREDITS,
            )
        except Exception:
            pass
        requester_un = f"@{call.from_user.username}" if getattr(call.from_user, "username", None) else None
        do_search_and_send(msg, domain, requester_id=call.from_user.id, requester_username=requester_un)


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("admin"))
def handle_admin_callbacks(call: CallbackQuery):
    user_id = call.from_user.id
    if not cfg.is_admin(user_id):
        bot.answer_callback_query(call.id, "غير مصرح")
        return

    data = call.data
    if data == "admin_stats":
        bot.edit_message_text(
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            text=admin_summary_text() + "\n" + CREDITS,
            reply_markup=admin_main_kb(),
        )
    elif data == "admin_users":
        # عرض قائمة مستخدمين بشكل احترافي مع أسماء المستخدمين + حالة VIP وتاريخ الانتهاء
        users = cfg.get("users", []) or []
        profiles = cfg.get("profiles", {}) or {}
        vip_map: Dict[str, Any] = cfg.get("vip", {}) or {}
        lines = ["👥 إدارة المستخدمين:"]
        for uid in users[:200]:  # حد أقصى للعرض لتجنب طول الرسائل
            p = profiles.get(str(uid)) or {}
            uname = p.get("username") or f"{p.get('first_name','')} {p.get('last_name','')}".strip() or "(بدون اسم)"
            exp = vip_map.get(str(int(uid)))
            if exp and int(exp) > int(time.time()):
                dt = datetime.datetime.fromtimestamp(int(exp)).strftime('%Y-%m-%d')
                vip_flag = f"⭐ VIP حتى {dt}"
            else:
                vip_flag = "مجاني"
            lines.append(f"• {uname} — ID: {uid} — {vip_flag}")
        if len(users) > 200:
            lines.append(f"... وغيرهم {len(users)-200} مستخدم")
        bot.edit_message_text(
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            text="\n".join(lines),
            reply_markup=admin_users_kb(),
        )
    elif data == "admin_settings":
        bot.edit_message_text(
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            text=(
                "الإعدادات العامة:\n"
                "- تحكم في اللغة، حدود النتائج، مفاتيح API.\n"
                "- إدارة النسخة المجانية وشرط القائمة البيضاء.\n"
            ),
            reply_markup=admin_settings_kb(),
        )
    elif data == "admin_blocked_terms":
        # قائمة فرعية لإدارة الكلمات المحظورة
        mk = InlineKeyboardMarkup(row_width=2)
        mk.add(
            InlineKeyboardButton("➕ إضافة كلمة/رقم", callback_data="admin_bt_add"),
            InlineKeyboardButton("➖ حذف كلمة/رقم", callback_data="admin_bt_remove"),
            InlineKeyboardButton("📝 عرض القائمة", callback_data="admin_bt_list"),
            InlineKeyboardButton("🔙 رجوع", callback_data="admin_settings"),
        )
        bot.edit_message_text(
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            text="إدارة الكلمات/الأرقام المحظورة:",
            reply_markup=mk,
        )
    elif data == "admin_broadcast":
        pending_actions[user_id] = {"action": "admin_broadcast"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل الآن نص الرسالة ليتم بثها لجميع المستخدمين.")
    elif data == "admin_toggle_maint":
        cur = bool(cfg.get("maintenance"))
        cfg.set("maintenance", not cur)
        bot.edit_message_text(
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            text=f"تم تغيير وضع الصيانة إلى: {'مفعل' if not cur else 'غير مفعل'}\n" + CREDITS,
            reply_markup=admin_main_kb(),
        )
    elif data == "admin_toggle_paid":
        cur = bool(cfg.get("paid_mode"))
        cfg.set("paid_mode", not cur)
        status = 'مفعل' if not cur else 'موقوف'
        bot.edit_message_text(
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            text=(
                f"تم تغيير وضع البوت إلى: {status}.\n\n"
                "الوضع المدفوع يعني أن الوصول سيكون فقط للمستخدمين المفعلين (القائمة البيضاء).\n"
                "لشراء النسخة المدفوعة، يرجى التواصل مع المطور للتفعيل.\n"
                + CREDITS
            ),
            reply_markup=admin_main_kb(),
        )
    elif data == "admin_logs":
        try:
            if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 0:
                with open(LOG_PATH, "rb") as f:
                    bot.send_document(call.message.chat.id, f, caption=CREDITS, reply_markup=back_kb("admin_back_main"))
            else:
                bot.edit_message_text(
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    text="لا يوجد سجل بعد",
                    reply_markup=admin_main_kb(),
                )
        except Exception:
            bot.answer_callback_query(call.id, "تعذر إرسال السجل")
    elif data == "admin_clear_logs":
        try:
            with _log_lock:
                open(LOG_PATH, "w", encoding="utf-8").close()
            bot.answer_callback_query(call.id, "تم مسح السجل")
            bot.edit_message_text(
                chat_id=call.message.chat.id,
                message_id=call.message.message_id,
                text="تم مسح ملف السجل بنجاح.\n" + CREDITS,
                reply_markup=admin_main_kb(),
            )
        except Exception as e:
            bot.answer_callback_query(call.id, f"فشل المسح: {e}")
    elif data == "admin_back_main":
        bot.edit_message_text(
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            text="لوحة الادمن الرئيسية\n" + admin_summary_text() + "\n" + CREDITS,
            reply_markup=admin_main_kb(),
        )
    elif data == "admin_vip_panel":
        # لوحة VIP: عرض قائمة المشتركين ونصوص إرشادية
        vip_map: Dict[str, Any] = cfg.get("vip", {}) or {}
        profiles = cfg.get("profiles", {}) or {}
        if not vip_map:
            txt = "لا يوجد مشتركون VIP حاليًا."
        else:
            lines = ["⭐ مشتركون VIP:"]
            for uid_str, exp in list(vip_map.items())[:200]:
                uid = int(uid_str)
                p = profiles.get(uid_str) or {}
                uname = p.get("username") or f"{p.get('first_name','')} {p.get('last_name','')}".strip() or f"ID:{uid}"
                dt = datetime.datetime.fromtimestamp(int(exp)).strftime('%Y-%m-%d %H:%M')
                lines.append(f"• {uname} — حتى {dt}")
            if len(vip_map) > 200:
                lines.append(f"... وغيرهم {len(vip_map)-200} مشترك")
            txt = "\n".join(lines)
        mk = InlineKeyboardMarkup(row_width=2)
        mk.add(
            InlineKeyboardButton("⭐ تفعيل VIP", callback_data="admin_vip_activate"),
            InlineKeyboardButton("♻️ تمديد VIP", callback_data="admin_vip_extend"),
            InlineKeyboardButton("🗑️ إلغاء VIP", callback_data="admin_vip_cancel"),
            InlineKeyboardButton("🔙 رجوع", callback_data="admin_back_main"),
        )
        bot.edit_message_text(
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            text=txt + "\n\nاختر إجراء لإدارة اشتراكات VIP.",
            reply_markup=mk,
        )
    elif data == "admin_vip_activate":
        pending_actions[user_id] = {"action": "admin_vip_activate"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل: user_id ثم المدة (7 أو 14 أو 30) يوم. مثال: 123456789 14")
    elif data == "admin_vip_extend":
        pending_actions[user_id] = {"action": "admin_vip_extend"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل: user_id ثم المدة لإضافة أيام (7 أو 14 أو 30). مثال: 123456789 7")
    elif data == "admin_vip_cancel":
        pending_actions[user_id] = {"action": "admin_vip_cancel"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل: user_id لإلغاء اشتراك VIP")
    elif data == "admin_user_allow":
        pending_actions[user_id] = {"action": "admin_allow_user"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل معرف المستخدم (ID) للسماح له.")
    elif data == "admin_user_remove_allow":
        pending_actions[user_id] = {"action": "admin_remove_allowed"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل معرف المستخدم (ID) لإزالته من القائمة البيضاء.")
    elif data == "admin_user_ban":
        pending_actions[user_id] = {"action": "admin_ban_user"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل معرف المستخدم (ID) لحظره.")
    elif data == "admin_user_unban":
        pending_actions[user_id] = {"action": "admin_unban_user"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل معرف المستخدم (ID) لإلغاء حظره.")
    elif data == "admin_user_list_allow":
        wl = cfg.get("whitelist", []) or []
        text = "القائمة البيضاء:\n" + ("\n".join(map(str, wl)) if wl else "(فارغة)")
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, text, reply_markup=back_kb("admin_users"))
    elif data == "admin_user_list_banned":
        banned = cfg.get("banned", []) or []
        text = "المحظورون:\n" + ("\n".join(map(str, banned)) if banned else "(فارغة)")
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, text, reply_markup=back_kb("admin_users"))
    elif data == "admin_set_limit":
        pending_actions[user_id] = {"action": "admin_set_limit"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل قيمة limit (رقم).")
    elif data == "admin_set_lang":
        pending_actions[user_id] = {"action": "admin_set_lang"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل رمز اللغة (مثل ar أو en).")
    elif data == "admin_set_api_token":
        pending_actions[user_id] = {"action": "admin_set_api_token"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل api_token الجديد.")
    elif data == "admin_set_api_url":
        pending_actions[user_id] = {"action": "admin_set_api_url"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل api_url الجديد.")
    elif data == "admin_toggle_free":
        cur = bool(cfg.get("free_disabled"))
        cfg.set("free_disabled", not cur)
        status = 'موقوفة' if not cur else 'مفعلة'
        bot.edit_message_text(
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            text=f"تم تغيير حالة النسخة المجانية إلى: {status}\n" + CREDITS,
            reply_markup=admin_settings_kb(),
        )
    elif data == "admin_toggle_require_wl":
        cur = bool(cfg.get("require_whitelist"))
        cfg.set("require_whitelist", not cur)
        bot.edit_message_text(
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            text=f"تم تغيير شرط القائمة البيضاء إلى: {'مفعل' if not cur else 'غير مفعل'}\n" + CREDITS,
            reply_markup=admin_settings_kb(),
        )
    elif data == "admin_bt_add":
        pending_actions[user_id] = {"action": "admin_bt_add"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل الكلمة/الرقم المراد منعه (حسّاس لحالة الأحرف؟ لا، سيتم الفحص بدون حساسية).")
    elif data == "admin_bt_remove":
        pending_actions[user_id] = {"action": "admin_bt_remove"}
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, "أرسل الكلمة/الرقم المراد إزالته من المنع.")
    elif data == "admin_bt_list":
        blocked = cfg.get("blocked_terms", []) or []
        text = "القائمة المحظورة:\n" + ("\n".join(map(str, blocked)) if blocked else "(فارغة)")
        bot.answer_callback_query(call.id)
        bot.send_message(call.message.chat.id, text, reply_markup=back_kb("admin_blocked_terms"))
    else:
        bot.answer_callback_query(call.id)


# ==========================
# Admin: broadcast
# ==========================

def do_broadcast(admin_id: int, text: str):
    users: List[int] = cfg.get("users", []) or []
    ok = 0
    fail = 0
    for uid in users:
        try:
            bot.send_message(uid, text + "\n" + CREDITS)
            ok += 1
        except Exception:
            fail += 1
            continue
    bot.send_message(admin_id, f"تم الإرسال: {ok} | فشل: {fail}")
    log_line(f"Broadcast by {admin_id}: ok={ok}, fail={fail}")


# ==========================
# Polling
# ==========================

def run_polling():
    while True:
        try:
            bot.infinity_polling(timeout=10, long_polling_timeout=5)
        except Exception as e:
            log_line(f"Polling error: {e}")
            time.sleep(3)


if __name__ == "__main__":
    run_polling()