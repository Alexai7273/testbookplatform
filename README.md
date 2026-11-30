# 📚 TestbookPlatform (Online Test & Premium Content Platform)

TestbookPlatform ek **modern, high-performance aur low-cost** online testing platform hai. Yeh platform specially coaching institutes aur independent educators ke liye banaya gaya hai. Iska sabse bada USP (Unique Selling Proposition) yeh hai ki isme **Telegram ko free Cloud Storage (CDN)** ki tarah use kiya gaya hai, jisse server ka kharcha almost zero ho jata hai.

---

## 🚀 Key Features (Kya Kya Kar Sakta Hai?)

### 👤 1. User Panel
* **Secure Authentication:** Phone number, Email (Gmail only) aur password se Login/Signup.
* **Single Device Login:** Ek samay par sirf ek hi device par login allowed (Session management).
* **Premium Plans (Gold & Diamond):** 
  * **Gold:** Saare tests unlock.
  * **Diamond:** Saare tests + PDF downloads unlock.
  * **Free Trial:** Naye users ko signup par free trial (default 7 days).
* **Test Engine:** HTML based tests jo directly Telegram se fetch hokar user ke browser me open hote hain.
* **PDF Library:** Diamond plan walo ke liye secure PDF download.
* **My Exams:** Pasandida folders ko save karne ka option (Local Storage).
* **UI/UX:** Glassmorphism design, dark/light mode, aur mobile-first layout.

### 💬 2. Live Help & Support (Chat System)
* **Real-time Chat:** User aur Admin ke beech direct chat.
* **File Sharing:** Chat me images, PDFs aur HTML files bhej sakte hain.
* **WhatsApp-Style Clean UI:** Clean bubbles, read receipts (✓✓), aur dark/light mode support.
* **Admin Online/Offline Status:** User ko pata rahega ki admin online hai ya nahi.

### 🔐 3. Admin Panel (`/Alexadmin`)
* **Dashboard:** Total Premium/Free users ki ginti.
* **Premium Manager:** Kisi bhi user ko Gold/Diamond premium manually add/remove karein.
* **Test Manager:** Folders, Files, aur Tests create karein. Drag & Drop (↑↓) se reorder karein.
* **Upload System:** HTML tests aur PDFs directly Telegram channel par upload hoti hain.
* **User Activity Tracker:** Kaun user aaj kitni baar aaya, sab track hota hai.
* **Update Plans:** Gold/Diamond ke price, days aur description change karein.
* **Test Control Delegation:** Kisi dusre bande ko limited access de sakte hain bina admin password share kiye.

### 🎛️ 4. Test Control Panel (`/testcontrol`)
* **Delegated Access:** Sirf folders aur tests manage karne ki permission.
* Alag password se secure, taaki Admin apna main password share na kare.

---

## 🛠️ Tech Stack (Kya Use Hua Hai?)

* **Backend:** Python, FastAPI (Superfast API framework)
* **Database:** MongoDB (Motor - Async Driver)
* **File Storage:** Telegram Bot API (Zero-cost unlimited storage)
* **Frontend:** HTML5, Vanilla CSS (Glassmorphism), Vanilla JavaScript
* **Security:** Bcrypt (Password Hashing), JWT (JSON Web Tokens), HttpOnly Cookies
* **Deployment:** Heroku / Vercel / Render

---

## 📂 Project Structure (Folder Structure)

```text
testbook-platform/
│
├── app.py                  # FastAPI entry point (Main app)
├── core.py                 # Configuration, DB connections, Telegram API logic
├── config.py               # Environment variables loader
├── database.py             # DB collections export
├── requirements.txt        # Python dependencies
│
├── routes/                 # API Endpoints (Modular routing)
│   ├── auth.py             # Login, Signup, Logout
│   ├── dashboard.py        # User dashboard & test viewing
│   ├── api.py              # Chat APIs, Ping, File uploads
│   └── admin.py            # Admin panel, Test manager, Premium settings
│
├── templates/              # Jinja2 HTML Templates (Frontend)
│   ├── login.html
│   ├── dashboard.html
│   ├── help.html
│   ├── admin.html
│   └── ... (other 25+ templates)
│
└── static/                 # Static assets
    └── style.css           # Main stylesheet (Glassmorphism UI)
