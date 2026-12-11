import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import nfl_analysis as nfl

st.set_page_config(page_title="NFL Dashboard", page_icon="🏈", layout="wide")

BLUE, ORANGE, GRAY, MUTED = "#257de0", "#f47230", "#b8c4d1", "#666666"


# --- Data (cached, so it only loads once) ---

@st.cache_data(ttl=6 * 60 *60, show_spinner="Loading play-by-play data...")
def load_season(season):
    return nfl.load_plays(nfl.download_season(season))


def efficiency(plays):
    """Offense EPA/play, defense EPA allowed/play, net, and ranks for every team."""
    t = pd.DataFrame({
        "off_epa": plays.groupby("posteam")["epa"].mean(),
        "def_epa": plays.groupby("defteam")["epa"].mean(),
    })
    t["net_epa"] = t["off_epa"] - t["def_epa"]
    t["off_rank"] = t["off_epa"].rank(ascending=False).astype(int)
    t["def_rank"] = t["def_epa"].rank(ascending=True).astype(int) # lower allowed = better
    t["net_rank"] = t["net_epa"].rank(ascending=False).astype(int)
    return t.sort_values("net_epa", ascending=False)


def records(df):
    """Wins, losses and ties for every team from the game results."""
    games = df.drop_duplicates("game_id")
    home = pd.DataFrame({"team": games["home_team"], "margin": games["result"]})
    away = pd.DataFrame({"team": games["away_team"], "margin": -games["result"]})
    both = pd.concat([home, away])
    return both.groupby("team")["margin"].agg(
        W=lambda m: (m > 0).sum(), L=lambda m: (m < 0).sum(), T=lambda m: (m == 0).sum()
    )


def weekly_epa(plays, team):
    """Week by week EPA per play for one team, next to the league average."""
    off = plays[plays["posteam"] == team].groupby("week")["epa"].mean()
    deff = plays[plays["defteam"] == team].groupby("week")["epa"].mean()
    league = plays.groupby("week")["epa"].mean()
    return pd.DataFrame({"offense": off, "defense": deff, "league": league}).dropna(subset=["offense"])


def line_vs_league(data, column, title, lower_is_better=False):
    fig = go.Figure()
    fig.add_scatter(x=data.index, y=data["league"], name="League avg", mode="lines",
                    line=dict(color=GRAY, width=2, dash="dash"))
    fig.add_scatter(x=data.index, y=data[column], name=column.title(), mode="lines+markers",
                    line=dict(color=BLUE, width=2, marker=dict(size=8)))
    fig.update_layout(title=title, height=340, margin=dict(t=50, b=10, l=10, r=10),
                      xaxis_title="Week", yaxis_title="EPA per play", hovermode="x unified",
                      legend=dict(orientation="h", y=-0.25))
    if lower_is_better:
        fig.update_yaxes(autorange="reversed")
    return fig


# --- Sidebar filters ---

st.sidebar.header("Filters")
season = st.sidebar.selectbox("Season", [2026, 2025])

try:
    df_season = load_season(season)
except Exception as e: # ex. no internet on the first load
    st.error(f"Couldn't load the {season} data: {e}")
    st.stop()

max_week = int(df_season["week"].max())
weeks = st.sidebar.slider("Weeks", 1, max_week, (1, max_week))
teams = sorted(df_season["posteam"].dropna().unique())
team = st.sidebar.selectbox("Your team", teams, index=teams.index("PHI") if "PHI" in teams else 0)
st.sidebar.caption("Data: nflverse play-by-play. Regular season only.")

df = df_season[df_season["week"].between(*weeks)]
plays = nfl.offensive_plays(df)
eff = efficiency(plays)
rec = records(df)


#