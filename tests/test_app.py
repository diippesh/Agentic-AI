import uuid
from unittest.mock import patch

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command

from src import config, db, rag
from src.tools import calculator, purchase_stock


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "FAISS_DIR", tmp_path / "faiss")
    monkeypatch.setattr(rag, "get_embeddings", lambda: DeterministicFakeEmbedding(size=32))
    db.init_db()


@pytest.mark.parametrize(
    "expression, expected", [("2 + 2", "4"), ("math.sqrt(16)", "4.0"), ("25 * 48", "1200")]
)
def test_calculator(expression, expected):
    assert calculator.invoke(expression) == expected


@pytest.mark.parametrize(
    "expression", ["__import__('os').system('ls')", "().__class__", "open('.env')"]
)
def test_calculator_blocks_code_execution(expression):
    assert calculator.invoke(expression).startswith("Calculation error")


def test_password_auth():
    db.create_user("deepesh", "correct-password")
    assert db.verify_user("deepesh", "correct-password") == "deepesh"
    assert db.verify_user("deepesh", "wrong-password") is None
    with pytest.raises(ValueError):
        db.create_user("deepesh", "another-password")


def test_chats_are_private_to_their_owner():
    mine = db.create_thread("alice")
    theirs = db.create_thread("bob")
    assert [t for t, _ in db.list_threads("alice")] == [mine]
    assert [t for t, _ in db.list_threads("bob")] == [theirs]


def test_rename_and_delete_are_scoped_to_the_owner():
    mine = db.create_thread("alice")

    assert db.rename_thread(mine, "bob", "hijacked") is False
    assert db.rename_thread(mine, "alice", "  My   trip   plans  ") is True
    assert [t for _, t in db.list_threads("alice")] == ["My trip plans"]

    assert db.delete_thread(mine, "bob") is False
    assert [t for t, _ in db.list_threads("alice")] == [mine]
    assert db.delete_thread(mine, "alice") is True
    assert db.list_threads("alice") == []


def test_pdfs_are_isolated_per_chat():
    from langchain_core.documents import Document

    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    with patch.object(rag, "PyPDFLoader") as loader:
        loader.return_value.load.return_value = [Document("alpha secret", metadata={"page": 1})]
        rag.ingest_pdf("x.pdf", "a.pdf", a)

    found = rag.rag_tool.invoke({"query": "alpha"}, {"configurable": {"thread_id": a}})
    assert "alpha secret" in found and "[a.pdf, page 2]" in found
    missing = rag.rag_tool.invoke({"query": "alpha"}, {"configurable": {"thread_id": b}})
    assert "No PDF has been uploaded" in missing


def test_delete_index_removes_a_conversations_pdfs():
    from langchain_core.documents import Document

    thread_id = str(uuid.uuid4())
    with patch.object(rag, "PyPDFLoader") as loader:
        loader.return_value.load.return_value = [Document("alpha secret", metadata={"page": 1})]
        rag.ingest_pdf("x.pdf", "a.pdf", thread_id)

    assert rag.index_path(thread_id).exists()
    rag.delete_index(thread_id)
    assert not rag.index_path(thread_id).exists()
    rag.delete_index(thread_id)  # safe to call again on an already-deleted index


def test_index_path_rejects_path_traversal():
    with pytest.raises(ValueError):
        rag.index_path("../../etc")


@pytest.mark.parametrize("decision, status", [("yes", "success"), ("no", "cancelled")])
def test_purchase_waits_for_approval(decision, status):
    def propose(state):
        call = {"name": "purchase_stock", "args": {"symbol": "AAPL", "quantity": 5}, "id": "1"}
        return {"messages": [AIMessage("", tool_calls=[call])]}

    builder = StateGraph(MessagesState)
    builder.add_node("propose", propose)
    builder.add_node("tools", ToolNode([purchase_stock]))
    builder.add_edge(START, "propose")
    builder.add_edge("propose", "tools")
    graph = builder.compile(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": decision}}

    paused = graph.invoke({"messages": [HumanMessage("buy")]}, cfg)
    assert "__interrupt__" in paused
    done = graph.invoke(Command(resume=decision), cfg)
    assert status in done["messages"][-1].content


@pytest.fixture
def job_tools(tmp_path, monkeypatch):
    from src.mcp_client import get_job_tools

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    tools = {t.name: t for t in get_job_tools()}

    def call(name, user, **args):
        return tools[name].invoke(args, {"configurable": {"user": user}})

    return tools, call


def test_mcp_tools_never_expose_the_user(job_tools):
    tools, _ = job_tools
    assert set(tools) == {
        "add_application", "list_applications", "update_application", "delete_application"
    }
    for t in tools.values():
        assert "user" not in str(t.args).lower()


def test_job_tracker_over_mcp_is_private_per_user(job_tools):
    _, call = job_tools
    assert "Saved application #1" in call("add_application", "alice", company="Razorpay", role="GenAI Engineer")
    assert "Updated" in call("update_application", "alice", application_id=1, status="Interviewing")
    assert "Interviewing" in call("list_applications", "alice")
    assert "No job applications" in call("list_applications", "bob")
    assert "not found" in call("update_application", "bob", application_id=1, status="Offer")


@pytest.mark.parametrize("decision, deleted", [("yes", True), ("no", False)])
def test_delete_waits_for_approval(job_tools, decision, deleted):
    tools, call = job_tools
    call("add_application", "alice", company="Swiggy", role="Backend Engineer")

    def propose(state):
        tc = {"name": "delete_application", "args": {"application_id": 1}, "id": "1"}
        return {"messages": [AIMessage("", tool_calls=[tc])]}

    builder = StateGraph(MessagesState)
    builder.add_node("propose", propose)
    builder.add_node("tools", ToolNode([tools["delete_application"]]))
    builder.add_edge(START, "propose")
    builder.add_edge("propose", "tools")
    graph = builder.compile(checkpointer=InMemorySaver())
    cfg = {"configurable": {"thread_id": decision, "user": "alice"}}

    assert "__interrupt__" in graph.invoke({"messages": [HumanMessage("delete")]}, cfg)
    assert "Swiggy" in call("list_applications", "alice")
    graph.invoke(Command(resume=decision), cfg)
    assert ("Swiggy" not in call("list_applications", "alice")) is deleted


def test_free_users_get_five_queries():
    assert db.queries_left("recruiter") == 5
    assert all(db.use_query("recruiter") for _ in range(5))
    assert db.use_query("recruiter") is False
    assert db.queries_left("recruiter") == 0
    assert db.queries_left("someone-else") == 5


def test_deleting_a_chat_does_not_reset_the_limit():
    thread_id = db.create_thread("recruiter")
    for _ in range(5):
        db.use_query("recruiter")
    db.delete_thread(thread_id, "recruiter")
    assert db.use_query("recruiter") is False


def test_owner_is_unlimited():
    assert all(db.use_query("diippesh") for _ in range(50))
    assert db.queries_left("diippesh") is None


@pytest.mark.parametrize("pages, allowed", [(50, True), (51, False)])
def test_pdf_page_limit(pages, allowed):
    from langchain_core.documents import Document

    thread_id = str(uuid.uuid4())
    with patch.object(rag, "PyPDFLoader") as loader:
        loader.return_value.load.return_value = [
            Document(f"text {i}", metadata={"page": i}) for i in range(pages)
        ]
        if allowed:
            rag.ingest_pdf("x.pdf", "a.pdf", thread_id)
        else:
            with pytest.raises(rag.PDFTooLongError):
                rag.ingest_pdf("x.pdf", "a.pdf", thread_id)
    assert rag.index_path(thread_id).exists() is allowed
