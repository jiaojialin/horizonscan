"""Branch-state MCP server backed by SQLite.

Exposes create_node, record_score, prune_node and get_active_beam, so both ToT agents
read and write the same tree. The controller starts one server per run over stdio:

    python -m horizonscan.synthesis.mcp_server --db data/horizonscan.sqlite

BranchClient is the synchronous client the controller uses. LocalBranches has the
same interface without a subprocess, for unit tests.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import threading
from concurrent.futures import Future
from typing import Any

from ..schemas import Branch
from ..storage import Storage


# ---------------------------------------------------------------- tree operations


class BranchOps:
    """The four tree operations on SQLite. Shared by the server and LocalBranches."""

    def __init__(self, storage: Storage):
        self.storage = storage

    def create_node(self, run_id: str, depth: int, content: dict, parent_id: str | None = None) -> dict:
        node = Branch(run_id=run_id, depth=depth, content=content, parent_id=parent_id)
        self.storage.put(node)
        return {"node_id": node.node_id}

    def record_score(self, node_id: str, scores: dict, total_score: float, citation_density: float = 0.0) -> dict:
        node = self.storage.get(Branch, node_id)
        if node is None:
            raise KeyError(f"no node {node_id}")
        node.scores = {k: float(v) for k, v in scores.items()}
        node.total_score = float(total_score)
        node.citation_density = float(citation_density)
        self.storage.put(node)
        return {"node_id": node_id, "total_score": node.total_score}

    def prune_node(self, node_id: str, reason: str) -> dict:
        node = self.storage.get(Branch, node_id)
        if node is None:
            raise KeyError(f"no node {node_id}")
        node.status = "pruned"
        node.prune_reason = reason[:500]
        self.storage.put(node)
        return {"node_id": node_id, "status": "pruned"}

    def get_active_beam(self, run_id: str, depth: int | None = None) -> list[dict]:
        nodes = [n for n in self.storage.find(Branch, run_id=run_id, status="active")
                 if depth is None or n.depth == depth]
        nodes.sort(key=lambda n: (-(n.total_score or 0), n.created_at))
        return [n.model_dump(mode="json") for n in nodes]

    # Not an MCP tool: used by the controller for backtracking and the final pick.
    def all_nodes(self, run_id: str) -> list[Branch]:
        return self.storage.find(Branch, run_id=run_id)

    def revive(self, node_id: str) -> None:
        node = self.storage.get(Branch, node_id)
        if node:
            node.status = "active"
            node.prune_reason = (node.prune_reason or "") + " (revived by backtrack)"
            self.storage.put(node)

    def select(self, node_id: str) -> None:
        node = self.storage.get(Branch, node_id)
        if node:
            node.status = "selected"
            self.storage.put(node)


# ---------------------------------------------------------------- the server


def build_server(storage: Storage):
    from mcp.server.fastmcp import FastMCP

    ops = BranchOps(storage)
    mcp = FastMCP("horizonscan-branches")

    @mcp.tool()
    def create_node(run_id: str, depth: int, content_json: str, parent_id: str | None = None) -> str:
        """Create a ToT branch node. content_json is the node's outline, mapping or draft as JSON."""
        return json.dumps(ops.create_node(run_id, depth, json.loads(content_json), parent_id))

    @mcp.tool()
    def record_score(node_id: str, scores_json: str, total_score: float, citation_density: float = 0.0) -> str:
        """Record the Critic's criterion scores and the weighted total for a node."""
        return json.dumps(ops.record_score(node_id, json.loads(scores_json), total_score, citation_density))

    @mcp.tool()
    def prune_node(node_id: str, reason: str) -> str:
        """Prune a branch, with the reason."""
        return json.dumps(ops.prune_node(node_id, reason))

    @mcp.tool()
    def get_active_beam(run_id: str, depth: int | None = None) -> str:
        """Active nodes for a run (optionally one depth), best score first."""
        return json.dumps(ops.get_active_beam(run_id, depth))

    return mcp


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    args = parser.parse_args()
    build_server(Storage(args.db)).run("stdio")


# ---------------------------------------------------------------- clients


class LocalBranches(BranchOps):
    """Same interface as BranchClient, in process (tests and replay)."""

    def close(self) -> None:
        pass


class BranchClient(BranchOps):
    """Synchronous MCP client: the four tools go over stdio to the per-run server.

    Reads for backtracking and the final pick use the shared SQLite file directly.
    """

    def __init__(self, storage: Storage):
        super().__init__(storage)
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._session = None
        self._stack = None
        self._call(self._open())

    def _call(self, coro) -> Any:
        fut: Future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return fut.result(timeout=120)

    async def _open(self) -> None:
        from contextlib import AsyncExitStack

        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command=sys.executable, args=["-m", "horizonscan.synthesis.mcp_server", "--db", str(self.storage.path)],
            env={**os.environ},
        )
        self._stack = AsyncExitStack()
        read, write = await self._stack.enter_async_context(stdio_client(params))
        self._session = await self._stack.enter_async_context(ClientSession(read, write))
        await self._session.initialize()

    async def _tool(self, name: str, args: dict) -> Any:
        res = await self._session.call_tool(name, args)
        if res.isError:
            raise RuntimeError(f"MCP tool {name} failed: {res.content}")
        text = "".join(getattr(c, "text", "") for c in res.content)
        return json.loads(text) if text else None

    def tools(self) -> list[str]:
        async def _list():
            return [t.name for t in (await self._session.list_tools()).tools]
        return self._call(_list())

    def create_node(self, run_id: str, depth: int, content: dict, parent_id: str | None = None) -> dict:
        args = {"run_id": run_id, "depth": depth, "content_json": json.dumps(content)}
        if parent_id:
            args["parent_id"] = parent_id
        return self._call(self._tool("create_node", args))

    def record_score(self, node_id: str, scores: dict, total_score: float, citation_density: float = 0.0) -> dict:
        return self._call(self._tool("record_score", {"node_id": node_id, "scores_json": json.dumps(scores),
                                                      "total_score": total_score,
                                                      "citation_density": citation_density}))

    def prune_node(self, node_id: str, reason: str) -> dict:
        return self._call(self._tool("prune_node", {"node_id": node_id, "reason": reason}))

    def get_active_beam(self, run_id: str, depth: int | None = None) -> list[dict]:
        args: dict[str, Any] = {"run_id": run_id}
        if depth is not None:
            args["depth"] = depth
        return self._call(self._tool("get_active_beam", args)) or []

    def close(self) -> None:
        async def _close():
            if self._stack:
                await self._stack.aclose()
        try:
            self._call(_close())
        except Exception:  # noqa: BLE001 - closing a finished server
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)


if __name__ == "__main__":
    main()
