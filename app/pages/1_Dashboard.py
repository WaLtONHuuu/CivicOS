import pandas as pd
import plotly.express as px
import streamlit as st

import db
from ui_helpers import date_controls, show_data_info

st.title("Statistics")

# line color
BOROUGH_COLORS = {
    "BROOKLYN": "#2a78d6",
    "QUEENS": "#eb6834",
    "MANHATTAN": "#1baf7a",
    "BRONX": "#eda100",
    "STATEN ISLAND": "#e87ba4",
    "Unspecified": "#9a9a9a",
    "Selected boroughs total": "#6250d6"
}
MIN_CLOSED = 20  # groups with fewer closed requests are too small to compare

info = show_data_info()
start_date, end_date = date_controls(info)

baseline = db.get_dashboard_baseline(start_date, end_date)

all_total = baseline["total"]
if all_total == 0:
    st.info("No requests in this date range.")
    st.stop()

all_rate = baseline["rate"]
all_median = baseline["median"]
first_created = pd.Timestamp(baseline["first_created"])
last_created = pd.Timestamp(baseline["last_created"])
st.caption(
    f"Selected dates contain {all_total:,} requests from {first_created:%Y-%m-%d %H:%M} "
    f"to {last_created:%Y-%m-%d %H:%M} (New York time)."
)

st.sidebar.header("Filters")
boroughs = db.get_boroughs(start_date, end_date)
picked_boroughs = st.sidebar.multiselect("Boroughs", boroughs, default=boroughs)

statuses = db.get_statuses(picked_boroughs, start_date, end_date)
picked_statuses = st.sidebar.multiselect("Status", statuses, default=statuses)

start_hour, end_hour = st.sidebar.slider("Hour of the day", 0, 23, (0, 23))
complaint_types = db.get_complaint_types(picked_boroughs, picked_statuses, start_hour, end_hour, start_date, end_date)
complaint_type = st.sidebar.selectbox("Complaint type", ["All"] + complaint_types)

df = db.get_dashboard_requests(picked_boroughs, picked_statuses, start_hour, end_hour, complaint_type, start_date, end_date)
if len(df) == 0:# stop here if nothing is left after filtering
    st.warning("No requests match these filters. Try changing them in the sidebar.")
    st.stop()

closed_df = df[(df["status"] == "Closed") & (df["hours"] >= 0)]#close time for the closed requests.


total = len(df)#Headline lines for the filtered data
closed = (df["status"] == "Closed").sum()
rate = closed / total * 100
is_filtered = total < all_total  # only compare when some filter is on

col1, col2, col3, col4 = st.columns(4)
col1.metric("Total requests", f"{total:,}")
col2.metric("Closed", f"{closed:,}")
if is_filtered:
    col3.metric("Closed rate", f"{rate:.1f}%", f"{rate - all_rate:+.1f} pts vs selected dates")
else:
    col3.metric("Closed rate", f"{rate:.1f}%")
if len(closed_df) == 0:
    col4.metric("Median time to close", "N/A")
elif is_filtered:
    median = closed_df["hours"].median()
    # delta_color="inverse": a shorter time is good, so show it in green
    col4.metric("Median time to close", f"{median:.1f} h", f"{median - all_median:+.1f} h vs selected dates",
                delta_color="inverse")
else:
    col4.metric("Median time to close", f"{closed_df['hours'].median():.1f} h")


tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs(
    ["Requests over time", "Share by borough", "Complaint types",
     "Time to close", "Space-time view", "Raw data"]
)#charts in taps.


with tab1:
    interval = st.radio("Group time by", ["Auto", "Hour", "Day"], horizontal=True)
    if interval == "Auto":
        interval = "Hour" if start_date == end_date else "Day"
    trend_rows = df.copy()
    sample_day = (
        info["total"] == 10000
        and info["first_record"][:10] == "2026-10-01"
        and info["last_record"][:16] == "2026-10-01T20:07"
    )
    keep_partial = True
    if sample_day:
        st.caption("This sample covers only part of October 1, ending at 20:07.")
        if interval == "Hour":
            keep_partial = st.checkbox("Include the partial final hour", value=True)
            if not keep_partial:
                trend_rows = trend_rows[trend_rows["hour"] < 20]

    created = pd.to_datetime(trend_rows["created_date"], format="mixed")
    if interval == "Hour":
        times = created.dt.floor("h")
        timeline = pd.date_range(pd.Timestamp(start_date), pd.Timestamp(end_date) + pd.Timedelta(days=1),
                                 freq="h", inclusive="left")
        timeline = timeline[(timeline.hour >= start_hour) & (timeline.hour <= end_hour)]
        if sample_day:
            last_hour = pd.Timestamp(info["last_record"]).floor("h")
            timeline = timeline[timeline <= last_hour] if keep_partial else timeline[timeline < last_hour]
    else:
        times = created.dt.floor("D")
        timeline = pd.date_range(start_date, end_date, freq="D")

    if trend_rows.empty or len(timeline) == 0:
        st.info("No records to plot. Try including the partial final hour.")
    else:
        # 补齐选中时间段的坐标，避免没有记录的时段被折线直接跳过。
        counts = trend_rows.groupby([times.rename("time"), "borough"]).size()
        index = pd.MultiIndex.from_product([timeline, picked_boroughs], names=["time", "borough"])
        trend = counts.reindex(index, fill_value=0).reset_index(name="requests")
        city = trend.groupby("time")["requests"].sum().reset_index()
        city["borough"] = "Selected boroughs total"
        trend = pd.concat([trend, city])
        fig = px.line(trend, x="time", y="requests", color="borough", markers=True,
                      color_discrete_map=BOROUGH_COLORS,
                      labels={"time": "New York local creation time", "requests": "Requests", "borough": "Borough"})
        fig.update_layout(hovermode="x unified")
        st.plotly_chart(fig)
        st.caption("Counts follow all filters. Zero means no matching stored records, not confirmed absence of complaints.")
        st.download_button("Download trend", trend.to_csv(index=False), "request_trend.csv", "text/csv")


with tab2:# Pie chart
    by_borough = df["borough"].value_counts().reset_index()  # columns: borough, count
    fig = px.pie(by_borough, names="borough", values="count", color="borough",
                 color_discrete_map=BOROUGH_COLORS, hole=0.4)
    fig.update_traces(textinfo="percent+label")
    fig.update_layout(showlegend=False)
    st.plotly_chart(fig)


with tab3:# Most common complaint types
    top_n = st.slider("How many complaint types to show", 5, 30, 10)
    top_types = df["complaint_type"].value_counts().head(top_n).reset_index()
    fig = px.bar(top_types, x="count", y="complaint_type", orientation="h",
                 labels={"count": "Requests", "complaint_type": "Complaint type"},
                 height=300 + top_n * 15)
    fig.update_yaxes(autorange="reversed")  # biggest bar on top
    st.plotly_chart(fig)


with tab4:# Time to close
    if len(closed_df) == 0:
        st.info("No closed requests for these filters.")
    else:
        group_by = st.radio("Group by", ["Borough", "Complaint type"], horizontal=True)
        stat = st.radio("Statistic", ["Median", "Average"], horizontal=True)
        column = "borough" if group_by == "Borough" else "complaint_type"

        counts = closed_df[column].value_counts()#Count the number of closed requests for each group (borough or complaint type)
        big_groups = counts[counts >= MIN_CLOSED].index
        kept_df = closed_df[closed_df[column].isin(big_groups)]

        if len(kept_df) == 0:
            st.info(f"No group has at least {MIN_CLOSED} closed requests.")
        else:
            if stat == "Median":
                hours = kept_df.groupby(column)["hours"].median()
            else:
                hours = kept_df.groupby(column)["hours"].mean()
            hours = hours.round(1).sort_values(ascending=False).reset_index()

            if group_by == "Borough":
                fig = px.bar(hours, x="borough", y="hours", color="borough",
                             color_discrete_map=BOROUGH_COLORS,
                             labels={"borough": "Borough", "hours": f"{stat} hours to close"})
                fig.update_layout(showlegend=False)
            else:
                hours = hours.head(15)  # the 15 slowest types
                fig = px.bar(hours, x="hours", y="complaint_type", orientation="h",
                             labels={"complaint_type": "Complaint type",
                                     "hours": f"{stat} hours to close"}, height=550)
                fig.update_yaxes(autorange="reversed")  # slowest on top
            st.plotly_chart(fig)

            skipped = len(counts) - len(big_groups)
            if skipped > 0:
                st.caption(f"Not shown (fewer than {MIN_CLOSED} closed requests): {skipped}")
            st.caption("Median is usually smaller: a few very slow requests pull the average up.")


with tab5:  # 3D scatter plot
    points = df[df["latitude"].between(-90, 90) & df["longitude"].between(-180, 180)]
    point_limit = st.slider("3D point limit", 500, 10000, 5000, 500)
    available = len(points)
    if available > point_limit:
        points = points.sample(point_limit, random_state=42)
    st.caption(f"Showing {len(points):,} of {available:,} valid points.")
    points = points.copy()
    points["plot_time"] = pd.to_datetime(points["created_date"], format="mixed")
    fig = px.scatter_3d(points, x="longitude", y="latitude", z="plot_time", color="borough",
                        color_discrete_map=BOROUGH_COLORS, hover_name="complaint_type",
                        height=650, labels={"plot_time": "Created time", "borough": "Borough"})
    fig.update_traces(marker={"size": 2})
    st.plotly_chart(fig)
    st.caption("Drag to rotate. Each dot is one request: the floor is the map, height is the creation time.")


with st.expander("Status counts and coordinate coverage"):
    status_counts = df["status"].fillna("Unspecified").value_counts().reset_index()
    status_counts.columns = ["Status", "Requests"]
    st.dataframe(status_counts, hide_index=True)
    good_coordinates = df["latitude"].between(-90, 90) & df["longitude"].between(-180, 180)
    st.write(f"Valid coordinates: {good_coordinates.sum():,} / {total:,}")
    st.write(f"Coordinate coverage: {good_coordinates.mean() * 100:.1f}%")


with tab6:  # Raw data
    columns = ["unique_key", "created_date", "complaint_type", "borough", "status"]
    search = st.text_input("Search request ID")
    shown = df
    if search:
        shown = df[df["unique_key"].str.contains(search, regex=False, na=False)]
    st.caption(f"{len(shown):,} matching rows. The table shows up to 1,000.")
    st.dataframe(shown[columns].head(1000), hide_index=True)
    csv = shown[columns].to_csv(index=False)
    st.download_button("Download as CSV", csv, "filtered_requests.csv", "text/csv")
