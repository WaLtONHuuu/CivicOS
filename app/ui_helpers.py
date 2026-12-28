from datetime import date

import pandas as pd
import streamlit as st

import db


def show_data_info():
    try:
        info = db.get_data_info()
    except (FileNotFoundError, pd.errors.DatabaseError) as error:
        st.error(str(error))
        st.stop()
    if info["total"] == 0:
        st.info("The database is empty. Import a CSV first.")
        st.stop()
    st.caption(
        f"Available records: {info['first_record']} to {info['last_record']} (New York local time)."
    )
    st.caption("Counts describe imported records. Date coverage alone does not confirm complete days.")
    with st.expander("About the data"):
        st.write(f"Requests: {int(info['total']):,}")
        st.write(f"Valid coordinates: {int(info['geocoded']):,}")
        st.write(f"Missing or invalid coordinates: {int(info['total'] - info['geocoded']):,}")
    return info


def date_controls(info):
    first = date.fromisoformat(info["first_record"][:10])
    last = date.fromisoformat(info["last_record"][:10])
    # 默认只读最新一天，换成年库以后也不会一打开就加载全年明细。
    dates = st.sidebar.date_input(
        "Date range", value=(last, last), min_value=first, max_value=last, format="YYYY-MM-DD"
    )
    if len(dates) != 2:
        st.info("Choose both a start date and an end date.")
        st.stop()
    start, end = dates
    if start > end:
        st.warning("Start date must be on or before end date.")
        st.stop()
    return start, end
