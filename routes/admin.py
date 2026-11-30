"""Existing endpoint handlers; original paths and logic preserved."""
from core import *
from typing import List

# --- TEST CONTROL LOGIN & LOGOUT ---

@app.get("/testcontrol")
async def testcontrol_get(request: Request):
    if is_control_authorized(request):
        return RedirectResponse("/control/dashboard", 303)
    return render(TESTCONTROL_LOGIN_HTML)

@app.post("/testcontrol")
async def testcontrol_post(request: Request, password: str = Form(...)):
    try:
        correct = await get_testcontrol_password()
        if password == correct:
            token = await get_control_session_token()
            await refresh_control_token_cache() 
            
            resp = RedirectResponse(url="/control/dashboard", status_code=303)
            resp.set_cookie(key="control_token", value=token, httponly=True, max_age=315360000)
            return resp
        return render(TESTCONTROL_LOGIN_HTML, error="❌ Wrong Password! Admin se sahi password lein.")
    except Exception as e:
        print(f"TESTCONTROL LOGIN ERROR: {e}")
        return render(TESTCONTROL_LOGIN_HTML, error=f"Server Error: {str(e)}")

@app.get("/testcontrol/logout")
@app.get("/control/logout")
async def testcontrol_logout():
    resp = RedirectResponse("/testcontrol", 303)
    resp.delete_cookie("control_token")
    return resp

# --- ADMIN LOGIN & LOGOUT ---

@app.get("/Alexadmin")
async def admin_get(request: Request):
    if request.cookies.get("admin_token") == "verified": return RedirectResponse("/Alexadmin/dashboard", 303)
    if is_control_authorized(request): return RedirectResponse("/control/dashboard", 303)
    return render(ADMIN_LOGIN_HTML)

@app.post("/Alexadmin")
async def admin_post(request: Request, email: str = Form(...), password: str = Form(...)):
    try:
        if email == ADMIN_EMAIL and password == ADMIN_PASSWORD:
            resp = RedirectResponse(url="/Alexadmin/dashboard", status_code=303)
            resp.set_cookie(key="admin_token", value="verified", httponly=True, max_age=315360000)
            return resp
        return render(ADMIN_LOGIN_HTML, error="❌ Invalid email or password!")
    except Exception as e:
        print(f"ADMIN LOGIN ERROR: {e}")
        return render(ADMIN_LOGIN_HTML, error=f"Server Error: {str(e)}")

@app.get("/Alexadmin/logout")
async def admin_logout():
    resp = RedirectResponse("/Alexadmin", 303)
    resp.delete_cookie("admin_token")
    return resp

# --- ADMIN DASHBOARD & API ---

@app.post("/api/admin/ping")
async def admin_ping(request: Request):
    if is_control_authorized(request):
        await update_admin_heartbeat()
    return JSONResponse(content={"ok": True})

@app.get("/Alexadmin/dashboard")
@app.get("/control/dashboard")
async def admin_dash(request: Request):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    is_admin = request.cookies.get("admin_token") == "verified"
    if not is_admin and request.url.path.startswith("/Alexadmin"):
        return RedirectResponse("/control/dashboard", 303)
    folders_list, all_files = [], []
    async for f in folders_col.find().sort([("order", 1), ("_id", 1)]):
        folders_list.append({"id": str(f["_id"]), "name": f["name"]})
        async for fi in files_col.find({"folder_id": str(f["_id"])}).sort([("order", 1), ("_id", 1)]):
            all_files.append({"folder_id": str(f["_id"]), "file_name": fi["file_name"]})
    
    now = datetime.utcnow()
    premium_count = await users_col.count_documents({"premium_until": {"$gt": now}})
    total_users = await users_col.count_documents({})
    free_count = total_users - premium_count
    
    template = ADMIN_DASH_HTML if is_admin else CONTROL_DASH_HTML
    return render_admin(template, request, folders=folders_list, all_files_json=json.dumps(all_files), premium_count=premium_count, free_count=free_count)

@app.post("/Alexadmin/create-folder")
@app.post("/control/create-folder")
async def admin_create_folder(request: Request, folder_name: str = Form(...)):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    if not await folders_col.find_one({"name": folder_name}):
        order = await next_order(folders_col, {})
        await folders_col.insert_one({"name": folder_name, "created_at": datetime.utcnow(), "order": order})
    return admin_redirect("/Alexadmin/dashboard", request)

@app.post("/Alexadmin/upload")
@app.post("/control/upload")
async def admin_upload(request: Request, folder_id: str = Form(...), file_name: str = Form(...), test_name: str = Form(...), file: UploadFile = File(...)):
    if not is_control_authorized(request): return JSONResponse(status_code=401, content={"error": "Unauthorized"})
    try:
        content = await file.read()
        if not content: return JSONResponse(status_code=400, content={"error": "Empty file"})
        if len(content) > 4 * 1024 * 1024: return JSONResponse(status_code=400, content={"error": "File too large (max 4 MB)"})
        ok, errs = await ensure_telegram_ready()
        if not ok: return JSONResponse(status_code=500, content={"error": f"Telegram setup broken: {', '.join(errs)}"})
        filename = file.filename or f"{file_name}.html"
        tg = await upload_to_telegram(content, filename, caption=f"📝 {test_name}\n📁 {file_name}")
        if not tg: return JSONResponse(status_code=500, content={"error": "Telegram upload failed."})
        existing_file = await files_col.find_one({"folder_id": folder_id, "file_name": file_name})
        if existing_file:
            file_id = str(existing_file["_id"])
        else:
            file_order = await next_order(files_col, {"folder_id": folder_id})
            new_file = await files_col.insert_one({"folder_id": folder_id, "file_name": file_name, "created_at": datetime.utcnow(), "order": file_order})
            file_id = str(new_file.inserted_id)
        test_order = await next_order(tests_col, {"file_id": file_id})
        await tests_col.insert_one({
            "file_id": file_id, "test_name": test_name,
            "telegram_file_id": tg["file_id"], "telegram_message_id": tg["message_id"],
            "telegram_file_unique_id": tg["file_unique_id"], "file_size": tg["file_size"],
            "is_free": False, "order": test_order, "uploaded_at": datetime.utcnow()
        })
        return JSONResponse(status_code=200, content={"status": "success"})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

# --- BULK UPLOAD (NEW FEATURE) ---
@app.post("/Alexadmin/bulk-upload-tests/{file_id}")
@app.post("/control/bulk-upload-tests/{file_id}")
async def bulk_upload_tests(request: Request, file_id: str, html_files: List[UploadFile] = File(None), pdf_files: List[UploadFile] = File(None)):
    if not is_control_authorized(request): return JSONResponse(status_code=401, content={"error": "Unauthorized"})
    
    ok, errs = await ensure_telegram_ready()
    if not ok: return JSONResponse(status_code=500, content={"error": f"Telegram setup broken: {', '.join(errs)}"})

    pdf_map = {}
    if pdf_files:
        for pdf in pdf_files:
            if pdf.filename and pdf.filename.lower().endswith('.pdf'):
                base = pdf.filename.rsplit('.', 1)[0].strip().lower()
                pdf_map[base] = pdf

    uploaded_count = 0
    errors = []

    if html_files:
        for html in html_files:
            if not html.filename: continue
            if not (html.filename.lower().endswith('.html') or html.filename.lower().endswith('.htm')):
                errors.append(f"{html.filename} is not an HTML file.")
                continue

            base_name = html.filename.rsplit('.', 1)[0].strip()
            test_name = base_name.replace('_', ' ')
            html_base_lower = base_name.lower()

            html_content = await html.read()
            if not html_content:
                errors.append(f"{html.filename} is empty.")
                continue

            if len(html_content) > 4 * 1024 * 1024:
                errors.append(f"{html.filename} is too large (max 4MB).")
                continue

            tg_html = await upload_to_telegram(html_content, html.filename, caption=f"📝 {test_name}")
            if not tg_html:
                errors.append(f"Telegram upload failed for HTML: {html.filename}")
                continue

            tg_pdf = None
            pdf_file_name = None
            if html_base_lower in pdf_map:
                pdf_obj = pdf_map[html_base_lower]
                pdf_content = await pdf_obj.read()
                if pdf_content and len(pdf_content) <= 4 * 1024 * 1024:
                    pdf_file_name = pdf_obj.filename
                    tg_pdf = await upload_to_telegram(pdf_content, pdf_obj.filename, caption=f"📄 PDF: {test_name}")
                elif len(pdf_content) > 4 * 1024 * 1024:
                    errors.append(f"PDF {pdf_obj.filename} is too large (max 4MB).")
                del pdf_map[html_base_lower]

            test_order = await next_order(tests_col, {"file_id": file_id})
            test_doc = {
                "file_id": file_id, "test_name": test_name,
                "telegram_file_id": tg_html["file_id"], "telegram_message_id": tg_html["message_id"],
                "telegram_file_unique_id": tg_html["file_unique_id"], "file_size": tg_html["file_size"],
                "is_free": False, "order": test_order, "uploaded_at": datetime.utcnow()
            }
            if tg_pdf:
                test_doc.update({
                    "pdf_telegram_file_id": tg_pdf["file_id"],
                    "pdf_telegram_message_id": tg_pdf["message_id"],
                    "pdf_file_size": tg_pdf["file_size"],
                    "pdf_file_name": pdf_file_name
                })
            await tests_col.insert_one(test_doc)
            uploaded_count += 1

    return JSONResponse(status_code=200, content={"status": "success", "count": uploaded_count, "errors": errors})

# --- PREMIUM & USERS ---

@app.get("/Alexadmin/premium")
async def admin_premium(request: Request):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    return render_admin(ADMIN_PREMIUM_HTML, request)

@app.get("/Alexadmin/premium-list")
async def admin_premium_list(request: Request):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    now = datetime.utcnow()
    cursor = users_col.find({"premium_until": {"$gt": now}})
    premium_users = []
    async for u in cursor:
        days_left = (u["premium_until"] - now).days
        premium_users.append({"name": u.get("name", "Unknown"), "phone": u.get("phone", "N/A"), "premium_until": u["premium_until"].strftime("%d-%b-%Y"), "days_left": days_left, "premium_type": u.get("premium_type", "gold")})
    premium_users.sort(key=lambda x: x["name"].lower())
    return render_admin(ADMIN_PREMIUM_LIST_HTML, request, users=premium_users)

@app.get("/Alexadmin/free-users")
async def admin_free_users(request: Request):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    now = datetime.utcnow()
    cursor = users_col.find({"$or": [{"premium_until": {"$lte": now}}, {"premium_until": {"$exists": False}}, {"premium_until": None}]})
    free_users = []
    async for u in cursor:
        joined = u.get("created_at")
        joined_str = joined.strftime("%d-%b-%Y") if joined else "Unknown"
        free_users.append({"name": u.get("name", "Unknown"), "phone": u.get("phone", "N/A"), "joined_date": joined_str})
    free_users.sort(key=lambda x: x["name"].lower())
    return render_admin(ADMIN_FREE_USERS_HTML, request, users=free_users)

@app.post("/Alexadmin/delete-user/{phone}")
async def admin_delete_user(request: Request, phone: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    await users_col.delete_one({"phone": phone})
    await help_messages_col.delete_many({"phone": phone})
    referer = request.headers.get("referer", "/Alexadmin/dashboard")
    return RedirectResponse(referer, 303)

@app.post("/Alexadmin/add-premium")
async def admin_add_premium(request: Request, phone: str = Form(...), days: int = Form(...), plan_type: str = Form(...)):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    user = await users_col.find_one({"phone": phone})
    if not user: return render_admin(ADMIN_PREMIUM_HTML, request, error="User not found with this phone number!")
    current_premium = user.get("premium_until")
    now = datetime.utcnow()
    new_expiry = (current_premium + timedelta(days=days)) if (current_premium and current_premium > now) else (now + timedelta(days=days))
    await users_col.update_one({"_id": user["_id"]}, {"$set": {"premium_until": new_expiry, "premium_type": plan_type}})
    return render_admin(ADMIN_PREMIUM_HTML, request, success=f"{plan_type.capitalize()} Premium of {days} days added to {phone}. Expiry: {new_expiry.strftime('%d-%b-%Y')}")

@app.post("/Alexadmin/remove-premium")
async def admin_remove_premium(request: Request, phone: str = Form(...)):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    user = await users_col.find_one({"phone": phone})
    if not user: return render_admin(ADMIN_PREMIUM_HTML, request, error="User not found with this phone number!")
    past_date = datetime.utcnow() - timedelta(days=1)
    await users_col.update_one({"_id": user["_id"]}, {"$set": {"premium_until": past_date, "premium_type": "none"}})
    return render_admin(ADMIN_PREMIUM_HTML, request, success=f"Premium removed successfully for {phone}")

# --- TEST MANAGER (FOLDERS, FILES, TESTS) ---

@app.get("/Alexadmin/manager")
@app.get("/control/manager")
async def admin_manager(request: Request):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    folders_data = []
    async for f in folders_col.find().sort([("order", 1), ("_id", 1)]):
        files_count = await files_col.count_documents({"folder_id": str(f["_id"])})
        folders_data.append({"id": str(f["_id"]), "name": f["name"], "files_count": files_count})
    return render_admin(ADMIN_MANAGER_FOLDERS, request, folders=folders_data)

@app.get("/Alexadmin/manager/folder/{folder_id}")
@app.get("/control/manager/folder/{folder_id}")
async def admin_manager_folder(request: Request, folder_id: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    folder = await folders_col.find_one({"_id": ObjectId(folder_id)})
    if not folder: return admin_redirect("/Alexadmin/manager", request)
    files_data = []
    async for fi in files_col.find({"folder_id": folder_id}).sort([("order", 1), ("_id", 1)]):
        tests_count = await tests_col.count_documents({"file_id": str(fi["_id"])})
        files_data.append({"id": str(fi["_id"]), "name": fi["file_name"], "tests_count": tests_count})
    return render_admin(ADMIN_MANAGER_FILES, request, folder_name=folder["name"], files=files_data)

@app.get("/Alexadmin/manager/file/{file_id}")
@app.get("/control/manager/file/{file_id}")
async def admin_manager_file(request: Request, file_id: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    file_rec = await files_col.find_one({"_id": ObjectId(file_id)})
    if not file_rec: return admin_redirect("/Alexadmin/manager", request)
    tests_data = []
    async for t in tests_col.find({"file_id": file_id}).sort([("order", 1), ("_id", 1)]):
        tests_data.append({"id": str(t["_id"]), "test_name": t["test_name"], "is_free": t.get("is_free", False)})
    return render_admin(ADMIN_MANAGER_TESTS, request, file_name=file_rec["file_name"], folder_id=file_rec["folder_id"], file_id=file_id, tests=tests_data)

@app.post("/Alexadmin/toggle-test-free/{test_id}/{file_id}")
@app.post("/control/toggle-test-free/{test_id}/{file_id}")
async def admin_toggle_test_free(request: Request, test_id: str, file_id: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    test = await tests_col.find_one({"_id": ObjectId(test_id)})
    if test:
        new_status = not test.get("is_free", False)
        await tests_col.update_one({"_id": ObjectId(test_id)}, {"$set": {"is_free": new_status}})
    return admin_redirect(f"/Alexadmin/manager/file/{file_id}", request)

@app.post("/Alexadmin/reorder-folder/{folder_id}/{direction}")
@app.post("/control/reorder-folder/{folder_id}/{direction}")
async def reorder_folder(request: Request, folder_id: str, direction: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    await reorder_item(folders_col, folder_id, direction, {})
    return admin_redirect("/Alexadmin/manager", request)

@app.post("/Alexadmin/reorder-file/{file_id}/{direction}")
@app.post("/control/reorder-file/{file_id}/{direction}")
async def reorder_file(request: Request, file_id: str, direction: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    file_rec = await files_col.find_one({"_id": ObjectId(file_id)})
    folder_id = file_rec["folder_id"] if file_rec else ""
    await reorder_item(files_col, file_id, direction, {"folder_id": folder_id})
    return admin_redirect(f"/Alexadmin/manager/folder/{folder_id}", request)

@app.post("/Alexadmin/reorder-test/{test_id}/{file_id}/{direction}")
@app.post("/control/reorder-test/{test_id}/{file_id}/{direction}")
async def reorder_test(request: Request, test_id: str, file_id: str, direction: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    await reorder_item(tests_col, test_id, direction, {"file_id": file_id})
    return admin_redirect(f"/Alexadmin/manager/file/{file_id}", request)

@app.post("/Alexadmin/delete-folder/{folder_id}")
@app.post("/control/delete-folder/{folder_id}")
async def delete_folder(request: Request, folder_id: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    async for fi in files_col.find({"folder_id": folder_id}):
        async for t in tests_col.find({"file_id": str(fi["_id"])}):
            if t.get("telegram_message_id"): await delete_from_telegram(t["telegram_message_id"])
            if t.get("pdf_telegram_message_id"): await delete_from_telegram(t["pdf_telegram_message_id"])
            await tests_col.delete_one({"_id": t["_id"]})
        await files_col.delete_one({"_id": fi["_id"]})
    await folders_col.delete_one({"_id": ObjectId(folder_id)})
    return admin_redirect("/Alexadmin/manager", request)

@app.post("/Alexadmin/delete-file/{file_id}")
@app.post("/control/delete-file/{file_id}")
async def delete_file(request: Request, file_id: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    file_rec = await files_col.find_one({"_id": ObjectId(file_id)})
    folder_id = file_rec["folder_id"] if file_rec else ""
    async for t in tests_col.find({"file_id": file_id}):
        if t.get("telegram_message_id"): await delete_from_telegram(t["telegram_message_id"])
        if t.get("pdf_telegram_message_id"): await delete_from_telegram(t["pdf_telegram_message_id"])
        await tests_col.delete_one({"_id": t["_id"]})
    await files_col.delete_one({"_id": ObjectId(file_id)})
    return admin_redirect(f"/Alexadmin/manager/folder/{folder_id}", request)

@app.post("/Alexadmin/delete-test/{test_id}/{file_id}")
@app.post("/control/delete-test/{test_id}/{file_id}")
async def delete_test(request: Request, test_id: str, file_id: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    test = await tests_col.find_one({"_id": ObjectId(test_id)})
    if test:
        if test.get("telegram_message_id"): await delete_from_telegram(test["telegram_message_id"])
        if test.get("pdf_telegram_message_id"): await delete_from_telegram(test["pdf_telegram_message_id"])
        await tests_col.delete_one({"_id": ObjectId(test_id)})
    return admin_redirect(f"/Alexadmin/manager/file/{file_id}", request)

# --- EDIT FOLDERS/FILES/TESTS ---

@app.get("/Alexadmin/edit-folder/{folder_id}")
@app.get("/control/edit-folder/{folder_id}")
async def edit_folder_get(request: Request, folder_id: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    folder = await folders_col.find_one({"_id": ObjectId(folder_id)})
    if not folder: return admin_redirect("/Alexadmin/manager", request)
    return render_admin(ADMIN_EDIT_FOLDER_HTML, request, folder_id=folder_id, folder_name=folder["name"])

@app.post("/Alexadmin/edit-folder/{folder_id}")
@app.post("/control/edit-folder/{folder_id}")
async def edit_folder_post(request: Request, folder_id: str, folder_name: str = Form(...)):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    folder_name = folder_name.strip()
    if not folder_name:
        return render_admin(ADMIN_EDIT_FOLDER_HTML, request, folder_id=folder_id, folder_name=folder_name, error="Folder name cannot be empty")
    existing = await folders_col.find_one({"name": folder_name, "_id": {"$ne": ObjectId(folder_id)}})
    if existing:
        return render_admin(ADMIN_EDIT_FOLDER_HTML, request, folder_id=folder_id, folder_name=folder_name, error="A folder with this name already exists!")
    await folders_col.update_one({"_id": ObjectId(folder_id)}, {"$set": {"name": folder_name}})
    return admin_redirect("/Alexadmin/manager", request)

@app.get("/Alexadmin/edit-file/{file_id}")
@app.get("/control/edit-file/{file_id}")
async def edit_file_get(request: Request, file_id: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    file_rec = await files_col.find_one({"_id": ObjectId(file_id)})
    if not file_rec: return admin_redirect("/Alexadmin/manager", request)
    return render_admin(ADMIN_EDIT_FILE_HTML, request, file_id=file_id, folder_id=file_rec["folder_id"], file_name=file_rec["file_name"])

@app.post("/Alexadmin/edit-file/{file_id}")
@app.post("/control/edit-file/{file_id}")
async def edit_file_post(request: Request, file_id: str, file_name: str = Form(...)):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    file_rec = await files_col.find_one({"_id": ObjectId(file_id)})
    if not file_rec: return admin_redirect("/Alexadmin/manager", request)
    file_name = file_name.strip()
    if not file_name:
        return render_admin(ADMIN_EDIT_FILE_HTML, request, file_id=file_id, folder_id=file_rec["folder_id"], file_name=file_name, error="File name cannot be empty")
    existing = await files_col.find_one({"folder_id": file_rec["folder_id"], "file_name": file_name, "_id": {"$ne": ObjectId(file_id)}})
    if existing:
        return render_admin(ADMIN_EDIT_FILE_HTML, request, file_id=file_id, folder_id=file_rec["folder_id"], file_name=file_name, error="A file with this name already exists!")
    await files_col.update_one({"_id": ObjectId(file_id)}, {"$set": {"file_name": file_name}})
    return admin_redirect(f"/Alexadmin/manager/folder/{file_rec['folder_id']}", request)

@app.get("/Alexadmin/edit-test/{test_id}/{file_id}")
@app.get("/control/edit-test/{test_id}/{file_id}")
async def edit_test_get(request: Request, test_id: str, file_id: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    test = await tests_col.find_one({"_id": ObjectId(test_id)})
    if not test: return admin_redirect(f"/Alexadmin/manager/file/{file_id}", request)
    return render_admin(ADMIN_EDIT_TEST_HTML, request, test_id=test_id, file_id=file_id, test_name=test["test_name"], pdf_exists=bool(test.get("pdf_telegram_file_id")))

@app.post("/Alexadmin/edit-test-name/{test_id}/{file_id}")
@app.post("/control/edit-test-name/{test_id}/{file_id}")
async def edit_test_name_post(request: Request, test_id: str, file_id: str, test_name: str = Form(...)):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    test_name = test_name.strip()
    if not test_name:
        return render_admin(ADMIN_EDIT_TEST_HTML, request, test_id=test_id, file_id=file_id, test_name=test_name, pdf_exists=False, error="Test name cannot be empty")
    await tests_col.update_one({"_id": ObjectId(test_id)}, {"$set": {"test_name": test_name}})
    return admin_redirect(f"/Alexadmin/manager/file/{file_id}", request)

@app.post("/Alexadmin/replace-test-html/{test_id}/{file_id}")
@app.post("/control/replace-test-html/{test_id}/{file_id}")
async def replace_test_html(request: Request, test_id: str, file_id: str, file: UploadFile = File(...)):
    if not is_control_authorized(request): return JSONResponse(status_code=401, content={"error": "Unauthorized"})
    try:
        content = await file.read()
        if not content: return JSONResponse(status_code=400, content={"error": "Empty file"})
        if len(content) > 4 * 1024 * 1024: return JSONResponse(status_code=400, content={"error": "File too large (max 4 MB)"})
        ok, errs = await ensure_telegram_ready()
        if not ok: return JSONResponse(status_code=500, content={"error": f"Telegram setup broken: {', '.join(errs)}"})
        test = await tests_col.find_one({"_id": ObjectId(test_id)})
        if not test: return JSONResponse(status_code=404, content={"error": "Test not found"})
        old_msg_id = test.get("telegram_message_id")
        if old_msg_id: await delete_from_telegram(old_msg_id)
        filename = file.filename or f"{test.get('test_name', 'test')}.html"
        tg = await upload_to_telegram(content, filename, caption=f"🔄 {test.get('test_name', 'test')}")
        if not tg: return JSONResponse(status_code=500, content={"error": "Telegram upload failed"})
        await tests_col.update_one({"_id": ObjectId(test_id)}, {
            "$set": {"telegram_file_id": tg["file_id"], "telegram_message_id": tg["message_id"], "telegram_file_unique_id": tg["file_unique_id"], "file_size": tg["file_size"], "updated_at": datetime.utcnow()},
            "$unset": {"html_url": "", "cloudinary_public_id": "", "html_content": ""}
        })
        return JSONResponse(status_code=200, content={"status": "success"})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

@app.post("/Alexadmin/upload-test-pdf/{test_id}/{file_id}")
@app.post("/control/upload-test-pdf/{test_id}/{file_id}")
async def upload_test_pdf(request: Request, test_id: str, file_id: str, file: UploadFile = File(...)):
    if not is_control_authorized(request): return JSONResponse(status_code=401, content={"error": "Unauthorized"})
    try:
        if not ObjectId.is_valid(test_id): return JSONResponse(status_code=400, content={"error": "Invalid test ID"})
        content = await file.read()
        if not content: return JSONResponse(status_code=400, content={"error": "Empty file"})
        if len(content) > 4 * 1024 * 1024: return JSONResponse(status_code=400, content={"error": "PDF too large (max 4 MB)"})
        if not content.startswith(b"%PDF-"): return JSONResponse(status_code=400, content={"error": "Please select a valid PDF file."})
        ok, errs = await ensure_telegram_ready()
        if not ok: return JSONResponse(status_code=500, content={"error": f"Telegram setup broken: {', '.join(errs)}"})
        test = await tests_col.find_one({"_id": ObjectId(test_id)})
        if not test: return JSONResponse(status_code=404, content={"error": "Test not found"})
        filename = (file.filename or f"{test.get('test_name', 'test')}.pdf").strip().replace("\r", "").replace("\n", "").replace("\x00", "")
        if not filename.lower().endswith(".pdf"): filename += ".pdf"
        tg = await upload_to_telegram(content, filename, caption=f"📄 PDF: {test.get('test_name', 'test')}")
        if not tg: return JSONResponse(status_code=502, content={"error": "Telegram upload failed. Old PDF was kept."})
        old_pdf_msg_id = test.get("pdf_telegram_message_id")
        update_result = await tests_col.update_one(
            {"_id": ObjectId(test_id)},
            {"$set": {"pdf_telegram_file_id": tg["file_id"], "pdf_telegram_message_id": tg["message_id"], "pdf_file_size": tg["file_size"], "pdf_file_name": filename, "updated_at": datetime.utcnow()}, "$unset": {"pdf_url": "", "pdf_public_id": ""}}
        )
        if update_result.matched_count == 0:
            await delete_from_telegram(tg["message_id"])
            return JSONResponse(status_code=500, content={"error": "Could not save PDF details. Old PDF was kept."})
        if old_pdf_msg_id and str(old_pdf_msg_id) != str(tg["message_id"]):
            await delete_from_telegram(old_pdf_msg_id)
        return JSONResponse(status_code=200, content={"status": "success"})
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"PDF upload failed: {str(e)}"})

# --- HELP CHATS & ACTIVITY ---

@app.get("/Alexadmin/helpchat")
async def admin_help_list(request: Request):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    await update_admin_heartbeat()
    pipeline = [
        {"$match": {"deleted_by_admin": {"$ne": True}}},
        {"$sort": {"timestamp": -1}},
        {"$group": {"_id": "$phone", "phone": {"$first": "$phone"}, "name": {"$first": "$name"}, "last_message": {"$first": "$timestamp"}}},
        {"$sort": {"last_message": -1}}
    ]
    users = await help_messages_col.aggregate(pipeline).to_list(None)
    for u in users:
        db_user = await users_col.find_one({"phone": u["phone"]})
        u["show_admin_online"] = db_user.get("show_admin_online", False) if db_user else False
    return render_admin(ADMIN_HELP_LIST_HTML, request, users=users)

@app.get("/Alexadmin/helpchat/{phone}")
async def admin_help_chat(request: Request, phone: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    await update_admin_heartbeat()
    user = await users_col.find_one({"phone": phone})
    user_name = user.get("name", "Unknown") if user else "Unknown"
    return render_admin(ADMIN_HELP_CHAT_HTML, request, user_phone=phone, user_name=user_name)

@app.post("/Alexadmin/toggle-admin-online/{phone}")
async def toggle_admin_online(request: Request, phone: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    user = await users_col.find_one({"phone": phone})
    if user:
        new_status = not user.get("show_admin_online", False)
        await users_col.update_one({"_id": user["_id"]}, {"$set": {"show_admin_online": new_status}})
    return admin_redirect("/Alexadmin/helpchat", request)

@app.get("/Alexadmin/active-users")
async def admin_active_users(request: Request):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    thirty_sec_ago = datetime.utcnow() - timedelta(seconds=30)
    online_users = await users_col.find({"last_active": {"$gte": thirty_sec_ago}}).sort("last_active", -1).to_list(None)
    return render_admin(ADMIN_ACTIVE_USERS_HTML, request, users=online_users)

@app.get("/Alexadmin/user-activity")
async def admin_user_activity(request: Request):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    now = datetime.utcnow()
    ist_now = now + timedelta(hours=5, minutes=30)
    today_str = ist_now.strftime("%Y-%m-%d")
    users = await users_col.find().sort("last_active", -1).to_list(None)
    activity_data = []
    for u in users:
        last_date = u.get("last_activity_date")
        count = u.get("daily_activity_count", 0)
        if last_date != today_str: count = 0
        last_active = u.get("last_active")
        if last_active:
            ist_last_active = last_active + timedelta(hours=5, minutes=30)
            last_active_str = ist_last_active.strftime("%d-%b-%Y %I:%M %p")
        else: last_active_str = "Never"
        activity_data.append({"name": u.get("name", "Unknown"), "phone": u.get("phone", "N/A"), "activity_count": count, "last_active_str": last_active_str})
    activity_data.sort(key=lambda x: x["activity_count"], reverse=True)
    return render_admin(ADMIN_USER_ACTIVITY_HTML, request, users=activity_data, total_users=len(activity_data))

# --- PLANS & SETTINGS ---

@app.get("/Alexadmin/update-plans")
async def admin_update_plans_get(request: Request):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    plans = await get_plans()
    return render_admin(ADMIN_UPDATE_PLANS_HTML, request, plans=plans)

@app.post("/Alexadmin/update-plans")
async def admin_update_plans_post(request: Request, plan_type: str = Form(...), price: int = Form(...), days: int = Form(...), desc: str = Form(...)):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    await db["settings"].update_one({"_id": "plans"}, {"$set": {f"{plan_type}.price": price, f"{plan_type}.days": days, f"{plan_type}.desc": desc}})
    plans = await get_plans()
    return render_admin(ADMIN_UPDATE_PLANS_HTML, request, plans=plans, success=f"{plan_type.capitalize()} Plan updated successfully!")

@app.post("/Alexadmin/toggle-plan-free/{plan_type}")
async def admin_toggle_plan_free(request: Request, plan_type: str):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    plans = await get_plans()
    if plan_type in ["gold", "diamond"]:
        new_status = not plans[plan_type]["is_free"]
        await db["settings"].update_one({"_id": "plans"}, {"$set": {f"{plan_type}.is_free": new_status}})
    return admin_redirect("/Alexadmin/update-plans", request)

@app.post("/Alexadmin/update-signup-trial")
async def admin_update_signup_trial(request: Request, trial_days: int = Form(...)):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    await db["settings"].update_one({"_id": "plans"}, {"$set": {"signup_trial_days": trial_days}})
    plans = await get_plans()
    return render_admin(ADMIN_UPDATE_PLANS_HTML, request, plans=plans, success=f"Signup Trial updated to {trial_days} days successfully!")

@app.get("/Alexadmin/testcontrol-settings")
async def admin_testcontrol_settings(request: Request):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    pwd = await get_testcontrol_password()
    return render_admin(ADMIN_TESTCONTROL_SETTINGS_HTML, request, password=pwd)

@app.post("/Alexadmin/testcontrol-settings")
async def admin_testcontrol_settings_post(request: Request, new_password: str = Form(...)):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    new_password = new_password.strip()
    if len(new_password) < 4:
        pwd = await get_testcontrol_password()
        return render_admin(ADMIN_TESTCONTROL_SETTINGS_HTML, request, password=pwd, error="Password must be at least 4 characters!")
    await set_testcontrol_password(new_password)
    return render_admin(ADMIN_TESTCONTROL_SETTINGS_HTML, request, password=new_password, success="✅ Test Control Password updated successfully! Saare purane control sessions logout ho gaye.")

@app.get("/Alexadmin/telegram-health")
async def telegram_health(request: Request):
    if not is_control_authorized(request): return admin_unauth_redirect(request)
    v = await verify_telegram_setup(force=True)
    o = await verify_channel_owner()
    return JSONResponse({
        "bot_ok": v["ok"], "bot_username": v["bot_username"],
        "channel_title": v["channel_title"], "channel_id": TELEGRAM_CHANNEL_ID,
        "owner_id": TELEGRAM_OWNER_ID, "owner_is_channel_admin": o.get("ok"),
        "owner_status": o.get("status"), "errors": v["errors"]
    })
