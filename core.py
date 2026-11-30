import os

import time

import json

import uuid

from datetime import datetime, timedelta

from bson.objectid import ObjectId

import urllib.parse

import re

import jwt

import httpx

from fastapi import FastAPI, Request, Form, UploadFile, File, Response

from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse

from jinja2 import Template

from passlib.context import CryptContext

from motor.motor_asyncio import AsyncIOMotorClient

from dotenv import load_dotenv

from pymongo.errors import DuplicateKeyError

app = FastAPI(title="Test Platform")

_control_token_cache = {"token": None}

async def get_control_session_token():
    import hashlib
    pwd = await get_testcontrol_password()
    return hashlib.sha256(f"control_session:{pwd}".encode()).hexdigest()[:40]

async def refresh_control_token_cache():
    try:
        _control_token_cache["token"] = await get_control_session_token()
    except Exception as e:
        print(f"Control token refresh error: {e}")

async def control_user_restriction(request: Request, call_next):
    path = request.url.path

    if request.cookies.get("control_token"):
        await refresh_control_token_cache()

    is_admin = request.cookies.get("admin_token") == "verified"
    has_control = is_control_authorized(request)

    if path.startswith("/api/admin/help") and not is_admin:
        return JSONResponse(status_code=403, content={"error": "Admin only"})

    if not is_admin and has_control:
        admin_features = {
            "premium", "premium-list", "free-users", "helpchat",
            "active-users", "user-activity", "update-plans",
            "testcontrol-settings", "telegram-health",
            "delete-user", "add-premium", "remove-premium",
            "toggle-admin-online", "toggle-plan-free", "update-signup-trial",
        }
        for prefix in ["/control/", "/Alexadmin/"]:
            if path.startswith(prefix):
                suffix = path[len(prefix):].split("/")[0]
                if suffix in admin_features:
                    return RedirectResponse("/control/dashboard", 303)

        if path.startswith("/Alexadmin/") and path != "/Alexadmin" and request.method == "GET":
            return RedirectResponse(path.replace("/Alexadmin/", "/control/", 1), 303)

    return await call_next(request)

MONGODB_URI = os.getenv("MONGODB_URI", "mongodb://localhost:27017")

SECRET_KEY = os.getenv("SECRET_KEY", "super_secret_key_here")

ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@example.com")

ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")

TELEGRAM_BOT_TOKEN = os.getenv("BOT_TOKEN", "")

TELEGRAM_CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID", "-1004411144348")

TELEGRAM_OWNER_ID = os.getenv("TELEGRAM_OWNER_ID", "8644019747")

TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"

client = AsyncIOMotorClient(MONGODB_URI)

db = client.get_database("testbook_db")

users_col = db["users"]

folders_col = db["folders"]

files_col = db["files"]

tests_col = db["tests"]

help_messages_col = db["help_messages"]

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

ALGORITHM = "HS256"

async def update_admin_heartbeat():
    try:
        await db["settings"].update_one(
            {"_id": "admin_status"},
            {"$set": {"last_active": datetime.utcnow()}},
            upsert=True
        )
    except Exception as e:
        print(f"Heartbeat error: {e}")

async def is_admin_online():
    try:
        status = await db["settings"].find_one({"_id": "admin_status"})
        if status and status.get("last_active"):
            return (datetime.utcnow() - status["last_active"]) < timedelta(seconds=30)
    except Exception as e:
        print(f"Status check error: {e}")
    return False

async def get_plans():
    plans = await db["settings"].find_one({"_id": "plans"})
    if not plans:
        default_plans = {
            "_id": "plans",
            "gold": {"price": 99, "days": 30, "desc": "Only Start Test", "is_free": False},
            "diamond": {"price": 149, "days": 30, "desc": "Test + PDF Unlock", "is_free": False},
            "signup_trial_days": 7
        }
        await db["settings"].insert_one(default_plans)
        return default_plans
    if "signup_trial_days" not in plans:
        await db["settings"].update_one({"_id": "plans"}, {"$set": {"signup_trial_days": 7}})
        plans["signup_trial_days"] = 7
    return plans

async def get_testcontrol_password():
    s = await db["settings"].find_one({"_id": "testcontrol"})
    if not s:
        await db["settings"].insert_one({"_id": "testcontrol", "password": "test123"})
        return "test123"
    return s.get("password", "test123")

async def set_testcontrol_password(new_pwd: str):
    await db["settings"].update_one(
        {"_id": "testcontrol"},
        {"$set": {"password": new_pwd}},
        upsert=True
    )
    await refresh_control_token_cache()

def verify_password(plain, hashed): return pwd_context.verify(plain, hashed)

def get_password_hash(password): return pwd_context.hash(password)

def create_token(data: dict):
    to_encode = data.copy()
    now = datetime.utcnow()
    to_encode.update({"exp": now + timedelta(days=3650), "iat": now})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

async def get_current_user(request: Request):
    token = request.cookies.get("token")
    if not token: return None
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        phone = payload.get("sub")
        iat = payload.get("iat")
        sid = payload.get("sid")
        user = await users_col.find_one({"phone": phone})
        if not user: return None
        if sid != user.get("active_session_id"): return None
        if iat and user.get("password_changed_at"):
            if datetime.utcfromtimestamp(iat) < user["password_changed_at"]: return None
        now = datetime.utcnow()
        ist_now = now + timedelta(hours=5, minutes=30)
        today_str = ist_now.strftime("%Y-%m-%d")
        last_active = user.get("last_active")
        last_activity_date = user.get("last_activity_date")
        if last_activity_date != today_str:
            await users_col.update_one({"_id": user["_id"]}, {"$set": {"daily_activity_count": 1, "last_activity_date": today_str, "last_active": now}})
        else:
            if not last_active or (now - last_active) > timedelta(minutes=1):
                await users_col.update_one({"_id": user["_id"]}, {"$inc": {"daily_activity_count": 1}, "$set": {"last_active": now}})
            elif not last_active or (now - last_active).total_seconds() > 10:
                await users_col.update_one({"_id": user["_id"]}, {"$set": {"last_active": now}})
        payload["premium_until"] = user.get("premium_until")
        payload["premium_type"] = user.get("premium_type", "none")
        payload["name"] = user.get("name")
        return payload
    except: return None

def render(template_str: str, **kwargs):
    return HTMLResponse(Template(template_str).render(**kwargs))

def is_control_authorized(request: Request) -> bool:
    if request.cookies.get("admin_token") == "verified":
        return True
    control_cookie = request.cookies.get("control_token")
    if not control_cookie:
        return False
    return control_cookie == _control_token_cache["token"]

def render_admin(template_str: str, request: Request, **kwargs):
    html = Template(template_str).render(**kwargs)
    if request.url.path.startswith("/control"):
        html = html.replace('/Alexadmin', '/control')
    return HTMLResponse(html)

def admin_redirect(path: str, request: Request):
    if request.url.path.startswith("/control"):
        path = path.replace('/Alexadmin', '/control')
    return RedirectResponse(path, 303)

def admin_unauth_redirect(request: Request):
    if request.url.path.startswith("/control"):
        return RedirectResponse("/testcontrol", 303)
    return RedirectResponse("/Alexadmin", 303)

def is_diamond_user(user):
    ptype = user.get("premium_type", "none")
    until = user.get("premium_until")
    return ptype == "diamond" and until and until > datetime.utcnow()

def is_premium_user(user):
    until = user.get("premium_until")
    return until and until > datetime.utcnow()

async def reorder_item(collection, item_id, direction, filter_dict):
    try:
        items = await collection.find(filter_dict).sort([("order", 1), ("_id", 1)]).to_list(None)
        idx = None
        for i, item in enumerate(items):
            if str(item["_id"]) == str(item_id):
                idx = i
                break
        if idx is None: return False
        if direction == "up" and idx > 0: swap_idx = idx - 1
        elif direction == "down" and idx < len(items) - 1: swap_idx = idx + 1
        else: return False
        new_items = list(items)
        new_items[idx], new_items[swap_idx] = new_items[swap_idx], new_items[idx]
        for i, item in enumerate(new_items):
            await collection.update_one({"_id": item["_id"]}, {"$set": {"order": i + 1}})
        return True
    except Exception as e:
        print(f"Reorder error: {e}")
        return False

async def next_order(collection, filter_dict):
    count = await collection.count_documents(filter_dict)
    return count + 1

_file_cache = {}

CACHE_TTL_SECONDS = 300

async def upload_to_telegram(file_bytes: bytes, filename: str, caption: str = ""):
    try:
        if len(file_bytes) > 50 * 1024 * 1024:
            print(f"Telegram upload skipped: too large ({len(file_bytes)/1024/1024:.1f} MB)")
            return None
        async with httpx.AsyncClient(timeout=180.0) as c:
            files = {"document": (filename, file_bytes, "application/octet-stream")}
            data = {"chat_id": TELEGRAM_CHANNEL_ID, "caption": caption[:1024] if caption else "", "disable_notification": "true"}
            r = await c.post(f"{TELEGRAM_API}/sendDocument", data=data, files=files)
            result = r.json()
            if not result.get("ok"):
                print(f"Telegram sendDocument failed: {result.get('description')}")
                return None
            msg = result["result"]
            doc = msg["document"]
            return {"file_id": doc["file_id"], "message_id": msg["message_id"], "file_unique_id": doc["file_unique_id"], "file_size": doc.get("file_size", len(file_bytes))}
    except Exception as e:
        print(f"Telegram upload error: {e}")
        return None

async def download_from_telegram(file_id: str):
    try:
        if file_id in _file_cache:
            content, ts = _file_cache[file_id]
            if (datetime.utcnow() - ts).total_seconds() < CACHE_TTL_SECONDS:
                return content
        async with httpx.AsyncClient(timeout=180.0) as c:
            r = await c.get(f"{TELEGRAM_API}/getFile", params={"file_id": file_id})
            result = r.json()
            if not result.get("ok"):
                print(f"getFile failed: {result.get('description')}")
                return None
            file_path = result["result"]["file_path"]
            file_size = result["result"].get("file_size", 0)
            if file_size > 20 * 1024 * 1024:
                print(f"File too large to download: {file_size/1024/1024:.1f} MB")
                return None
            download_url = f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/{file_path}"
            r = await c.get(download_url)
            r.raise_for_status()
            content = r.content
            _file_cache[file_id] = (content, datetime.utcnow())
            return content
    except Exception as e:
        print(f"Telegram download error: {e}")
        return None

async def delete_from_telegram(message_id: int):
    try:
        async with httpx.AsyncClient(timeout=30.0) as c:
            r = await c.post(f"{TELEGRAM_API}/deleteMessage", json={"chat_id": TELEGRAM_CHANNEL_ID, "message_id": int(message_id)})
            result = r.json()
            if not result.get("ok"):
                print(f"Telegram delete failed: {result.get('description')}")
                return False
            return True
    except Exception as e:
        print(f"Telegram delete error: {e}")
        return False

_bot_verified = False

async def verify_telegram_setup(force: bool = False):
    global _bot_verified
    result = {"ok": False, "bot_username": None, "channel_title": None, "errors": []}
    if not TELEGRAM_BOT_TOKEN:
        result["errors"].append("TELEGRAM_BOT_TOKEN is empty"); return result
    if not TELEGRAM_CHANNEL_ID:
        result["errors"].append("TELEGRAM_CHANNEL_ID is empty"); return result
    if not TELEGRAM_OWNER_ID:
        result["errors"].append("TELEGRAM_OWNER_ID is empty"); return result
    try:
        async with httpx.AsyncClient(timeout=30.0) as c:
            r = await c.get(f"{TELEGRAM_API}/getMe"); data = r.json()
            if not data.get("ok"):
                result["errors"].append(f"Bot token invalid: {data.get('description')}"); return result
            bot = data["result"]; result["bot_username"] = bot.get("username")
            r = await c.get(f"{TELEGRAM_API}/getChat", params={"chat_id": TELEGRAM_CHANNEL_ID}); data = r.json()
            if not data.get("ok"):
                result["errors"].append(f"Channel inaccessible: {data.get('description')}. Add bot as channel admin."); return result
            chat = data["result"]; result["channel_title"] = chat.get("title", "Unknown")
            r = await c.get(f"{TELEGRAM_API}/getChatMember", params={"chat_id": TELEGRAM_CHANNEL_ID, "user_id": bot["id"]}); data = r.json()
            if not data.get("ok"):
                result["errors"].append(f"Bot membership check failed: {data.get('description')}"); return result
            member = data["result"]
            if member.get("status") not in ("administrator", "creator"):
                result["errors"].append(f"Bot is NOT admin (status={member.get('status')}). Make it admin."); return result
            if member.get("status") == "administrator":
                if not member.get("can_post_messages", False):
                    result["errors"].append("Bot lacks 'Post Messages' permission"); return result
                if not member.get("can_delete_messages", False):
                    result["errors"].append("Bot lacks 'Delete Messages' permission"); return result
        result["ok"] = True; _bot_verified = True; return result
    except Exception as e:
        result["errors"].append(f"Verification error: {str(e)}"); return result

async def notify_owner(message: str):
    try:
        async with httpx.AsyncClient(timeout=15.0) as c:
            await c.post(f"{TELEGRAM_API}/sendMessage", json={"chat_id": TELEGRAM_OWNER_ID, "text": f"🔔 <b>Platform Alert</b>\n\n{message}", "parse_mode": "HTML"})
    except Exception as e:
        print(f"Owner notify failed: {e}")

async def verify_channel_owner():
    try:
        async with httpx.AsyncClient(timeout=15.0) as c:
            r = await c.get(f"{TELEGRAM_API}/getChatMember", params={"chat_id": TELEGRAM_CHANNEL_ID, "user_id": int(TELEGRAM_OWNER_ID)})
            data = r.json()
            if not data.get("ok"):
                return {"ok": False, "status": "unknown", "error": data.get("description")}
            member = data["result"]
            return {"ok": member.get("status") in ("creator", "administrator"), "status": member.get("status")}
    except Exception as e:
        return {"ok": False, "status": "error", "error": str(e)}

async def ensure_telegram_ready():
    global _bot_verified
    if _bot_verified: return True, []
    v = await verify_telegram_setup()
    return v["ok"], v["errors"]

async def startup_event():
    try:
        await users_col.create_index("phone", unique=True)
        await users_col.create_index("email", unique=True)
        print("✅ Database Unique Indexes Created (Phone & Email)")
    except Exception as e:
        print(f"⚠️ Index Creation Failed: {e}.")
    try:
        await get_testcontrol_password()
        await refresh_control_token_cache()
    except Exception as e:
        print(f"Test control init failed: {e}")
    try:
        v = await verify_telegram_setup()
        if v["ok"]:
            await notify_owner(f"✅ <b>Platform Online</b>\n\nBot: @{v['bot_username']}\nChannel: {v['channel_title']}\nOwner ID: <code>{TELEGRAM_OWNER_ID}</code>\nStorage: Telegram (unlimited)")
        else:
            await notify_owner("⚠️ <b>Platform Started But Telegram Broken</b>\n\nErrors:\n" + "\n".join(f"• {e}" for e in v["errors"]) + "\n\nFix karo warna upload fail hoga.")
    except Exception as e:
        print(f"Startup check failed: {e}")

VIEWPORT_META = '''
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, interactive-widget=resizes-content">
<meta http-equiv="Cache-Control" content="no-cache, no-store, must-revalidate">
<meta http-equiv="Pragma" content="no-cache">
<meta http-equiv="Expires" content="0">
'''


# HTML pages are stored separately under templates/; constants keep legacy handler behavior.
from pathlib import Path as _Path
_TEMPLATE_DIR = _Path(__file__).parent / "templates"
LOGIN_HTML = (_TEMPLATE_DIR / 'login.html').read_text(encoding="utf-8")
SIGNUP_HTML = (_TEMPLATE_DIR / 'signup.html').read_text(encoding="utf-8")
FORGOT_HTML = (_TEMPLATE_DIR / 'forgot.html').read_text(encoding="utf-8")
DASHBOARD_HTML = (_TEMPLATE_DIR / 'dashboard.html').read_text(encoding="utf-8")
HELP_CHAT_HTML = (_TEMPLATE_DIR / 'help.html').read_text(encoding="utf-8")
ADMIN_LOGIN_HTML = (_TEMPLATE_DIR / 'admin-login.html').read_text(encoding="utf-8")
TESTCONTROL_LOGIN_HTML = (_TEMPLATE_DIR / 'testcontrol.html').read_text(encoding="utf-8")
ADMIN_TESTCONTROL_SETTINGS_HTML = (_TEMPLATE_DIR / 'testcontrol-settings.html').read_text(encoding="utf-8")
ADMIN_DASH_HTML = (_TEMPLATE_DIR / 'admin.html').read_text(encoding="utf-8")
CONTROL_DASH_HTML = (_TEMPLATE_DIR / 'control-dashboard.html').read_text(encoding="utf-8")
ADMIN_UPDATE_PLANS_HTML = (_TEMPLATE_DIR / 'admin-plans.html').read_text(encoding="utf-8")
ADMIN_USER_ACTIVITY_HTML = (_TEMPLATE_DIR / 'admin-activity.html').read_text(encoding="utf-8")
ADMIN_PREMIUM_HTML = (_TEMPLATE_DIR / 'premium.html').read_text(encoding="utf-8")
ADMIN_PREMIUM_LIST_HTML = (_TEMPLATE_DIR / 'premium-list.html').read_text(encoding="utf-8")
ADMIN_FREE_USERS_HTML = (_TEMPLATE_DIR / 'free-users.html').read_text(encoding="utf-8")
ADMIN_MANAGER_FOLDERS = (_TEMPLATE_DIR / 'manager-folders.html').read_text(encoding="utf-8")
ADMIN_MANAGER_FILES = (_TEMPLATE_DIR / 'manager-files.html').read_text(encoding="utf-8")
ADMIN_MANAGER_TESTS = (_TEMPLATE_DIR / 'manager-tests.html').read_text(encoding="utf-8")
ADMIN_EDIT_FOLDER_HTML = (_TEMPLATE_DIR / 'edit-folder.html').read_text(encoding="utf-8")
ADMIN_EDIT_FILE_HTML = (_TEMPLATE_DIR / 'edit-file.html').read_text(encoding="utf-8")
ADMIN_EDIT_TEST_HTML = (_TEMPLATE_DIR / 'edit-test.html').read_text(encoding="utf-8")
ADMIN_HELP_LIST_HTML = (_TEMPLATE_DIR / 'admin-help-list.html').read_text(encoding="utf-8")
ADMIN_ACTIVE_USERS_HTML = (_TEMPLATE_DIR / 'active-users.html').read_text(encoding="utf-8")
ADMIN_HELP_CHAT_HTML = (_TEMPLATE_DIR / 'admin-help.html').read_text(encoding="utf-8")
