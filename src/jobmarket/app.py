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
SELECT j.uid, j.source, j.title, j.company, j.location, j.posted_at, j.first_seen, j.last_seen,
       j.n_postings, j.salary_min, j.salary_max, j.salary_currency, j.salary_period, j.url,
       e.required_skills, e.seniority_level
FROM jobs_unique AS j
LEFT JOIN extractions AS e USING (uid)
"""


@st.cache_data(ttl=60)
def load_jobs(path: str) -> pd.DataFrame:
    with duckdb.connect(path, read_only=True) as con:
        df = con.execute(QUERY).df()
    df["skills"] = df["required_skills"].apply(lambda s: json.loads(s) if s else [])
    return df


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
        companies = st.multiselect("Company", sorted(df["company"].dropna().unique()))
        place = st.text_input("Location contains")
        text = st.text_input("Title contains")
        if st.button("Reload data"):
            st.cache_data.clear()
            st.rerun()

    view = df
    if sources:
        view = view[view["source"].isin(sources)]
    if companies:
        view = view[view["company"].isin(companies)]
    if place:
        view = view[view["location"].fillna("").str.contains(place, case=False, regex=False)]
    if text:
        view = view[view["title"].str.contains(text, case=False, regex=False)]

    cols = st.columns(4)
    cols[0].metric("Jobs", len(view))
    cols[1].metric("Companies", view["company"].nunique())
    cols[2].metric("With salary", int(view["salary_min"].notna().sum()))
    cols[3].metric("With skills extracted", int(view["required_skills"].notna().sum()))

    left, right = st.columns(2)
    weekly = view.assign(week=pd.to_datetime(view["first_seen"]).dt.to_period("W").dt.start_time)
    left.plotly_chart(
        px.bar(
            weekly.groupby("week").size().reset_index(name="jobs"),
            x="week",
            y="jobs",
            title="New jobs per week (first seen)",
        ),
        width="stretch",
    )
    top_companies = view["company"].value_counts().head(15).reset_index()
    top_companies.columns = ["company", "jobs"]
    right.plotly_chart(
        px.bar(
            top_companies, x="jobs", y="company", orientation="h", title="Top companies"
        ).update_layout(yaxis={"categoryorder": "total ascending"}),
        width="stretch",
    )

    skills = view["skills"].explode().dropna()
    if skills.empty:
        st.info("No skills yet. Run `jobmarket extract` (needs an LLM API key).")
    else:
        top_skills = skills.value_counts().head(20).reset_index()
        top_skills.columns = ["skill", "jobs"]
        st.plotly_chart(
            px.bar(
                top_skills, x="jobs", y="skill", orientation="h", title="Top skills"
            ).update_layout(yaxis={"categoryorder": "total ascending"}),
            width="stretch",
        )

    st.subheader("Jobs")
    table = view[["title", "company", "location", "source", "posted_at", "n_postings",
                  "salary_min", "salary_max", "seniority_level", "url"]]  # fmt: skip
    st.dataframe(
        table.sort_values("posted_at", ascending=False),
        column_config={"url": st.column_config.LinkColumn("link")},
        hide_index=True,
        width="stretch",
    )


main()
