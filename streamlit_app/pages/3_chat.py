import asyncio

import streamlit as st
import websockets
from _shared import require_session

st.set_page_config(page_title="Chat", page_icon="💬")
backend, _ = require_session()

st.title("Chat with the agent")
st.caption("Text-only — bypasses STT and TTS. Useful for testing routing and booking logic.")

if "messages" not in st.session_state:
    st.session_state["messages"] = []


def ws_url() -> str:
    return backend.replace("http://", "ws://").replace("https://", "wss://") + "/ws/chat"


async def _send_and_receive(prompt: str) -> str:
    async with websockets.connect(ws_url(), open_timeout=10) as ws:
        # Replay the conversation so the server (which is per-connection stateful)
        # has the same history we do.
        for m in st.session_state["messages"]:
            if m["role"] == "user":
                await ws.send(m["content"])
                await ws.recv()
        await ws.send(prompt)
        return await ws.recv()


for m in st.session_state["messages"]:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])

if prompt := st.chat_input("Ask a question or try to book a meeting"):
    st.session_state["messages"].append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    try:
        reply = asyncio.run(_send_and_receive(prompt))
    except Exception as e:  # noqa: BLE001
        reply = f"_(connection error: {e})_"
    st.session_state["messages"].append({"role": "assistant", "content": reply})
    with st.chat_message("assistant"):
        st.markdown(reply)

if st.button("Clear conversation"):
    st.session_state["messages"] = []
    st.rerun()
