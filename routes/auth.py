"""Existing endpoint handlers; original paths and logic preserved."""
from core import *

@app.get("/")
async def index(request: Request):
    user = await get_current_user(request)
    if user: return RedirectResponse("/dashboard", 303)
    return RedirectResponse("/login", 303)

@app.get("/login")
async def login_get(request: Request, info: str = None):
    user = await get_current_user(request)
    if user: return RedirectResponse("/dashboard", 303)
    return render(LOGIN_HTML, info=info)

@app.post("/login")
async def login_post(request: Request, phone: str = Form(...), password: str = Form(...)):
    user = await users_col.find_one({"phone": phone})
    if not user or not verify_password(password, user["password"]):
        return render(LOGIN_HTML, error="Invalid phone or password")
    session_id = str(uuid.uuid4())
    now = datetime.utcnow()
    ist_now = now + timedelta(hours=5, minutes=30)
    today_str = ist_now.strftime("%Y-%m-%d")
    update_data = {"active_session_id": session_id, "last_login_at": now, "last_active": now}
    inc_data = {}
    if user.get("last_activity_date") != today_str:
        update_data["daily_activity_count"] = 1
        update_data["last_activity_date"] = today_str
    else:
        inc_data["daily_activity_count"] = 1
    update_query = {"$set": update_data}
    if inc_data: update_query["$inc"] = inc_data
    await users_col.update_one({"_id": user["_id"]}, update_query)
    token = create_token({"sub": phone, "name": user["name"], "sid": session_id})
    resp = RedirectResponse("/dashboard", 303)
    resp.set_cookie("token", token, httponly=True, max_age=315360000)
    return resp

@app.get("/signup")
async def signup_get(request: Request):
    user = await get_current_user(request)
    if user: return RedirectResponse("/dashboard", 303)
    return render(SIGNUP_HTML)

@app.post("/signup")
async def signup_post(name: str = Form(...), phone: str = Form(...), email: str = Form(...), password: str = Form(...)):
    phone = phone.strip()
    email = email.strip().lower()
    if not (phone.isdigit() and len(phone) == 10):
        return render(SIGNUP_HTML, error="Phone number must be exactly 10 digits! (Only numbers allowed)")
    if not email.endswith("@gmail.com"):
        return render(SIGNUP_HTML, error="Only Gmail (@gmail.com) email addresses are allowed for signup!")
    if await users_col.find_one({"phone": phone}):
        return render(SIGNUP_HTML, error="This Phone Number is already registered! Please login or use a new number.")
    if await users_col.find_one({"email": email}):
        return render(SIGNUP_HTML, error="This Email is already registered! Please use a different email.")
    plans = await get_plans()
    trial_days = plans.get("signup_trial_days", 7)
    free_trial_end = datetime.utcnow() + timedelta(days=trial_days)
    now = datetime.utcnow()
    ist_now = now + timedelta(hours=5, minutes=30)
    today_str = ist_now.strftime("%Y-%m-%d")
    try:
        await users_col.insert_one({
            "name": name, "phone": phone, "email": email,
            "password": get_password_hash(password),
            "created_at": now, "password_changed_at": now,
            "premium_until": free_trial_end, "premium_type": "gold",
            "active_session_id": None, "last_active": now,
            "daily_activity_count": 1, "last_activity_date": today_str,
            "show_admin_online": False
        })
        return RedirectResponse("/login", 303)
    except DuplicateKeyError:
        return render(SIGNUP_HTML, error="Account already exists with this Phone or Email!")
    except Exception as e:
        print(f"Signup Error: {e}")
        return render(SIGNUP_HTML, error="Something went wrong. Please try again.")

@app.get("/forgot")
async def forgot_get(): return render(FORGOT_HTML)

@app.post("/forgot")
async def forgot_post(email: str = Form(...), phone: str = Form(...), new_password: str = Form(...)):
    phone = phone.strip()
    email = email.strip().lower()
    user = await users_col.find_one({"email": email, "phone": phone})
    if not user:
        return render(FORGOT_HTML, error="Invalid Email and Phone Number combination!")
    new_session_id = str(uuid.uuid4())
    await users_col.update_one({"_id": user["_id"]}, {"$set": {
        "password": get_password_hash(new_password),
        "password_changed_at": datetime.utcnow(),
        "active_session_id": new_session_id
    }})
    return render(FORGOT_HTML, success="Password updated! Saare purane sessions logout ho gaye. Please login again.")

@app.get("/logout")
async def logout(request: Request):
    token = request.cookies.get("token")
    if token:
        try:
            payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
            phone = payload.get("sub")
            sid = payload.get("sid")
            if phone and sid:
                await users_col.update_one({"phone": phone, "active_session_id": sid}, {"$set": {"active_session_id": None}})
        except: pass
    resp = RedirectResponse("/login", 303)
    resp.delete_cookie("token")
    return resp
