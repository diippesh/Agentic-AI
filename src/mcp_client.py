"""Turns the tools of the job tracker MCP server into LangGraph tools."""

import asyncio
import logging
import os
import sys
from pathlib import Path

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import StructuredTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.types import interrupt

from src import config

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
NEEDS_APPROVAL = {"delete_application"}


def _client(username: str) -> MultiServerMCPClient:
    # Only pass what the server needs. In particular, no API keys.
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
    env["JOB_TRACKER_USER"] = username
    env["DATA_DIR"] = str(config.DATA_DIR.resolve())
    return MultiServerMCPClient(
        {
            "jobs": {
                "transport": "stdio",
                "command": sys.executable,
                "args": ["-m", "src.mcp_servers.job_tracker"],
                "cwd": str(ROOT),
                "env": env,
            }
        }
    )


def _run(coroutine):
    # On Windows only the Proactor event loop can start subprocesses
    factory = asyncio.ProactorEventLoop if sys.platform == "win32" else None
    with asyncio.Runner(loop_factory=factory) as runner:
        return runner.run(coroutine)


def _as_text(result) -> str:
    if isinstance(result, list):
        return "\n".join(
            b.get("text", "") if isinstance(b, dict) else str(b) for b in result
        )
    return str(result)


async def _call(name: str, args: dict, username: str) -> str:
    async with _client(username).session("jobs") as session:
        tools = {t.name: t for t in await load_mcp_tools(session)}
        return _as_text(await tools[name].ainvoke(args))


def _wrap(name: str, description: str, schema) -> StructuredTool:
    def call(config: RunnableConfig, **kwargs) -> str:
        username = config["configurable"]["user"]
        if name in NEEDS_APPROVAL:
            decision = interrupt(
                f"Approve permanently deleting job application #{kwargs.get('application_id')}?"
            )
            if decision != "yes":
                return "The user declined. Nothing was deleted."
        args = {k: v for k, v in kwargs.items() if v is not None}
        try:
            return _run(_call(name, args, username))
        except Exception:
            logger.exception("MCP tool %s failed", name)
            return "The job tracker is unavailable right now."

    return StructuredTool.from_function(
        func=call, name=name, description=description, args_schema=schema, infer_schema=False
    )


def get_job_tools() -> list[StructuredTool]:
    """Discover the tools from the MCP server. Called once, when the graph is built."""
    discovered = _run(_client("discovery").get_tools())
    return [_wrap(t.name, t.description, t.args_schema) for t in discovered]
