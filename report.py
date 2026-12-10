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


# --- Turn the numbers into an email ---

def move_label(move):
    if move > 0:
        return f'<span style="color:#008a17">▲{move}</span>'
    if move < 0:
        return f'<span style="color:#dc3c3d">▼{-move}</span>'
    return '<span style="color:#999">–</span>'


def render_html(data, chart_cid):
    td = 'style="padding:4px 10px;border-bottom:1px solid #eee"'
    games = "".join(
        f"<tr><td {td}>{escape(g['away'])} {g['away_score']}</td>"
        f"<td {td}>@ {escape(g['home'])} {g['home_score']}</td></tr>"
        for g in data["results"]
    )
    rankings = "".join(
        f"<tr><td {td}>{r['rank']}</td><td {td}><b>{escape(r['team'])}</b></td>"
        f"<td {td}>{r['net_epa']:+.3f}</td><td {td}>{move_label(r['move'])}</td></tr>"
        for r in data["top10"]
    )
    qbs = "".join(
        f"<li><b>{escape(q['name'])}</b> ({escape(q['team'])}): "
        f"{q['epa']:+.2f} EPA per dropback on {q['dropbacks']} dropbacks</li>"
        for q in data["top_qbs"]
    ) or "<li>Not enough data yet this week.</li>"

    fav = ""
    if data["favorite"]:
        f = data["favorite"]
        fav = (f"<p style='background:#f4f8fd;padding:10px'>Your team, <b>{escape(f['team'])}</b>, "
               f"is ranked <b>#{f['rank']}</b> {move_label(f['move'])}</p>")

    team, jump = data["riser"]
    return f"""\
<html><body style="font-family:Arial,sans-serif;color:#191919;max-width:640px">
  <h2>NFL Weekly Report: Week {data['week']}</h2>
  {fav}
  <h3>Results</h3>
  <table style="border-collapse:collapse">{games}</table>
  <h3>Power rankings (net EPA per play)</h3>
  <p style="color:#666">Biggest riser: <b>{escape(team)}</b> {move_label(jump)}</p>
  <table style="border-collapse:collapse">
    <tr><th align="left" {td}>#</th><th align="left" {td}>Team</th>
        <th align="left" {td}>Net EPA</th><th align="left" {td}>Move</th></tr>
    {rankings}
  </table>
  <h3>Top QBs this week</h3>
  <ul>{qbs}</ul>
  <h3>Season so far</h3>
  <img src="cid:{chart_cid[1:-1]}" width="600" alt="Team efficiency chart">
  <p style="color:#999;font-size:12px">Data: nflverse. Sent automatically by report.py.</p>
</body></html>"""


def build_email(data, chart_path):
    chart_cid = make_msgid() # unique ID so the html can point to the attached imaage
    msg = EmailMessage()
    msg["Subject"] = f"NFL Weekly Report: Week {data['week']}"
    msg["From"] = SMTP_USER or "report@example.com"
    msg["To"] = REPORT_TO or "you@example.com"

    # Plain text version for email apps that don't show HTML
    top = ", ".join(f"{r['rank']}. {r['team']}" for r in data["top10"][:5])
    msg.set_content(f"NFL Week {data['week']} report.\nTop 5: {top}\n(View in an HTML email app for the full report.)")

    html = render_html(data, chart_cid)
    msg.add_alternative(html, subtype="html")
    msg.get_payload()[1].add_related(chart_path.read_bytes(), "image", "png", cid=chart_cid)
    return msg, html


# --- Send email (with retries) ---
def send_email(msg, attempts=3, wait_seconds=30):
    if not (SMTP_USER and SMTP_PASSWORD):
        raise RuntimeError("SMTP_USER and SMTP_PASSWORD must be set in .env")

    for attempt in range(1, attempts + 1):
        try:
            if SMTP_PORT == 465:
                server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ssl.create_default_context(), timeout=30)
            else:
                server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30)
                server.starttls(context=ssl.create_default_context())
            with server:
                server.login(SMTP_USER, SMTP_PASSWORD)
                server.send_message(msg)
            log.info("Email sent to %s", msg["To"])
            return
        except smtplib.SMTPAuthenticationError:
            raise  # wrong password: retrying won't help
        except (smtplib.SMTPException, OSError) as e:
            log.warning("Send attempt %d/%d failed: %s", attempt, attempts, e)
            if attempt == attempts:
                raise
            time.sleep(wait_seconds)



def main():
    parser = argparse.ArgumentParser(description="Build and email the weekly NFL report.")
    parser.add_argument("--dry-run", action="store_true",
                        help="save preview.html instead of sending an email")
    args = parser.parse_args()

    log.info("Starting weekly report (dry run: %s)", args.dry_run)
    try:
        nfl.CHART_DIR.mkdir(exist_ok=True)
        df = nfl.load_plays(nfl.download_season())
        plays = nfl.offensive_plays(df)
        nfl.team_efficiency(plays) # creates the chart image
        chart_path = nfl.CHART_DIR / "1_team_efficiency.png"

        data = build_report_data(df, plays)
        msg, html = build_email(data, chart_path)

        if args.dry_run:
            # Point the image at the file on disk so the preview shows it in a browser
            preview = html.replace('src="cid:', 'data-cid="').replace(
                'width="600"', f'src="{chart_path.as_posix()}" width="600"')
            PREVIEW_FILE.write_text(preview, encoding="utf-8")
            log.info("Dry run: preview saved to %s", PREVIEW_FILE.name)
        else:
            send_email(msg)
    except Exception:
        log.exception("Weekly report FAILED") # writes the full error to report.log
        sys.exit(1) # non-zero exit tells the scheduler something went wrong

    log.info("Done")


if __name__ == "__main__":
    main()