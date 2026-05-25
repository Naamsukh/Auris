import httpx
import streamlit as st
from _shared import admin_client, require_session

st.set_page_config(page_title="Bookings", page_icon="📅", layout="wide")
backend, key = require_session()

st.title("Bookings")
st.caption("Appointments captured by the booking agent during calls.")


def _fetch_bookings() -> list[dict] | None:
    with admin_client(backend, key) as client:
        try:
            r = client.get("/bookings")
        except httpx.RequestError as e:
            st.error(f"Backend unreachable at {backend}: {e.__class__.__name__}.")
            return None
    if r.status_code != 200:
        st.error(f"Failed to load bookings: {r.status_code} {r.text}")
        return None
    return r.json()


if st.button("🔄 Refresh"):
    st.session_state["bookings"] = _fetch_bookings()

if "bookings" not in st.session_state:
    st.session_state["bookings"] = _fetch_bookings()

bookings = st.session_state.get("bookings")
if bookings is None:
    st.stop()

st.subheader(f"{len(bookings)} booking(s)")

if not bookings:
    st.info("No bookings yet.")
else:
    st.dataframe(
        bookings,
        use_container_width=True,
        hide_index=True,
        column_order=(
            "id",
            "caller_name",
            "caller_phone",
            "requested_dt",
            "reason",
            "call_sid",
            "caller_context",
            "created_at",
        ),
    )
