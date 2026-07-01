import os

import httpx
import streamlit as st

st.set_page_config(page_title="Auris Admin", page_icon="🎧", layout="wide")

DEFAULT_BACKEND = os.environ.get("BACKEND_URL", "http://localhost:8000")


def _verify_admin_key(backend_url: str, key: str) -> tuple[bool, str]:
    try:
        resp = httpx.get(
            f"{backend_url.rstrip('/')}/admin/auth/verify",
            headers={"X-Admin-Key": key},
            timeout=10.0,
        )
    except httpx.HTTPError as e:
        return False, f"Could not reach backend at {backend_url}: {e}"
    if resp.status_code == 200:
        return True, ""
    if resp.status_code == 401:
        return False, "Invalid admin key"
    return False, f"Unexpected response from backend ({resp.status_code})"


def login_gate() -> bool:
    if st.session_state.get("admin_key"):
        return True

    st.title("Auris Admin")
    st.caption("Enter the admin key to manage FAQs, run test calls, and chat with the agent.")
    with st.form("login"):
        key = st.text_input("Admin key", type="password")
        submitted = st.form_submit_button("Sign in")
        if submitted:
            if not key:
                st.error("Admin key required")
            else:
                backend_url = st.session_state.get("backend_url", DEFAULT_BACKEND)
                ok, err = _verify_admin_key(backend_url, key)
                if not ok:
                    st.error(err)
                else:
                    st.session_state["admin_key"] = key
                    st.session_state["backend_url"] = backend_url
                    st.rerun()
    return False


def main() -> None:
    st.sidebar.title("Auris")
    st.sidebar.caption("Finance voice agent — admin")

    if not login_gate():
        return

    st.session_state["backend_url"] = st.sidebar.text_input(
        "Backend URL",
        value=st.session_state.get("backend_url", DEFAULT_BACKEND),
    )

    if st.sidebar.button("Sign out"):
        st.session_state.pop("admin_key", None)
        st.rerun()

    st.title("Welcome")
    st.markdown(
        "- **FAQ Manager** — upload, edit, and delete FAQs (embedded into pgvector)\n"
        "- **Outbound Call** — trigger a test call via Twilio\n"
        "- **Chat** — text-only chat with the agent (bypasses STT/TTS)\n"
        "- **Bookings** — view appointments captured during calls\n"
    )


if __name__ == "__main__" or True:
    main()
