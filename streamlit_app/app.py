import os

import streamlit as st

st.set_page_config(page_title="Auris Admin", page_icon="🎧", layout="wide")

DEFAULT_BACKEND = os.environ.get("BACKEND_URL", "http://localhost:8000")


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
                st.session_state["admin_key"] = key
                st.session_state["backend_url"] = st.session_state.get("backend_url", DEFAULT_BACKEND)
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
        "- **FAQ Manager** — upload, edit, and delete FAQs (indexed in Moss)\n"
        "- **Outbound Call** — trigger a test call via Twilio\n"
        "- **Chat** — text-only chat with the agent (bypasses STT/TTS)\n"
    )


if __name__ == "__main__" or True:
    main()
