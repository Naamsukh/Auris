import json
from datetime import datetime

import httpx
import streamlit as st
from _shared import require_session

st.set_page_config(page_title="Chat", page_icon="💬", layout="wide")
backend, _ = require_session()

st.title("Chat with the agent")
st.caption(
    "Text-only chat with persistent sessions. Mirrors the voice agent: "
    "pgvector-retrieved FAQs + submit_booking tool, with the last few turns of context."
)


def _client() -> httpx.Client:
    return httpx.Client(base_url=backend, timeout=60.0)


def _fetch_sessions() -> list[dict]:
    with _client() as c:
        r = c.get("/chat/sessions", params={"limit": 50})
    if r.status_code != 200:
        st.error(f"Failed to load sessions: {r.status_code} {r.text}")
        return []
    return r.json()


def _create_session() -> dict | None:
    with _client() as c:
        r = c.post("/chat/sessions")
    if r.status_code != 200:
        st.error(f"Failed to create session: {r.status_code} {r.text}")
        return None
    return r.json()


def _load_session(session_id: int) -> dict | None:
    with _client() as c:
        r = c.get(f"/chat/sessions/{session_id}")
    if r.status_code != 200:
        st.error(f"Failed to load session: {r.status_code} {r.text}")
        return None
    return r.json()


def _post_message(session_id: int, content: str) -> dict | None:
    with _client() as c:
        r = c.post(
            f"/chat/sessions/{session_id}/messages",
            json={"content": content},
        )
    if r.status_code != 200:
        st.error(f"Failed to send message: {r.status_code} {r.text}")
        return None
    return r.json()


def _close_session(session_id: int) -> dict | None:
    with _client() as c:
        r = c.post(f"/chat/sessions/{session_id}/close")
    if r.status_code != 200:
        st.error(f"Failed to close session: {r.status_code} {r.text}")
        return None
    return r.json()


def _fmt_ts(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.strftime("%b %d, %H:%M")
    except (ValueError, AttributeError):
        return iso


def _select_session(session_id: int) -> None:
    detail = _load_session(session_id)
    if detail is None:
        return
    st.session_state["current_session"] = detail["session"]
    st.session_state["messages"] = detail["messages"]


def _start_new_chat() -> None:
    session = _create_session()
    if session is None:
        return
    st.session_state["current_session"] = session
    st.session_state["messages"] = []
    st.session_state["sessions"] = _fetch_sessions()


# ---- state init -------------------------------------------------------------

if "sessions" not in st.session_state:
    st.session_state["sessions"] = _fetch_sessions()
if "current_session" not in st.session_state:
    st.session_state["current_session"] = None
if "messages" not in st.session_state:
    st.session_state["messages"] = []

# ---- sidebar ---------------------------------------------------------------

with st.sidebar:
    st.header("Chats")
    if st.button("➕ New chat", use_container_width=True):
        _start_new_chat()
        st.rerun()
    if st.button("🔄 Refresh", use_container_width=True):
        st.session_state["sessions"] = _fetch_sessions()
        st.rerun()

    st.divider()
    current = st.session_state.get("current_session") or {}
    current_id = current.get("id")
    for s in st.session_state["sessions"]:
        title = s.get("title") or f"Session #{s['id']}"
        suffix = " · ended" if s.get("closed_at") else ""
        label = f"{title}{suffix}\n\n_{_fmt_ts(s['created_at'])} · {s['message_count']} msgs_"
        if s["id"] == current_id:
            st.markdown(f"**▸ {label}**")
        else:
            if st.button(label, key=f"sess-{s['id']}", use_container_width=True):
                _select_session(s["id"])
                st.rerun()

# ---- main area -------------------------------------------------------------

current = st.session_state.get("current_session")

if current is None:
    st.info("Start a new chat from the sidebar.")
    st.stop()

is_closed = current.get("closed_at") is not None

col1, col2 = st.columns([4, 1])
with col1:
    st.subheader(current.get("title") or f"Session #{current['id']}")
    st.caption(f"Started {_fmt_ts(current['created_at'])}{' · ended' if is_closed else ''}")
with col2:
    if not is_closed and st.button("End chat", use_container_width=True):
        updated = _close_session(current["id"])
        if updated is not None:
            st.session_state["current_session"] = updated
            st.session_state["sessions"] = _fetch_sessions()
        st.rerun()

# Render messages.
for m in st.session_state["messages"]:
    role = m["role"] if m["role"] in ("user", "assistant") else "assistant"
    with st.chat_message(role):
        st.markdown(m["content"] or "_(empty)_")
        bits = []
        if m.get("latency_ms") is not None:
            bits.append(f"⏱ {m['latency_ms'] / 1000:.2f}s")
        if bits:
            st.caption(" · ".join(bits))
        if m.get("tool_call"):
            tool_name = (
                m["tool_call"]["tool_calls"][0]["function"]["name"]
                if m["tool_call"].get("tool_calls")
                else "tool"
            )
            with st.expander(f"🛠 {tool_name}"):
                try:
                    args = json.loads(
                        m["tool_call"]["tool_calls"][0]["function"]["arguments"]
                    )
                except (KeyError, IndexError, json.JSONDecodeError):
                    args = m["tool_call"]
                st.markdown("**Arguments**")
                st.json(args)
                if m.get("tool_result"):
                    st.markdown("**Result**")
                    st.json(m["tool_result"].get("result", m["tool_result"]))

if is_closed:
    st.info("This session has ended. Start a new chat to continue.")
else:
    prompt = st.chat_input("Ask a question or try to book a meeting")
    if prompt:
        # Optimistically show the user message.
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.spinner("Thinking…"):
            turn = _post_message(current["id"], prompt)
        if turn is not None:
            st.session_state["messages"].append(turn["user_message"])
            st.session_state["messages"].append(turn["assistant_message"])
            # Update sidebar (title may have been set on first turn).
            st.session_state["sessions"] = _fetch_sessions()
            # Refresh current session metadata.
            for s in st.session_state["sessions"]:
                if s["id"] == current["id"]:
                    st.session_state["current_session"] = {
                        "id": s["id"],
                        "title": s["title"],
                        "created_at": s["created_at"],
                        "closed_at": s["closed_at"],
                    }
                    break
            st.rerun()
