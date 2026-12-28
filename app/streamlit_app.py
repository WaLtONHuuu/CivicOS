import streamlit as st

from ui_helpers import show_data_info


st.title("CivicOS")
st.write("A city service analytics platform built on NYC 311 open data.")
st.info("Choose Dashboard in the sidebar to see request statistics, or Explorer to view them on the map.")
