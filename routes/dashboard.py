"""Existing endpoint handlers; original paths and logic preserved."""
from core import *

@app.get("/dashboard")
async def dashboard(request: Request):
    user = await get_current_user(request)
    if not user:
        resp = RedirectResponse("/login?info=You+were+logged+in+from+another+browser.+Please+login+again.", 303)
        resp.delete_cookie("token")
        return resp
    plans = await get_plans()
    gold_is_free = plans["gold"]["is_free"]
    diamond_is_free = plans["diamond"]["is_free"]
    gold_js_price = "FREE" if gold_is_free else f"₹{plans['gold']['price']}"
    diamond_js_price = "FREE" if diamond_is_free else f"₹{plans['diamond']['price']}"
    premium_until = user.get("premium_until")
    premium_type = user.get("premium_type", "none")
    is_premium = False
    is_diamond = False
    premium_date = "Expired"
    premium_days_left = 0
    if premium_until:
        now = datetime.utcnow()
        if premium_until > now:
            is_premium = True
            premium_date = premium_until.strftime("%Y-%m-%d")
            premium_days_left = (premium_until - now).days
            if premium_type == "diamond": is_diamond = True
        else:
            premium_date = "Expired"
            premium_type = "none"
    folders_list = []
    async for f in folders_col.find().sort([("order", 1), ("_id", 1)]):
        folder_data = {"id": str(f["_id"]), "name": f["name"], "files": []}
        async for fi in files_col.find({"folder_id": str(f["_id"])}).sort([("order", 1), ("_id", 1)]):
            file_data = {"id": str(fi["_id"]), "name": fi["file_name"], "tests": []}
            async for t in tests_col.find({"file_id": str(fi["_id"])}).sort([("order", 1), ("_id", 1)]):
                pdf_link = f"/pdf/{t['_id']}" if t.get("pdf_telegram_file_id") else None
                file_data["tests"].append({
                    "id": str(t["_id"]), "test_name": t["test_name"],
                    "pdf_url": pdf_link, "is_free": t.get("is_free", False)
                })
            folder_data["files"].append(file_data)
        folders_list.append(folder_data)
    return render(DASHBOARD_HTML, name=user["name"], phone=user["sub"], folders=folders_list, is_premium=is_premium, is_diamond=is_diamond, premium_date=premium_date, premium_days_left=premium_days_left, plans=plans, gold_js_price=gold_js_price, diamond_js_price=diamond_js_price, gold_is_free=gold_is_free, diamond_is_free=diamond_is_free)

@app.get("/test/{test_id}")
async def view_test(request: Request, test_id: str):
    user = await get_current_user(request)
    if not user: return RedirectResponse("/login", 303)
    try:
        test = await tests_col.find_one({"_id": ObjectId(test_id)})
        if not test:
            return HTMLResponse(content="<h1 style='text-align:center;margin-top:50px;'>Test Not Found</h1>")
        plans = await get_plans()
        gold_is_free = plans["gold"]["is_free"]
        diamond_is_free = plans["diamond"]["is_free"]
        is_free = test.get("is_free", False)
        if not is_free and not gold_is_free and not diamond_is_free:
            premium_until = user.get("premium_until")
            if not premium_until or premium_until < datetime.utcnow():
                return HTMLResponse(content="<h1 style='text-align:center;margin-top:50px;color:#dc2626;'>🔒 Premium Required to start this test</h1><div style='text-align:center;margin-top:20px;'><a href='/dashboard'>Go back to Dashboard</a></div>")
        tg_file_id = test.get("telegram_file_id")
        if tg_file_id:
            content = await download_from_telegram(tg_file_id)
            if content: return HTMLResponse(content=content.decode("utf-8", errors="replace"))
            return HTMLResponse(content="<h1 style='text-align:center;margin-top:50px;color:#dc2626;'>Error loading test. Please try again.</h1>")
        if "html_content" in test:
            return HTMLResponse(content=test["html_content"])
    except Exception as e:
        print("Error:", e)
    return HTMLResponse(content="<h1 style='text-align:center;margin-top:50px;'>Test Not Found</h1>")

@app.get("/pdf/{test_id}")
async def serve_pdf(request: Request, test_id: str):
    user = await get_current_user(request)
    if not user:
        return RedirectResponse("/login", 303)
    try:
        if not ObjectId.is_valid(test_id):
            return HTMLResponse(content="<h1>PDF not found</h1>", status_code=404)
        test = await tests_col.find_one({"_id": ObjectId(test_id)})
        if not test or not test.get("pdf_telegram_file_id"):
            return HTMLResponse(content="<h1>PDF not found</h1>", status_code=404)
        plans = await get_plans()
        diamond_is_free = plans["diamond"]["is_free"]
        is_free = test.get("is_free", False)
        if not is_free and not diamond_is_free and not is_diamond_user(user):
            return HTMLResponse(
                content="<h1 style='text-align:center;margin-top:50px;color:#dc2626;'>🔒 Diamond Plan Required for PDF</h1>",
                status_code=403
            )
        content = await download_from_telegram(test["pdf_telegram_file_id"])
        if not content:
            return HTMLResponse(content="<h1>Error downloading PDF. Please try again.</h1>", status_code=502)
        if not content.startswith(b"%PDF-"):
            return HTMLResponse(content="<h1>Stored file is not a valid PDF.</h1>", status_code=415)
        raw_name = str(test.get("test_name") or "test").replace("\r", " ").replace("\n", " ").replace("\x00", " ").strip()
        raw_name = raw_name.replace("/", "-").replace("\\", "-").replace('"', "'")
        if raw_name.lower().endswith(".pdf"): raw_name = raw_name[:-4]
        if not raw_name: raw_name = "test"
        unicode_filename = f"{raw_name}.pdf"
        encoded_filename = urllib.parse.quote(unicode_filename.encode("utf-8"), safe="")
        ascii_base = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_name).strip("._-") or "test"
        ascii_filename = f"{ascii_base}.pdf"
        headers = {
            "Content-Disposition": f'inline; filename="{ascii_filename}"; filename*=UTF-8\'\'{encoded_filename}',
            "Content-Length": str(len(content)),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Accept-Ranges": "bytes"
        }
        return Response(content=content, media_type="application/pdf", headers=headers)
    except Exception as e:
        return HTMLResponse(content="<h1>Error loading PDF. Please contact admin.</h1>", status_code=500)

@app.get("/help")
async def user_help(request: Request):
    user = await get_current_user(request)
    if not user: return RedirectResponse("/login", 303)
    return render(HELP_CHAT_HTML)
