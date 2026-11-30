"""Environment configuration. Set these values in Heroku Config Vars."""
import os
from dotenv import load_dotenv
load_dotenv()
MONGODB_URI = os.getenv("MONGODB_URI", "mongodb+srv://alexfjk.mongodb.net/?appName=Cluster0")
SECRET_KEY = os.getenv("SECRET_KEY", "super_secret_key_here")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@example.com")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "Alex")
BOT_TOKEN = os.getenv("BOT_TOKEN", "85317326:dsR-ikBg63ViVbrnttw6YZY_A")
TELEGRAM_CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID", "-1004411144348")
TELEGRAM_OWNER_ID = os.getenv("TELEGRAM_OWNER_ID", "8644019747")
