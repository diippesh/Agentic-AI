"""Streamlit UI. Run with: streamlit run app.py"""

import hmac
import logging
import os
import tempfile

import streamlit as st
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command

from src import config, db
from src.graph import build_graph
from src.rag import ingest_pdf

logger = logging.getLogger(__name__)

st.set_page_config(page_title="Agentic Chatbot", page_icon="🤖")


@st.cache_resource
def get_chatbot():
    db.init_db()
    return build_graph()


def login_page():
    st.title("Agentic Chatbot")
    login_tab, signup_tab = st.tabs(["Log in", "Sign up"])

    with login_tab, st.form("login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Log in", type="primary"):
            user = db.verify_user(username, password)
            if user:
                st.session_state.user = user
                st.rerun()
            st.error("Wrong username or password.")

    with signup_tab, st.form("signup"):
        new_username = st.text_input("Username")
        new_password = st.text_input("Password (8+ characters)", type="password")
        code = st.text_input("Invite code", type="password") if config.SIGNUP_CODE else ""
        if st.form_submit_button("Create account"):
            if config.SIGNUP_CODE and not hmac.compare_digest(
                code.encode(), config.SIGNUP_CODE.encode()
            ):
                st.error("Wrong invite code.")
            else:
                try:
                    db.create_user(new_username, new_password)
                except ValueError as e:
                    st.error(str(e))
                else:
                    st.success("Account created. You can log in now.")


def run_agent(graph_input, thread_id):
    config_ = {
        "configurable": {"thread_id": thread_id},
        "metadata": {"thread_id": thread_id},
        "run_name": "chat_trace",
    }
    with st.chat_message("assistant"):
        status = st.status("Thinking...", expanded=False)

        def stream():
            for chunk, _ in chatbot.stream(graph_input, config=config_, stream_mode="messages"):
                if isinstance(chunk, ToolMessage):
                    status.update(label=f"🔧 Used `{chunk.name}`")
                elif isinstance(chunk, AIMessage) and chunk.text:
                    yield str(chunk.text)

        try:
            st.write_stream(stream())
        except Exception:
            logger.exception("Agent run failed for thread %s", thread_id)
            status.update(label="Failed", state="error")
            st.error("Something went wrong. Please try again. Details are in the server logs.")
            st.stop()
        status.update(state="complete")
    st.rerun()


def save_uploads(files, thread_id) -> bool:
    ok = True
    for file in files:
        if file.size > config.MAX_PDF_MB * 1024 * 1024:
            st.error(f"{file.name} is larger than {config.MAX_PDF_MB} MB.")
            ok = False
            continue
        path = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as tmp:
                tmp.write(file.getvalue())
                path = tmp.name
            with st.spinner(f"Processing {file.name}..."):
                ingest_pdf(path, file.name, thread_id)
            st.toast(f"{file.name} processed.", icon="✅")
        except Exception:
            logger.exception("PDF ingestion failed")
            st.error(f"Could not process {file.name}. Check that it is a valid, text-based PDF.")
            ok = False
        finally:
            if path and os.path.exists(path):
                os.remove(path)
    return ok


chatbot = get_chatbot()

if "user" not in st.session_state:
    login_page()
    st.stop()

user = st.session_state.user
threads = db.list_threads(user)
if not threads:
    db.create_thread(user)
    threads = db.list_threads(user)
# Only allow a thread that belongs to the logged-in user
if st.session_state.get("thread_id") not in {t for t, _ in threads}:
    st.session_state.thread_id = threads[0][0]
thread_id = st.session_state.thread_id

with st.sidebar:
    st.caption(f"Logged in as **{user}**")
    if st.button("New chat", type="primary", width="stretch"):
        st.session_state.thread_id = db.create_thread(user)
        st.rerun()
    st.subheader("My conversations")
    for tid, title in threads:
        if st.button(title, key=tid, width="stretch", disabled=tid == thread_id):
            st.session_state.thread_id = tid
            st.rerun()
    st.divider()
    if st.button("Log out", width="stretch"):
        st.session_state.clear()
        st.rerun()

st.title("Agentic Chatbot with LangGraph")

snapshot = chatbot.get_state({"configurable": {"thread_id": thread_id}})
for message in snapshot.values.get("messages", []):
    if isinstance(message, HumanMessage):
        role = "user"
    elif isinstance(message, AIMessage):
        role = "assistant"
    else:
        continue
    text = str(message.text)
    if text:
        with st.chat_message(role):
            st.markdown(text)

pending = snapshot.interrupts
if pending:
    st.warning(f"🧑 Human approval required\n\n{pending[0].value}")
    approve, reject = st.columns(2)
    decision = None
    if approve.button("✅ Approve", type="primary", width="stretch"):
        decision = "yes"
    if reject.button("❌ Reject", width="stretch"):
        decision = "no"
    if decision:
        run_agent(Command(resume=decision), thread_id)

submission = st.chat_input(
    "Type here", accept_file="multiple", file_type=["pdf"], disabled=bool(pending)
)
if submission:
    uploaded_ok = save_uploads(submission.files, thread_id)
    text = submission.text.strip()
    if submission.files:
        db.set_title_if_new(thread_id, submission.files[0].name)
    if text and uploaded_ok:
        db.set_title_if_new(thread_id, text)
        with st.chat_message("user"):
            st.markdown(text)
        run_agent({"messages": [HumanMessage(content=text)]}, thread_id)
