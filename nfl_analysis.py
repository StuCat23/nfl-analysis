import time
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import requests

# Settings
SEASON = 2026
BASE = Path(__file__).parent
DATA_DIR = BASE / "data"
CHART_DIR =  BASE / "charts"
URL = "https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_{season}.parquet"
MAX_AGE_HOURS = 12 # re-download if our copy is older than this (data updates during the season)


# Only load the columns we need: the full file has 370+ columns
COLUMNS = [
    "game_id", "week", "season_type", "posteam", "defteam", "home_team", "away_team",
    "home_score", "away_score", "result", "play_type", "down", "ydstogo",
    "yards_gained", "epa", "success", "passer_player_name",
]


# Chart syle: one calm color per series, quiet gridlines
BLUE, ORANGE = "#257de0", "#f47230"
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({
    "figure.dpi": 120, "axes.spines.top": False, "axes.spines.right": False,
    "axes.edgecolor": MUTED, "axes.labelcolor": TEXT, "xtick.color": MUTED,
    "ytick.color": MUTED, "axes.grid": True, "grid.color": GRID, "axes.axisbelow": True,
})


# --- Getting the data --- #

def download_season(season=SEASON):
    """Download the season file unless we already have a fresh copy."""
    DATA_DIR.mkdir(exist_ok=True)
    path = DATA_DIR / f"pbp_{season}.parquet"

    if path.exists():
        age_hours = (time.time() - path.stat().st_mtime) / 3600
        if age_hours < MAX_AGE_HOURS:
            print(f"Using cached data ({age_hours:.1f} hours old)")
            return path

    print(f"Downloading {season} play-by-play data...")
    with requests.get(URL.format(season=season), stream=True, timeout=60) as resp:
        resp.raise_for_status()
        with path.open("wb") as f:
            for chunk in resp.iter_content(chunk_size=1024 * 1024):
                f.write(chunk)
    print(f"Saved {path.stat().st_size / 1e6:.1f} MB")
    return path


def load_plays(path):
    df = pd.read_parquet(path, columns=COLUMNS)
    df = df[df["season_type"] == "REG"] # regular season only
    weeks = int(df["week"].max())
    print(f"Loaded {len(df):,} plays from {df['game_id'].nunique()} games (through week {weeks})\n")
    return df


def offensive_plays(df):
    """Real offensive snaps: passes and runs with a valid EPA (no penalties, kneels, spikes)."""
    return df[df["play_type"].isin(["pass", "run"]) & df["epa"].notna()]


# --- The questions --- #
def team_efficiency(plays):
    """Q1. Which teams are best on offense and defense? (EPA per play)"""
    offense = plays.groupby("posteam")["epa"].mean().rename("off_epa")
    defense = plays.groupby("defteam")["epa"].mean().rename("def_epa")
    teams = pd.concat([offense, defense], axis=1)
    teams["net"] = teams["off_epa"] - teams["def_epa"]
    teams = teams.sort_values("net", ascending=False)

    print("Q1. Best teams by net EPA per play (offense minus defense allowed)")
    print(teams.head(5).round(3).to_string(), "\n")

    fig, ax = plt.subplots(figsize=(8, 7))
    ax.scatter(teams["off_epa"], teams["def_epa"], s=60, color=BLUE,
               edgecolor="white", linewidths=1.5, zorder=3)
    for team, row in teams.iterrows():
        ax.annotate(team, (row["off_epa"], row["def_epa"]), xytext=(5, 4),
                    textcoords="offset points", fontsize=8, color=TEXT)
    ax.axvline(teams["off_epa"].mean(), color=MUTED, linewidth=1, linestyle="--")
    ax.axhline(teams["def_epa"].mean(), color=MUTED, linewidth=1, linestyle="--")
    ax.invert_yaxis()  # lower EPA allowed = better defense, so put it at the top
    ax.set_xlabel("Offense: EPA per play  (right = better)")
    ax.set_ylabel("Defense: EPA allowed per play  (up = better)")
    ax.set_title(f"NFL team efficiency, {SEASON} regular season", loc="left", color=TEXT)
    ax.text(0.99, 0.01, "Top right = good at both", transform=ax.transAxes,
            ha="right", va="bottom", fontsize=9, color=MUTED)
    fig.tight_layout()
    fig.savefig(CHART_DIR / "1_team_efficiency.png")
    plt.close(fig)
    return teams


def pass_vs_run(plays):
    """Q2. Is passing really more efficient than running, on every down?"""
    by_down = (
        plays[plays["down"].between(1, 3)]
        .groupby(["down", "play_type"])["success"].mean()
        .unstack() # one column for pass, one for run
        * 100
    )
    print("Q2. Success rate (%) by down")
    print(by_down.round(1).to_string(), "\n")

    fig, ax = plt.subplots(figsize=(7, 4.5))
    x = range(len(by_down))
    width = 0.38
    ax.bar([i - width / 2 for i in x], by_down["pass"], width = 0.02, color=BLUE, label="Pass")
    ax.bar([i + width / 2 for i in x], by_down["run"], width = 0.02, color=ORANGE, label="Run")
    for i, (p, r) in enumerate(zip(by_down["pass"], by_down["run"])):
        ax.text(i - width / 2, p + 0.8, f"{p:.0f}%", ha="center", fontsize=9, color=TEXT)
        ax.text(i + width / 2, r + 0.8, f"{p:.0f}%", ha="center", fontsize=9, color=TEXT)
    ax.set_xticks(list(x), [f"Down {int(d)}" for d in by_down.index])
    ax.set_ylabel("Success rate (%)")
    ax.set_ylim(0, by_down.values.max() * 1.15)
    ax.set_title("Pass vs. run success rate by down", loc="left", color=TEXT)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(CHART_DIR / "2_pass_vs_run.png")
    plt.close(fig)
    return by_down


def fourth_downs(df):
    """Q3. Which teams are most aggressive on 4th down, and does it pay off?"""
    fourth = df[(df["down"] == 4) & df["play_type"].isin(["pass", "run", "punt", "field_goal"])].copy()
    fourth["went_for_it"] = fourth["play_type"].isin(["pass", "run"])
    fourth["converted"] = fourth["went_for_it"] & (fourth["yards_gained"] >= fourth["ydstogo"])

    teams = fourth.groupby("posteam").agg(
        fourth_downs=("went_for_it", "size"),
        attempts=("went_for_it", "sum"),
        conversions=("converted", "sum"),
    )
    teams["go_rate"] = teams["attempts"] / teams["fourth_downs"] * 100
    teams["convert_rate"] = teams["conversions"] / teams["attempts"] * 100
    teams = teams.sort_values("go_rate")

    league_convert = teams["conversions"].sum() / teams["attempts"].sum() * 100
    print(f"Q3. Most aggressive 4th-down teams (league conversion rate: {league_convert:.0f})%")
    print(teams.sort_values("go_rate", ascending=False).head(5).round(1).to_string(), "\n")

    fig, ax = plt.subplots(figsize=(7,9))
    ax.barh(teams.index, teams["go_rate"], height=0.7, color=BLUE)
    ax.axvline(teams["go_rate"].mean(), color=MUTED, linewidth=1, linestyle="--")
    ax.text(teams["go_rate"].mean(), len(teams) - 0.3, " league avg", fontsize=8, color=MUTED)
    ax.set_xlabel("% of 4th downs where the team went for it")
    ax.set_title("4th-down aggressiveness by team", loc="left", color=TEXT)
    ax.tick_params(axis="y", labelsize=8)
    ax.grid(axis="y", visible=False)
    fig.tight_layout()
    fig.savefig(CHART_DIR / "3_fourth_down_aggressiveness.png")
    plt.close(fig)
    return teams


def qb_leaderboard(plays, min_dropbacks=150):
    """Q4. Which quarterbacks add the most value per dropback?"""
    passes = plays[(plays["play_type"] == "pass") & plays["passer_player_name"].notna()]
    qbs = passes.groupby(["passer_player_name", "posteam"]).agg(
        dropbacks=("epa", "size"),
        epa_per_play=("epa", "mean"),
        success_rate=("success", "mean"),
    )
    qbs = qbs[qbs["dropbacks"] >= min_dropbacks].sort_values("epa_per_play", ascending=False)
    qbs["success_rate"] *= 100

    print(f"Q4. Top 10 QBs by EPA per dropback (min {min_dropbacks} dropbacks)")
    print(qbs.head(10).round(3).to_string(), "\n")
    return qbs


def home_field(df):
    """Q5. How big is home-field advantage this season?"""
    games = df.drop_duplicates("game_id")[["game_id", "home_score", "away_score", "result"]]
    finished = games[games["result"] != 0] # ignore ties
    home_win_pct = (finished["result"] > 0).mean() * 100
    avg_margin = games["result"].mean()
    print(f"Q5. Home teams won {home_win_pct:.1f}% of {len(finished)} games, "
          f"by an average of {avg_margin:+.1f} points\n")
    return home_win_pct


def main():
    CHART_DIR.mkdir(exist_ok=True)
    try:
        path = download_season()
    except requests.RequestException as e:
        print(f"Couldn't download the data: {e}")
        return

    df = load_plays(path)
    plays = offensive_plays(df)

    team_efficiency(plays)
    pass_vs_run(plays)
    fourth_downs(df)
    qb_leaderboard(plays)
    home_field(df)

    print(f"Charts saved to the '{CHART_DIR.name}' folder")


if __name__ == "__main__":
    main()