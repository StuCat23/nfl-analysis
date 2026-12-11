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
                    line=dict(color=BLUE, width=2), marker=dict(size=8))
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


# --- Header and key numbers ---

st.title(f"🏈 {team}: {season} season")
st.caption(f"Weeks {weeks[0]}-{weeks[1]} / {df['game_id'].nunique()} games / {len(plays):,} plays")

r = rec.loc[team] if team in rec.index else pd.Series({"W": 0, "L": 0, "T": 0})
row = eff.loc[team]
net_rank, off_rank, def_rank = (int(row[c]) for c in ("net_rank", "off_rank", "def_rank"))
c1, c2, c3, c4 = st.columns(4)
c1.metric("Record", f"{int(r['W'])}-{int(r['L'])}" + (f"-{int(r['T'])}" if r["T"] else ""))
c2.metric("Net efficiency rank", f"#{net_rank} of {len(eff)}", f"{row['net_epa']:+.3f} EPA/play")
c3.metric("Offense rank", f"#{off_rank}", f"{row['off_epa']:+.3f} EPA/play")
c4.metric("Defense rank", f"#{def_rank}", f"{row['def_epa']:+.3f} EPA allowed", delta_color="inverse")


# --- Tabs ---
tab_league, tab_team, tab_qb, tab_fourth = st.tabs(["League", "Team trends", "Quarterbacks", "4th downs"])

with tab_league:
    chart = eff.reset_index(names="team")
    chart["group"] = chart["team"].eq(team).map({True: team, False: "Other teams"})
    fig = px.scatter(
        chart, x="off_epa", y="def_epa", text="team", color="group",
        color_discrete_map={team: ORANGE, "Other teams": BLUE},
        hover_data={"off_epa": ":.3f", "def_epa": ":.3f", "net_rank": True, "group": False},
        labels={"off_epa": "Offense EPA/play (right = better)",
                "def_epa": "Defense EPA allowed/play (up = better)"},
    )
    fig.update_traces(textposition="top center", marker={"size": 11, "line": {"width": 2, "color": "white"}})
    fig.add_vline(x=chart["off_epa"].mean(), line_dash="dash", line_color=MUTED, line_width=1)
    fig.add_hline(y=chart["def_epa"].mean(), line_dash="dash", line_color=MUTED, line_width=1)
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(height=560, legend_title_text="", margin={"t": 20, "b": 10})
    st.plotly_chart(fig, width="stretch")

    st.subheader("Power rankings")
    table = eff.join(rec)[["net_rank", "W", "L", "net_epa", "off_epa", "def_epa"]]
    st.dataframe(
        table, width="stretch", height=400,
        column_config={
            "net_rank": st.column_config.NumberColumn("Rank"),
            "net_epa": st.column_config.NumberColumn("Net EPA", format="%+.3f"),
            "off_epa": st.column_config.NumberColumn("Off EPA", format="%+.3f"),
            "def_epa": st.column_config.NumberColumn("Def EPA allowed", format="%+.3f"),
        },
    )

with tab_team:
    weekly = weekly_epa(plays, team)
    left, right = st.columns(2)
    left.plotly_chart(line_vs_league(weekly, "offense", f"{team} offense by week"),
                      width="stretch")
    right.plotly_chart(line_vs_league(weekly, "defense", f"{team} defense by week (up = better)",
                                      lower_is_better=True), width="stretch")
    
    team_plays = plays[plays["posteam"] == team]
    pass_rate = (team_plays["play_type"] == "pass").mean() * 100
    league_pass_rate = (plays["play_type"] == "pass").mean() * 100
    st.metric("Pass reate", f"{pass_rate:.1f}%", f"{pass_rate - league_pass_rate:+.1f} pts vs league",
              delta_color="off")

with tab_qb:
    min_db = st.slider("Minimum dropbacks", 25, 400, 150, step=25)
    passes = plays[(plays["play_type"] == "pass") & plays["passer_player_name"].notna()]
    qbs = (
        passes.groupby(["passer_player_name", "posteam"])
        .agg(dropbacks=("epa", "size"), epa_per_play=("epa", "mean"), success=("success", "mean"))
        .query("dropbacks >=@min_db")
        .sort_values("epa_per_play", ascending=False)
        .reset_index()
    )
    qbs.insert(0, "rank", range(1, len(qbs) + 1))
    qbs["success"] *= 100
    st.dataframe(
        qbs, hide_index=True, width="stretch", height=520,
        column_config={
            "passer_player_name": "QB", "posteam": "Team",
            "epa_per_play": st.column_config.NumberColumn("EPA/dropback", format="%+.3f"),
            "success": st.column_config.ProgressColumn("Success rate", format="%.1f%%",
                                                       min_value=0, max_value=100),
        },
    )

with tab_fourth:
    fourth = df[(df["down"] == 4) & df["play_type"].isin(["pass", "run", "punt", "field_goal"])]
    went = fourth["play_type"].isin(["pass", "run"])
    go_rate = (went.groupby(fourth["posteam"]).mean() * 100).sort_values().rename("go_rate").reset_index()
    go_rate["highlight"] = go_rate["posteam"].eq(team).map({True: team, False: "Other teams"})

    fig = px.bar(go_rate, x="go_rate", y="posteam", orientation="h", color="highlight",
                 color_discrete_map={team: ORANGE, "Other teams": BLUE},
                 labels={"go_rate": "% of 4th downs where the team went for it", "posteam": ""})
    fig.add_vline(x=go_rate["go_rate"].mean(), line_dash="dash", line_color=MUTED, line_width=1,
                  annotation_text="league avg", annotation_font_color=MUTED)
    fig.update_layout(height=720, legend_title_text="", bargap=0.25, margin=dict(t=20, b=10))
    st.plotly_chart(fig, width="stretch")
