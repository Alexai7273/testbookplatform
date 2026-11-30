"""Existing endpoint handlers; original paths and logic preserved."""
from core import *

@app.post("/api/ping")
async def ping(request: Request):
    user = await get_current_user(request)
    if user:
        await users_col.update_one({"phone": user["sub"]}, {"$set": {"last_active": datetime.utcnow()}})
    return JSONResponse(content={"ok": True})

@app.get("/api/help/messages")
async def get_user_help_messages(request: Request):
    user = await get_current_user(request)
    if not user: return JSONResponse(status_code=401, content={"error": "Unauthorized"})
    phone = user["sub"]
    db_user = await users_col.find_one({"phone": phone})
    show_admin_online = db_user.get("show_admin_online", False) if db_user else False
    admin_is_online = False
    if show_admin_online: admin_is_online = await is_admin_online()
    await help_messages_col.update_many({"phone": phone, "sender": "admin", "is_read_by_user": {"$ne": True}}, {"$set": {"is_read_by_user": True}})
    messages = await help_messages_col.find({"phone": phone, "deleted_by_user": {"$ne": True}}).sort("timestamp", 1).to_list(None)
    for msg in messages:
        msg["_id"] = str(msg["_id"])
        ist_time = msg["timestamp"] + timedelta(hours=5, minutes=30)
        msg["timestamp"] = ist_time.strftime("%I:%M %p")
    return JSONResponse(content={"messages": messages, "show_admin_online": show_admin_online, "admin_is_online": admin_is_online})

@app.post("/api/help/send")
async def send_user_help_message(request: Request):
    user = await get_current_user(request)
    if not user: return JSONResponse(status_code=401, content={"error": "Unauthorized"})
    data = await request.json()
    message = data.get("message", "").strip()
    if not message: return JSONResponse(status_code=400, content={"error": "Empty message"})
    phone = user["sub"]
    name = user.get("name", "Unknown User")
    await help_messages_col.insert_one({
        "phone": phone, "name": name, "sender": "user", "message": message,
        "timestamp": datetime.utcnow(), "deleted_by_user": False, "deleted_by_admin": False,
        "is_read_by_user": True, "is_read_by_admin": False
    })
    return JSONResponse(content={"status": "success"})

@app.post("/api/help/send_file")
async def send_user_help_file(request: Request, file: UploadFile = File(...)):
    user = await get_current_user(request)
    if not user: return JSONResponse(status_code=401, content={"error": "Unauthorized"})
    try:
        content = await file.read()
        if len(content) > 4 * 1024 * 1024:
            return JSONResponse(status_code=400, content={"error": "File too large (max 4 MB)"})
        ok, errs = await ensure_telegram_ready()
        if not ok: return JSONResponse(status_code=500, content={"error": f"Telegram broken: {', '.join(errs)}"})
        filename = file.filename or "file"
        tg = await upload_to_telegram(content, filename, caption=f"💬 Chat file from {user.get('name')}")
        if not tg: return JSONResponse(status_code=500, content={"error": "Telegram upload failed."})
        content_type = file.content_type or ""
        if content_type.startswith("image/"): ftype = "image"
        elif content_type == "application/pdf": ftype = "pdf"
        elif content_type == "text/html": ftype = "html"
        else: ftype = "document"
        phone = user["sub"]
        name = user.get("name", "Unknown User")
        msg = await help_messages_col.insert_one({
            "phone": phone, "name": name, "sender": "user", "message": "",
            "file_type": ftype, "file_name": filename,
            "telegram_file_id": tg["file_id"], "file_url": "/chat_file/" + str(uuid.uuid4()),
            "timestamp": datetime.utcnow(), "deleted_by_user": False, "deleted_by_admin": False,
            "is_read_by_user": True, "is_read_by_admin": False
        })
        await help_messages_col.update_one({"_id": msg.inserted_id}, {"$set": {"file_url": f"/chat_file/{msg.inserted_id}"}})
        return JSONResponse(content={"status": "success"})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Server error: {str(e)}"})

@app.post("/api/help/clear")
async def clear_user_help_chat(request: Request):
    user = await get_current_user(request)
    if not user: return JSONResponse(status_code=401, content={"error": "Unauthorized"})
    await help_messages_col.update_many({"phone": user["sub"]}, {"$set": {"deleted_by_user": True}})
    return JSONResponse(content={"status": "success"})

@app.get("/api/admin/help/messages/{phone}")
async def get_admin_help_messages(request: Request, phone: str):
    if not is_control_authorized(request): return JSONResponse(status_code=401, content={"error": "Unauthorized"})
    await update_admin_heartbeat()
    await help_messages_col.update_many({"phone": phone, "sender": "user", "is_read_by_admin": {"$ne": True}}, {"$set": {"is_read_by_admin": True}})
    messages = await help_messages_col.find({"phone": phone, "deleted_by_admin": {"$ne": True}}).sort("timestamp", 1).to_list(None)
    for msg in messages:
        msg["_id"] = str(msg["_id"])
        ist_time = msg["timestamp"] + timedelta(hours=5, minutes=30)
        msg["timestamp"] = ist_time.strftime("%I:%M %p")
    user = await users_col.find_one({"phone": phone})
    is_online = False
    if user and user.get("last_active"):
        is_online = (datetime.utcnow() - user["last_active"]) < timedelta(seconds=30)
    return JSONResponse(content={"messages": messages, "is_online": is_online})

@app.post("/api/admin/help/send/{phone}")
async def send_admin_help_message(request: Request, phone: str):
    if not is_control_authorized(request): return JSONResponse(status_code=401, content={"error": "Unauthorized"})
    data = await request.json()
    message = data.get("message", "").strip()
    if not message: return JSONResponse(status_code=400, content={"error": "Empty message"})
    user = await users_col.find_one({"phone": phone})
    name = user.get("name", "User") if user else "User"
    await help_messages_col.insert_one({
        "phone": phone, "name": name, "sender": "admin", "message": message,
        "timestamp": datetime.utcnow(), "deleted_by_user": False, "deleted_by_admin": False,
        "is_read_by_user": False, "is_read_by_admin": True
    })
    return JSONResponse(content={"status": "success"})

@app.post("/api/admin/help/send_file/{phone}")
async def send_admin_help_file(request: Request, phone: str, file: UploadFile = File(...)):
    if not is_control_authorized(request): return JSONResponse(status_code=401, content={"error": "Unauthorized"})
    try:
        content = await file.read()
        if len(content) > 4 * 1024 * 1024: return JSONResponse(status_code=400, content={"error": "File too large"})
        ok, errs = await ensure_telegram_ready()
        if not ok: return JSONResponse(status_code=500, content={"error": "Telegram broken"})
        filename = file.filename or "file"
        tg = await upload_to_telegram(content, filename, caption=f"💬 Admin Reply File")
        if not tg: return JSONResponse(status_code=500, content={"error": "Telegram upload failed."})
        content_type = file.content_type or ""
        ftype = "image" if content_type.startswith("image/") else "pdf" if content_type == "application/pdf" else "html" if content_type == "text/html" else "document"
        user = await users_col.find_one({"phone": phone})
        name = user.get("name", "User") if user else "User"
        msg = await help_messages_col.insert_one({
            "phone": phone, "name": name, "sender": "admin", "message": "",
            "file_type": ftype, "file_name": filename,
            "telegram_file_id": tg["file_id"], "file_url": "/chat_file/" + str(uuid.uuid4()),
            "timestamp": datetime.utcnow(), "deleted_by_user": False, "deleted_by_admin": False,
            "is_read_by_user": False, "is_read_by_admin": True
        })
        await help_messages_col.update_one({"_id": msg.inserted_id}, {"$set": {"file_url": f"/chat_file/{msg.inserted_id}"}})
        return JSONResponse(content={"status": "success"})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

@app.post("/api/admin/help/clear/{phone}")
async def clear_admin_help_chat(request: Request, phone: str):
    if not is_control_authorized(request): return JSONResponse(status_code=401, content={"error": "Unauthorized"})
    await help_messages_col.update_many({"phone": phone}, {"$set": {"deleted_by_admin": True, "deleted_by_user": True}})
    return JSONResponse(content={"status": "success"})

@app.get("/chat_file/{msg_id}")
async def serve_chat_file(request: Request, msg_id: str):
    user = await get_current_user(request)
    is_admin = is_control_authorized(request)
    if not user and not is_admin: return RedirectResponse("/login", 303)
    try:
        msg = await help_messages_col.find_one({"_id": ObjectId(msg_id)})
        if not msg or not msg.get("telegram_file_id"): return HTMLResponse(content="<h1>File not found</h1>", status_code=404)
        if user and not is_admin and msg["phone"] != user["sub"]: return HTMLResponse(content="<h1>Unauthorized</h1>", status_code=403)
        content = await download_from_telegram(msg["telegram_file_id"])
        if not content: return HTMLResponse(content="<h1>Error downloading file</h1>", status_code=500)
        safe_name = urllib.parse.quote(msg.get("file_name", "file"))
        ftype = msg.get("file_type", "document")
        media_type = "image/jpeg" if ftype == "image" else "application/pdf" if ftype == "pdf" else "text/html" if ftype == "html" else "application/octet-stream"
        disposition = "inline" if ftype in ["image", "pdf", "html"] else "attachment"
        return Response(content=content, media_type=media_type, headers={"Content-Disposition": f'{disposition}; filename="{safe_name}"'})
    except Exception as e:
        return HTMLResponse(content="<h1>Error loading file</h1>", status_code=500)
