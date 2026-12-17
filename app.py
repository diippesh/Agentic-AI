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
from src.mcp_servers.job_tracker import fetch_applications
from src.rag import PDFTooLongError, delete_index, ingest_pdf

logger = logging.getLogger(__name__)

st.set_page_config(page_title="Polymath AI", page_icon="🧭", layout="wide")

st.html(
    """<style>
    .block-container {max-width: 1000px; padding-top: 3.5rem;}
    .hero {padding: 1.6rem 1.8rem; border-radius: 20px; margin-bottom: 1.2rem;
      background: linear-gradient(120deg, #4f46e5 0%, #7c3aed 55%, #db2777 100%);
      box-shadow: 0 10px 30px rgba(124, 58, 237, .28);}
    .hero h1 {color: #fff; font-size: 1.9rem; margin: 0; padding: 0;}
    .hero p {color: rgba(255,255,255,.88); margin: .45rem 0 0;}
    .features {display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: .75rem;}
    .feature {padding: .9rem 1rem; border-radius: 14px; background: #171a2b;
      border: 1px solid #2b3050; transition: border-color .2s, transform .2s;}
    .feature:hover {border-color: #7c3aed; transform: translateY(-2px);}
    .feature b {display: block; color: #f1f5f9; margin-bottom: .2rem;}
    .feature span {color: #9aa4bf; font-size: .84rem;}
    </style>"""
)

FEATURES = [
    ("💼 Job tracker", "Save and update job applications by chatting"),
    ("📄 Chat with PDFs", "Answers with file name and page citations"),
    ("🌐 Web search", "Current information from the internet"),
    ("🌦️ Live weather", "Current conditions for any city"),
    ("📈 Stock prices", "Latest quote for any ticker"),
    ("✅ Human approval", "Asks before buying stock or deleting data"),
    ("🧮 Calculator", "Safe math evaluation"),
    ("🔐 Private chats", "Your own account and saved history"),
]


def hero(title, subtitle):
    st.html(f'<div class="hero"><h1>{title}</h1><p>{subtitle}</p></div>')


def feature_grid():
    cards = "".join(f'<div class="feature"><b>{t}</b><span>{d}</span></div>' for t, d in FEATURES)
    st.html(f'<div class="features">{cards}</div>')


def job_tracker_page(user):
    hero("💼 Job tracker", "Everything you have saved through the chat, in one place")
    rows = fetch_applications(user)
    statuses = ["Saved", "Applied", "Interviewing", "Offer", "Rejected"]
    for column, status in zip(st.columns(5), statuses, strict=True):
        column.metric(status, sum(r["status"] == status for r in rows), border=True)
    if not rows:
        st.info("No applications yet. Go to Chat and say: I applied to Razorpay for GenAI Engineer")
        return
    chosen = st.pills("Filter by status", statuses, selection_mode="multi")
    st.dataframe(
        [r for r in rows if not chosen or r["status"] in chosen],
        hide_index=True,
        width="stretch",
        column_config={
            "id": "ID", "company": "Company", "role": "Role", "status": "Status",
            "location": "Location", "link": st.column_config.LinkColumn("Link"),
            "notes": "Notes", "applied_on": "Date",
        },
    )


@st.cache_resource
def get_chatbot():
    db.init_db()
    return build_graph()


def login_page():
    st.info(f"**Log in to get your {config.FREE_QUERIES} free queries**", icon="🎁")
    hero("🧭 Polymath AI", "One agentic assistant for your job search, documents and everyday questions")
    left, right = st.columns([1.15, 1], gap="large")
    with left:
        feature_grid()
    with right:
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
        "configurable": {"thread_id": thread_id, "user": st.session_state.user},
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
        except PDFTooLongError as e:
            st.error(str(e))
            ok = False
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
    st.markdown("## 🧭 Polymath AI")
    st.caption(f"Logged in as **{user}**")
    left_now = db.queries_left(user)
    st.caption("Unlimited queries" if left_now is None else f"Free queries left: **{left_now} / {config.FREE_QUERIES}**")
    page = st.radio("Page", ["💬 Chat", "💼 Job tracker"], label_visibility="collapsed")
    st.divider()
    if st.button("New chat", type="primary", width="stretch"):
        st.session_state.thread_id = db.create_thread(user)
        st.rerun()
    st.subheader("My conversations")
    for tid, title in threads:
        open_col, menu_col = st.columns([0.82, 0.18])
        if open_col.button(title, key=f"open_{tid}", width="stretch", disabled=tid == thread_id):
            st.session_state.thread_id = tid
            st.rerun()
        with menu_col.popover("⋮", width="stretch"):
            with st.form(f"rename_{tid}", border=False):
                new_title = st.text_input(
                    "Rename", value=title, label_visibility="collapsed", max_chars=40
                )
                if st.form_submit_button("Save name", width="stretch"):
                    db.rename_thread(tid, user, new_title)
                    st.rerun()
            st.divider()
            if st.session_state.get("confirm_delete") == tid:
                st.caption("Delete this chat for good? This can't be undone.")
                cancel_col, delete_col = st.columns(2)
                if cancel_col.button("Cancel", key=f"cancel_del_{tid}", width="stretch"):
                    st.session_state.pop("confirm_delete", None)
                    st.rerun()
                if delete_col.button("Delete", key=f"confirm_del_{tid}", width="stretch"):
                    db.delete_thread(tid, user)
                    chatbot.checkpointer.delete_thread(tid)
                    delete_index(tid)
                    st.session_state.pop("confirm_delete", None)
                    st.rerun()
            else:
                if st.button("🗑️ Delete chat", key=f"del_{tid}", width="stretch"):
                    st.session_state.confirm_delete = tid
                    st.rerun()
    st.divider()
    if st.button("Log out", width="stretch"):
        st.session_state.clear()
        st.rerun()

if page == "💼 Job tracker":
    job_tracker_page(user)
    st.stop()

snapshot = chatbot.get_state({"configurable": {"thread_id": thread_id}})
messages = snapshot.values.get("messages", [])
if not messages:
    hero(f"Hi {user} 👋", "Tell me about a job you applied to, attach a PDF, or just ask something")
    feature_grid()
for message in messages:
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

remaining = db.queries_left(user)
if remaining == 0:
    st.error(f"You have used all {config.FREE_QUERIES} free queries. Thanks for trying Polymath AI!", icon="🔒")
elif remaining is not None:
    st.info(
        f"You can do only maximum {config.FREE_QUERIES} queries. **{remaining} left.** "
        "A PDF upload also counts as a query.",
        icon="🎁",
    )

submission = st.chat_input(
    "Type here",
    accept_file="multiple" if remaining is None else True,
    file_type=["pdf"],
    disabled=bool(pending) or remaining == 0,
)
if submission:
    if not db.use_query(user):
        st.error(f"You can do only maximum {config.FREE_QUERIES} queries.")
        st.stop()
    uploaded_ok = save_uploads(submission.files, thread_id)
    text = submission.text.strip()
    if submission.files:
        db.set_title_if_new(thread_id, submission.files[0].name)
    if text and uploaded_ok:
        db.set_title_if_new(thread_id, text)
        with st.chat_message("user"):
            st.markdown(text)
        run_agent({"messages": [HumanMessage(content=text)]}, thread_id)
    elif uploaded_ok:
        st.rerun()  # PDF only: refresh the remaining-queries counter
