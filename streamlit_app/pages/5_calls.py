import httpx
import streamlit as st
from _shared import admin_client, require_session

st.set_page_config(page_title="Calls", page_icon="📞", layout="wide")
backend, key = require_session()

st.title("Calls")
st.caption("Every inbound and outbound call, with the captured caller context.")


def _fetch_calls() -> list[dict] | None:
    with admin_client(backend, key) as client:
        try:
            r = client.get("/calls")
        except httpx.RequestError as e:
            st.error(f"Backend unreachable at {backend}: {e.__class__.__name__}.")
            return None
    if r.status_code != 200:
        st.error(f"Failed to load calls: {r.status_code} {r.text}")
        return None
    return r.json()


if st.button("🔄 Refresh"):
    st.session_state["calls"] = _fetch_calls()

if "calls" not in st.session_state:
    st.session_state["calls"] = _fetch_calls()

calls = st.session_state.get("calls")
if calls is None:
    st.stop()

st.subheader(f"{len(calls)} call(s)")

if not calls:
    st.info("No calls yet.")
else:
    st.dataframe(
        calls,
        use_container_width=True,
        hide_index=True,
        column_order=(
            "id",
            "started_at",
            "direction",
            "provider",
            "phone_number",
            "booking_count",
            "caller_context",
            "call_sid",
            "ended_at",
        ),
    )
