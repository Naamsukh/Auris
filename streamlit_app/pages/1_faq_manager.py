import httpx
import streamlit as st
from _shared import admin_client, require_session

st.set_page_config(page_title="FAQ Manager", page_icon="📚", layout="wide")
backend, key = require_session()

st.title("FAQ Manager")
st.caption("FAQs are persisted to the database AND indexed in Moss for retrieval during calls.")

with admin_client(backend, key) as client:
    if st.button("🔄 Sync from Moss", help="Import FAQs that exist in Moss but not in the local DB"):
        try:
            sr = client.post("/faqs/sync-from-moss")
        except httpx.RequestError as e:
            st.error(f"Backend unreachable: {e.__class__.__name__}.")
        else:
            if sr.status_code == 200:
                data = sr.json()
                st.success(
                    f"Imported {data['imported']} · skipped {data['skipped']} "
                    f"(Moss has {data['total_in_moss']})"
                )
                st.rerun()
            else:
                st.error(f"{sr.status_code}: {sr.text}")

    with st.expander("➕ Add a new FAQ", expanded=False):
        with st.form("create"):
            q = st.text_input("Question")
            a = st.text_area("Answer", height=120)
            submitted = st.form_submit_button("Create")
            if submitted:
                if not q.strip() or not a.strip():
                    st.error("Both fields required")
                else:
                    r = client.post("/faqs", json={"question": q, "answer": a})
                    if r.status_code == 201:
                        st.success("Created and indexed")
                        st.rerun()
                    else:
                        st.error(f"{r.status_code}: {r.text}")

    try:
        r = client.get("/faqs")
    except httpx.RequestError as e:
        st.error(f"Backend unreachable at {backend}: {e.__class__.__name__}.")
        if st.button("Retry"):
            st.rerun()
        st.stop()
    if r.status_code != 200:
        st.error(f"Failed to load FAQs: {r.status_code} {r.text}")
        st.stop()
    faqs = r.json()

    st.subheader(f"{len(faqs)} FAQ(s)")
    for faq in faqs:
        with st.expander(faq["question"]):
            with st.form(f"edit-{faq['id']}"):
                new_q = st.text_input("Question", value=faq["question"], key=f"q-{faq['id']}")
                new_a = st.text_area(
                    "Answer", value=faq["answer"], height=120, key=f"a-{faq['id']}"
                )
                st.caption(
                    f"Moss doc: `{faq.get('moss_doc_id') or '(none)'}`  ·  "
                    f"Updated: {faq['updated_at']}"
                )
                col1, col2 = st.columns([1, 1])
                save = col1.form_submit_button("Save")
                delete = col2.form_submit_button("Delete", type="secondary")

                if save:
                    rr = client.put(
                        f"/faqs/{faq['id']}", json={"question": new_q, "answer": new_a}
                    )
                    if rr.status_code == 200:
                        st.success("Updated")
                        st.rerun()
                    else:
                        st.error(f"{rr.status_code}: {rr.text}")

                if delete:
                    rr = client.delete(f"/faqs/{faq['id']}")
                    if rr.status_code == 204:
                        st.success("Deleted")
                        st.rerun()
                    else:
                        st.error(f"{rr.status_code}: {rr.text}")
