import httpx
import streamlit as st


def require_session() -> tuple[str, str]:
    if not st.session_state.get("admin_key"):
        st.warning("Please sign in from the home page.")
        st.stop()
    return st.session_state["backend_url"], st.session_state["admin_key"]


def admin_client(backend: str, key: str) -> httpx.Client:
    return httpx.Client(base_url=backend, headers={"X-Admin-Key": key}, timeout=30.0)
