"""Streamlit dashboard. Start it with `jobmarket app` (needs `uv sync --extra app`)."""

from __future__ import annotations

import json
import os

import duckdb
import pandas as pd
import plotly.express as px
import streamlit as st

DB_PATH = os.environ.get("JOBMARKET_DB", "data/jobs.duckdb")

QUERY = """
SELECT uid, source, title, company, location, posted_at, first_seen, last_seen, n_postings,
       salary_min, salary_max, url, role, target_role, seniority, remote_policy, german_level,
       ad_language, skills, must_have_skills
FROM job_fields
"""


@st.cache_data(ttl=60)
def load_jobs(path: str) -> pd.DataFrame:
    with duckdb.connect(path, read_only=True) as con:
        df = con.execute(QUERY).df()
    df["skills"] = df["skills"].apply(lambda s: json.loads(s) if s else [])
    df["must_have"] = df["must_have_skills"].apply(  # each skill once per job, without its group
        lambda s: sorted({name for group in json.loads(s) for name in group}) if s else []
    )
    return df


def bar(data: pd.Series, title: str, label: str, top: int = 15):
    """Horizontal bar chart of the most frequent values."""
    counts = data.value_counts().head(top).rename_axis(label).reset_index(name="jobs")
    figure = px.bar(counts, x="jobs", y=label, orientation="h", title=title)
    return figure.update_layout(yaxis={"categoryorder": "total ascending"})


def main() -> None:
    st.set_page_config(page_title="AI & Data Jobs in Germany", layout="wide")
    st.title("AI & Data Jobs in Germany")
    st.caption(f"Database: `{DB_PATH}` · each job counted once, even if posted on several sources")

    if not os.path.exists(DB_PATH):
        st.info("No database yet. Run `jobmarket collect` first.")
        st.stop()
    df = load_jobs(DB_PATH)
    if df.empty:
        st.info("The database has no jobs yet. Run `jobmarket collect`.")
        st.stop()

    with st.sidebar:
        st.header("Filters")
        sources = st.multiselect("Source", sorted(df["source"].unique()))
        targets = st.multiselect("Target role", sorted(df["target_role"].dropna().unique()))
        roles = st.multiselect("Role", sorted(df["role"].dropna().unique()))
        levels = st.multiselect("Seniority", sorted(df["seniority"].dropna().unique()))
        companies = st.multiselect("Company", sorted(df["company"].dropna().unique()))
        place = st.text_input("Location contains")
        text = st.text_input("Title contains")
        if st.button("Reload data"):
            st.cache_data.clear()
            st.rerun()

    view = df
    for column, chosen in (("source", sources), ("target_role", targets), ("role", roles),
                           ("seniority", levels), ("company", companies)):  # fmt: skip
        if chosen:
            view = view[view[column].isin(chosen)]
    if place:
        view = view[view["location"].fillna("").str.contains(place, case=False, regex=False)]
    if text:
        view = view[view["title"].str.contains(text, case=False, regex=False)]

    cols = st.columns(4)
    cols[0].metric("Jobs", len(view))
    cols[1].metric("Companies", view["company"].nunique())
    cols[2].metric("With salary", int(view["salary_min"].notna().sum()))
    cols[3].metric("With extracted fields", int(view["role"].notna().sum()))

    left, right = st.columns(2)
    weekly = view.assign(week=pd.to_datetime(view["first_seen"]).dt.to_period("W").dt.start_time)
    per_week = weekly.groupby("week").size().reset_index(name="jobs")
    left.plotly_chart(
        px.bar(per_week, x="week", y="jobs", title="New jobs per week (first seen)"),
        width="stretch",
    )
    right.plotly_chart(bar(view["company"], "Top companies", "company"), width="stretch")

    skills = view["skills"].explode().dropna()
    if skills.empty:
        st.info("No extracted fields yet. Run `jobmarket extract` (see docs/extraction.md).")
    else:
        left, right = st.columns(2)
        must_have = view["must_have"].explode().dropna()
        left.plotly_chart(bar(must_have, "Must-have skills", "skill", top=25), width="stretch")
        right.plotly_chart(bar(skills, "All skills named", "skill", top=25), width="stretch")
        left, right = st.columns(2)
        left.plotly_chart(bar(view["role"].dropna(), "Roles", "role"), width="stretch")
        right.plotly_chart(bar(view["seniority"].dropna(), "Seniority", "level"), width="stretch")

    st.subheader("Jobs")
    table = view[["title", "company", "location", "source", "posted_at", "role", "seniority",
                  "n_postings", "salary_min", "salary_max", "url"]]  # fmt: skip
    st.dataframe(
        table.sort_values("posted_at", ascending=False),
        column_config={"url": st.column_config.LinkColumn("link")},
        hide_index=True,
        width="stretch",
    )


main()
