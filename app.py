#!/usr/bin/env python3
"""
A friendly dashboard to upload and visualize clinic schedules with interactive charts and utilization stats.
"""
import streamlit as st
import pandas as pd
import altair as alt

st.set_page_config(page_title="Clinic Scheduler", layout="wide")

st.title("📅 Clinic Scheduler Dashboard")

uploaded = st.file_uploader("Upload schedule CSV", type=["csv"])
if uploaded is None:
    st.info("First, run the optimizer to create a `schedule.csv`. Then, upload it here to see the results.")
    st.stop()

df = pd.read_csv(uploaded, parse_dates=False)
st.caption("Here’s the raw schedule exactly as it came out of the solver.")
st.subheader("Raw Schedule")
st.dataframe(df)

# Build Gantt-like chart with Altair
def time_to_minutes(t):
    h, m = map(int, t.split(":"))
    return h*60+m

df["start_min"] = df["start_time"].apply(time_to_minutes)
df["end_min"] = df["end_time"].apply(time_to_minutes)

doctors = sorted(df["doctor_id"].unique())
color = st.selectbox("Color by", ["doctor_id","room_id","patient_id"], index=0)

chart = alt.Chart(df).mark_bar().encode(
    x=alt.X("start_min:Q", title="Time of Day (minutes since midnight)"),
    x2="end_min:Q",
    y=alt.Y("doctor_id:N", sort=doctors, title="Doctor"),
    tooltip=["patient_id","doctor_id","room_id","start_time","end_time","duration_min"],
    color=color
).properties(height=400)

st.subheader("📊 Schedule Timeline")
st.altair_chart(chart, use_container_width=True)

# Utilization
util = df.groupby("doctor_id")["duration_min"].sum().reset_index(name="busy_min")
util["utilization_pct"] = (util["busy_min"] / (13*60)) * 100  # 13 hours clinic day (upper bound)
st.subheader("👨‍⚕️ Doctor Utilization (upper bound)")
st.caption("This assumes a 13‑hour clinic day as the maximum possible.")
st.dataframe(util)
