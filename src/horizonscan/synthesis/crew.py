"""CrewAI agents for the two ToT roles, with every LLM call routed through llm.py.

CrewAI gives each role its own agent (role, goal, backstory) and task. HorizonLLM is
a CrewAI BaseLLM that forwards the agent's messages to LLM.call(), so call counts,
tokens, budgets, traces and replay recordings cover the CrewAI agents too. Agents get
no tools, so one task is exactly one LLM call; the controller records branch state in
the MCP server on their behalf (see the design note in controller.py).
"""
from __future__ import annotations

import os
from typing import Any

os.environ.setdefault("CREWAI_TELEMETRY_OPT_OUT", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")

from crewai import Agent, BaseLLM, Crew, Process, Task  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from ..llm import LLM, get_llm  # noqa: E402


class HorizonLLM(BaseLLM):
    """CrewAI LLM adapter: one CrewAI call is one LLM.call()."""

    role_name: str = "thought_generator"
    run_id: str | None = None
    stage: str | None = None
    step: str = "crew"
    schema_model: Any = None
    llm_ref: Any = None
    last_result: Any = None

    def call(self, messages, tools=None, callbacks=None, available_functions=None, from_task=None,
             from_agent=None, response_model=None, **kwargs) -> str:
        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        convo = [{"role": m["role"], "content": m["content"]} for m in messages if m["role"] != "system"]
        llm: LLM = self.llm_ref or get_llm()
        res = llm.call(self.role_name, convo, system=system or None, schema=self.schema_model,
                       run_id=self.run_id, stage=self.stage, step=self.step)
        self.last_result = res
        return res.text

    def supports_function_calling(self) -> bool:
        return False

    def supports_stop_words(self) -> bool:
        return False

    def get_context_window_size(self) -> int:
        return 1_000_000


ROLES = {
    "thought_generator": dict(
        role="Thought Generator",
        goal="Organise retrieved evidence into accurate, well-grouped, fully cited research digest branches.",
        backstory="You write horizon-scanning digests for researchers. You never state anything that the "
                  "cited chunk does not say, and you would rather report 'no supported finding' than guess.",
    ),
    "critic": dict(
        role="Critic",
        goal="Score each branch on the rubric and check every claim against its cited chunk.",
        backstory="You are a strict reviewer. You verify each claim against the exact text of its cited "
                  "chunk and mark anything the chunk does not say as unsupported or contradicted.",
    ),
}


def run_task(role: str, description: str, payload: str, schema: type[BaseModel], *, run_id: str | None,
             stage: str | None, step: str, llm: LLM | None = None) -> BaseModel:
    """Run one CrewAI task for a role and return the schema-validated output."""
    adapter = HorizonLLM(model=role, role_name=role, run_id=run_id, stage=stage, step=step,
                         schema_model=schema, llm_ref=llm)
    agent = Agent(llm=adapter, allow_delegation=False, verbose=False, max_iter=1, **ROLES[role])
    task = Task(description=description + "\n\n{payload}", expected_output="One JSON object that matches the schema.",
                agent=agent)
    Crew(agents=[agent], tasks=[task], process=Process.sequential, verbose=False).kickoff(
        inputs={"payload": payload})
    if adapter.last_result is None or adapter.last_result.parsed is None:
        from ..llm import SchemaError

        raise SchemaError(role, "no output")
    return adapter.last_result.parsed
