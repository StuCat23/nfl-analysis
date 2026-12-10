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

def power_rankings(plays):
    """Rank teams by net EPA per play (offense minus defense allowed)"""
    off = plays.groupby("posteam")["epa"].mean()
    deff = plays.groupby("defteam")["epa"].mean()
    net = (off - deff).sort_values(ascending=False)
    return net.rank(ascending=False, method="first").astype(int), net


def build_report_data(df, plays):
    week = int(df["week"].max())

    games = df[df["week"] == week].drop_duplicates("game_id")
    results = [
        {"away": g.away_team, "away_score": int(g.away_score),
         "home": g.home_team, "home_score": int(g.home_score)}
         for g in games.itertuples()
    ]

    rank_now, net_now = power_rankings(plays)
    earlier = plays[plays["week"] < week]
    rank_before = power_rankings(earlier)[0] if not earlier.empty else rank_now
    movement = (rank_before - rank_now).reindex(rank_now.index).fillna(0).astype(int)

    top10 = [
        {"rank": int(rank_now[t]), "team": t, "net_epa": net_now[t], "move": int(movement[t])}
        for t in net_now.index[:10]
    ]
    biggest_riser = movement.idxmax()

    week_passes = plays[(plays["week"] == week) & (plays["play_type"] == "pass")]
    qbs = (
        week_passes.groupby(["passer_player_name", "posteam"])["epa"]
        .agg(["size", "mean"])
        .query("size >= 15") # at least 15 dropbacks this week
        .sort_values("mean", ascending=False)
        .head(3)
    )
    top_qbs = [{"name": n, "team": t, "epa": row["mean"], "dropbacks": int(row["size"])}
               for (n, t), row in qbs.iterrows()]

    favorite = None
    if FAVORITE_TEAM and FAVORITE_TEAM in rank_now.index:
        favorite = {"team": FAVORITE_TEAM, "rank": int(rank_now[FAVORITE_TEAM]),
                    "move": int(movement[FAVORITE_TEAM])}

    return {"week": week, "results": results, "top10": top10, "top_qbs": top_qbs,
            "riser": (biggest_riser, int(movement[biggest_riser])), "favorite": favorite}