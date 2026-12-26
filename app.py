"""CivicPulse dashboard for Kshipra Jal Seva Limited.

Run locally:  streamlit run app.py
Every number comes from civicpulse.measures; this file only asks for them and shows them.
"""
import inspect
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from civicpulse import measures as m  # noqa: E402
from civicpulse.dashboard_data import connect  # noqa: E402

DATA_DIR = str(os.environ.get("CIVICPULSE_DATA_DIR", Path(__file__).resolve().parent / "app_data"))

st.set_page_config(page_title="CivicPulse | KJSL complaints", layout="wide")
st.markdown("""<style>
[data-testid="stMetricValue"] { font-size: 2.3rem; }
[data-testid="stMetricLabel"] p { font-size: 1.05rem; }
h1 { font-size: 2.2rem; }
</style>""", unsafe_allow_html=True)


@st.cache_resource
def database(data_dir: str):
    return connect(data_dir)


def cursor():
    return database(DATA_DIR).cursor()


def only(result):
    return result[0]["value"] if result else None


def filters(start, end, categories, areas):
    return dict(start=start, end=end, category=list(categories) or None, zone=list(areas) or None)


@st.cache_data(show_spinner=False, max_entries=512)
def headline(data_dir, start, end, categories, areas):
    con, f = cursor(), filters(start, end, categories, areas)
    return {
        "volume": only(m.volume(con, **f)),
        "median": only(m.median_hours_to_close(con, **f)),
        "p90": only(m.p90_hours_to_close(con, **f)),
        "share": only(m.share_closed_within_time(con, **f)),
        "backlog": only(m.open_backlog(con, end, category=f["category"], zone=f["zone"])),
    }


@st.cache_data(show_spinner=False, max_entries=512)
def ranked_zones(data_dir, start, end, categories, areas):
    con, f = cursor(), filters(start, end, categories, areas)
    g = dict(group_by=["zone"])
    volume = {r["zone"]: r["value"] for r in m.volume(con, **f, **g)}
    median = {r["zone"]: r["value"] for r in m.median_hours_to_close(con, **f, **g)}
    p90 = {r["zone"]: r["value"] for r in m.p90_hours_to_close(con, **f, **g)}
    share = {r["zone"]: r["value"] for r in m.share_closed_within_time(con, **f, **g)}
    backlog = {r["zone"]: r["value"] for r in
               m.open_backlog(con, end, category=f["category"], zone=f["zone"], **g)}
    rows = [{
        "Zone": z,
        "Complaints": volume[z],
        "Closed within time (%)": None if share.get(z) is None else round(share[z] * 100, 1),
        "Median hours to close": None if median.get(z) is None else round(median[z], 1),
        "90th percentile hours": None if p90.get(z) is None else round(p90[z], 1),
        "Open backlog": backlog.get(z, 0),
    } for z in volume]
    df = pd.DataFrame(rows, columns=["Zone", "Complaints", "Closed within time (%)",
                                     "Median hours to close", "90th percentile hours", "Open backlog"])
    # Worst first: lowest share closed within time. Zones with no measurable share go last.
    df = df.sort_values(["Closed within time (%)", "Complaints"], ascending=[True, False],
                        na_position="last").reset_index(drop=True)
    df.insert(0, "Rank", df.index + 1)
    return df


@st.cache_data(show_spinner=False, max_entries=512)
def volume_trend(data_dir, start, end, categories, areas, step):
    rows = m.volume(cursor(), group_by=[step], **filters(start, end, categories, areas))
    return pd.DataFrame(rows).rename(columns={"value": "Complaints registered"}).set_index(step)


@st.cache_data(show_spinner=False, max_entries=512)
def backlog_trend(data_dir, start, end, categories, areas):
    f = filters(start, end, categories, areas)
    rows = m.open_backlog_series(cursor(), start, end, category=f["category"], zone=f["zone"])
    return pd.DataFrame(rows).rename(columns={"value": "Open complaints"}).set_index("day")


con = cursor()
all_categories = [r[0] for r in con.execute(
    "SELECT category_name FROM dim_category WHERE NOT is_billing ORDER BY category_key").fetchall()]
all_zones = [r[0] for r in con.execute("SELECT zone_name FROM dim_zone ORDER BY zone_key").fetchall()]
first_day, last_day = con.execute("SELECT min(reg_date_key), max(reg_date_key) FROM fact_complaints").fetchone()

# ---- filters ---------------------------------------------------------------------
with st.sidebar:
    st.header("Filters")
    picked = st.date_input("Registered between", value=(first_day, last_day),
                           min_value=first_day, max_value=last_day, key="dates")
    categories = st.multiselect("Complaint type", all_categories, placeholder="All types", key="categories")
    areas = st.multiselect("Area (zone)", all_zones, placeholder="All areas", key="areas")
    st.caption("Leave a filter empty to include everything. Billing complaints are never counted.")

st.title("Complaints dashboard")
st.caption("Kshipra Jal Seva Limited, Ujjain. Complaints registered "
           f"{first_day:%d %b %Y} to {last_day:%d %b %Y}.")

if len(picked) != 2:
    st.info("Pick an end date to continue.")
    st.stop()
start, end = picked
categories, areas = tuple(categories), tuple(areas)

# ---- the five measures -----------------------------------------------------------
h = headline(DATA_DIR, start, end, categories, areas)
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Complaints registered", f"{h['volume']:,}")
c2.metric("Median hours to close", "n/a" if h["median"] is None else f"{h['median']:.1f}")
c3.metric("90th percentile hours", "n/a" if h["p90"] is None else f"{h['p90']:.1f}")
c4.metric("Closed within time allowed", "n/a" if h["share"] is None else f"{h['share'] * 100:.1f}%")
c5.metric(f"Open backlog on {end:%d %b}", f"{h['backlog']:,}")

# ---- ranked table ----------------------------------------------------------------
st.subheader("Zones ranked, worst first")
st.caption("Ranked by the share of complaints closed within the time allowed. "
           "Zones with few complaints can look better or worse by chance, so read Complaints alongside.")
table = ranked_zones(DATA_DIR, start, end, categories, areas)
if table.empty:
    st.warning("No complaints match these filters.")
else:
    st.dataframe(table, hide_index=True, width="stretch", key="ranked_table",
                 column_config={
                     "Closed within time (%)": st.column_config.NumberColumn(format="%.1f"),
                     "Median hours to close": st.column_config.NumberColumn(format="%.1f"),
                     "90th percentile hours": st.column_config.NumberColumn(format="%.1f"),
                 })

# ---- trends ----------------------------------------------------------------------
st.subheader("Trends")
left, right = st.columns(2)
with left:
    step_label = st.radio("Complaints registered per", ["Day", "Week", "Month"], index=1, horizontal=True, key="step")
    trend = volume_trend(DATA_DIR, start, end, categories, areas, step_label.lower())
    st.line_chart(trend, y="Complaints registered")
with right:
    st.markdown("**Open backlog at the end of each day**")
    st.line_chart(backlog_trend(DATA_DIR, start, end, categories, areas), y="Open complaints")

with st.expander("How each number is worked out"):
    for name, fn in m.MEASURES.items():
        st.markdown("\n\n".join(inspect.getdoc(fn).split("\n\n")[:2]))
