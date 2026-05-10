import streamlit as st
from _shared import admin_client, require_session

st.set_page_config(page_title="Outbound Call", page_icon="📞")
backend, key = require_session()

st.title("Outbound Call")
st.caption(
    "Dial a phone number — Twilio will connect the answered call to the same "
    "Pipecat pipeline used for inbound calls."
)

with st.form("call"):
    to_number = st.text_input("Phone number (E.164)", placeholder="+14155550123")
    submitted = st.form_submit_button("Place call")
    if submitted:
        if not to_number.strip():
            st.error("Phone number required")
        else:
            with admin_client(backend, key) as client:
                r = client.post("/admin/outbound", json={"to_number": to_number.strip()})
                if r.status_code == 200:
                    st.success(f"Call placed. SID: `{r.json().get('call_sid')}`")
                else:
                    st.error(f"{r.status_code}: {r.text}")
