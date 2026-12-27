import os

DEV = os.environ.get("LIFEOS_ENV") == "dev"  # anything else is treated as production
DATABASE_URL = os.environ["DATABASE_URL"]
SESSION_SECRET = os.environ["SESSION_SECRET"]
APP_URL = os.environ.get("APP_URL", "http://localhost:3000").rstrip("/")
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL")
MONTHLY_ANALYSES = int(os.environ.get("MONTHLY_ANALYSES", "20"))

if len(SESSION_SECRET) < 32:
    raise RuntimeError("SESSION_SECRET must be at least 32 characters (openssl rand -hex 32)")
