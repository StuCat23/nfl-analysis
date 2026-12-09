import argparse
import logging
import os
import smtplib
import ssl
import sys
import time
from email.message import EmailMessage
from email.utils import make_msgid
from html import escape
from pathlib import Path

from dotenv import load_dotenv

import nfl_analysis as nfl

BASE = Path(__file__).parent
LOG_FILE = BASE / "report.log"
PREVIEW_FILE = BASE / "preview.html"

load_dotenv(BASE / ".env")
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", 465))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
REPORT_TO = os.getenv("REPORT_TO") or SMTP_USER
FAVORITE_TEAM = os.getenv("FAVORITE_TEAM", "").upper()

# Log a file and the screen, with timestamps, so you can see what happened while you were away
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(message)s",
    handlers=[logging.FileHandler(LOG_FILE), logging.StreamHandler()],
)
log = logging.getLogger("weekly_report")


# --- Build the numbers ---
