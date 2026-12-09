import os
from pathlib import Path
import unicodedata
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def valid_password(value):
    return isinstance(value, str) and len(value) >= 5 and value[0].isupper() and any(
        unicodedata.category(char)[0] in ('P', 'S') for char in value
    )


def settings():
    return dict(DATA_ROOT=ROOT, DEMO=os.getenv("FACETRACK_DEMO") == "1",
                THRESHOLD=float(os.getenv("FACETRACK_THRESHOLD", "55")),
                MAX_CONTENT_LENGTH=2 * 1024 * 1024, SESSION_COOKIE_HTTPONLY=True,
                SESSION_COOKIE_SAMESITE="Strict", PERMANENT_SESSION_LIFETIME=28800)
