import streamlit as st
from _shared import admin_client, require_session

st.set_page_config(page_title="Outbound Call", page_icon="📞")
backend, key = require_session()

st.title("Outbound Call")
st.caption(
    "Dial a phone number — the selected provider will connect the answered call "
    "to the same Pipecat pipeline used for inbound calls."
)

PROVIDERS = ["telnyx", "twilio"]

with st.form("call"):
    provider = st.radio(
        "Provider",
        PROVIDERS,
        index=0,
        format_func=str.capitalize,
        horizontal=True,
    )
    to_number = st.text_input("Phone number (E.164)", placeholder="+14155550123")
    submitted = st.form_submit_button("Place call")
    if submitted:
        if not to_number.strip():
            st.error("Phone number required")
        else:
            with admin_client(backend, key) as client:
                r = client.post(
                    "/admin/outbound",
                    json={"to_number": to_number.strip(), "provider": provider},
                )
                if r.status_code == 200:
                    body = r.json()
                    st.success(
                        f"Call placed via {body.get('provider', provider)}. "
                        f"SID: `{body.get('call_sid')}`"
                    )
                else:
                    st.error(f"{r.status_code}: {r.text}")
