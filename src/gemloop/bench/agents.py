"""Agents for the benchmark.

* ScriptedAgent: deterministic policy over the same tools (apply the best verified
  candidate). It measures how far the structured feedback alone carries a curation.
* LLMAgent: a tool-calling LLM driving the MCP server, in three ablation conditions:
    raw       low-level tools + a bare pass/fail list of check ids, unverified edits
    feedback  structured issues with evidence + verify/apply (no fix proposals)
    full      feedback + propose_fixes
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from fastmcp import Client

from ..fixes import FixEngine
from ..server import GemloopServer
from ..workspace import Workspace

MODEL_ID = "model"


@dataclass
class AgentRun:
    edits: int = 0
    steps: list = field(default_factory=list)
    messages: list = field(default_factory=list)
    tool_calls: int = 0
    tool_errors: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    turns: int = 0
    finished: bool = False
    summary: str = ""
    seconds: float = 0.0

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.__dict__, indent=1, default=str))


class Agent(ABC):
    name: str

    @abstractmethod
    def run(self, ws: Workspace, reference: str, ignore: set[str]) -> AgentRun: ...

    model_id: str = MODEL_ID

    def count_edits(self, ws: Workspace) -> int:
        return sum(bool(r.patches) for r in ws.session(self.model_id).revisions[1:])


class ScriptedAgent(Agent):
    name = "scripted"

    def __init__(self, max_edits: int = 5, model_id: str = MODEL_ID):
        self.max_edits = max_edits
        self.model_id = model_id

    def run(self, ws, reference, ignore):
        t0, out, tried = time.time(), AgentRun(), set()
        engine = FixEngine(ws)
        while out.edits < self.max_edits:
            todo = [i for i in ws.report(self.model_id).issues if i.id not in ignore and i.id not in tried]
            if not todo:
                break
            issue = todo[0]
            tried.add(issue.id)
            good = [
                c
                for c in engine.propose(self.model_id, issue, 3)
                if c.verification.verdict == "improves" and issue.id in c.verification.resolved
            ]
            if not good:
                out.steps.append({"issue": issue.id, "action": "no improving candidate"})
                continue
            rev, ver = ws.apply(self.model_id, good[0].patches, good[0].rationale)
            if rev is not None:
                out.edits += 1
                out.steps.append({"issue": issue.id, "action": good[0].rationale, "resolved": ver.resolved})
                tried &= ws.report(self.model_id).ids
        out.seconds = time.time() - t0
        return out


# ---------------------------------------------------------------------------- LLM backends


class ChatBackend(ABC):
    def __init__(self, model: str, base_url: str, temperature: float = 0.0):
        self.model, self.base_url, self.temperature = model, base_url.rstrip("/"), temperature

    @abstractmethod
    async def chat(self, http: httpx.AsyncClient, messages: list, tools: list) -> tuple[dict, int, int]:
        """Return (assistant message, prompt tokens, completion tokens)."""

    @staticmethod
    def tool_calls(message: dict) -> list[tuple[str, str, dict]]:
        out = []
        for n, tc in enumerate(message.get("tool_calls") or []):
            fn = tc.get("function", {})
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args or "{}")
                except json.JSONDecodeError:
                    args = {"_unparseable": args}
            out.append((tc.get("id", f"call_{n}"), fn.get("name", ""), args))
        return out

    @abstractmethod
    def tool_message(self, call_id: str, name: str, content: str) -> dict: ...


class OllamaBackend(ChatBackend):
    """Ollama's native /api/chat with thinking disabled (fast, deterministic tool calls)."""

    def __init__(self, model: str, base_url: str = "http://localhost:11434", temperature: float = 0.0, num_ctx: int = 16384):
        super().__init__(model, base_url, temperature)
        self.num_ctx = num_ctx

    async def chat(self, http, messages, tools):
        payload = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "stream": False,
            "think": False,
            "options": {"temperature": self.temperature, "num_ctx": self.num_ctx},
        }
        r = await http.post(f"{self.base_url}/api/chat", json=payload)
        r.raise_for_status()
        data = r.json()
        return data["message"], data.get("prompt_eval_count", 0), data.get("eval_count", 0)

    def tool_message(self, call_id, name, content):
        return {"role": "tool", "content": content, "tool_name": name}


class OpenAIBackend(ChatBackend):
    """Any OpenAI-compatible /chat/completions endpoint (vLLM, hosted open-weight models, ...)."""

    def __init__(self, model: str, base_url: str, temperature: float = 0.0, api_key: str | None = None):
        super().__init__(model, base_url, temperature)
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")

    async def chat(self, http, messages, tools):
        payload = {"model": self.model, "messages": messages, "tools": tools, "temperature": self.temperature}
        r = await http.post(f"{self.base_url}/chat/completions", json=payload, headers={"Authorization": f"Bearer {self.api_key}"})
        r.raise_for_status()
        data = r.json()
        usage = data.get("usage", {})
        return data["choices"][0]["message"], usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)

    def tool_message(self, call_id, name, content):
        return {"role": "tool", "content": content, "tool_call_id": call_id}


# ---------------------------------------------------------------------------- LLM agent


class LLMAgent(Agent):
    CONDITIONS = {
        "raw": ["run_fba", "get_reaction", "search_model", "knockout", "qc_summary", "edit_model", "finish"],
        "feedback": ["assess_model", "get_issue", "get_reaction", "search_model", "verify_patches", "apply_patches", "finish"],
        "full": ["assess_model", "get_issue", "propose_fixes", "get_reaction", "search_model", "verify_patches", "apply_patches", "finish"],
    }
    SYSTEM = """You curate a genome-scale metabolic model. Its handle is "model"; always pass model_id="model".
A recent edit introduced ONE defect. Find it and repair it with the smallest biologically justified change.
Pre-existing issues that are NOT your task (ignore them): {ignore}
A curated reference model named "{reference}" is loaded and can be used as evidence.
Priorities: energy-generating cycles first, then growth problems, then mass balance and annotation.
A patch is a JSON object, for example
  {{"op": "set_bounds", "reaction_id": "R1", "lower_bound": 0, "upper_bound": 1000}}
  {{"op": "set_stoichiometry", "reaction_id": "R1", "metabolites": {{"a_c": -1, "b_c": 1}}}}
  {{"op": "add_reaction_from_reference", "reaction_id": "R1", "reference": "{reference}"}}
  {{"op": "set_medium", "uptakes": {{"EX_glc__D_e": 10}}}}
  {{"op": "remove_reaction", "reaction_id": "R1"}}
Use only identifiers that exist in the model. When the defect is repaired, call finish with a short summary."""
    LOCAL = {
        "qc_summary": (
            "Run the model's quality checks and return only the ids of failing checks and the objective value.",
            {"type": "object", "properties": {"model_id": {"type": "string"}}, "required": ["model_id"]},
        ),
        "finish": (
            "Call when the defect is repaired. Give a one-paragraph summary of the change and why.",
            {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]},
        ),
    }

    def __init__(
        self, backend: ChatBackend, condition: str = "full", max_turns: int = 24, result_chars: int = 3500, transcript: Path | None = None
    ):
        if condition not in self.CONDITIONS:
            raise ValueError(f"condition must be one of {list(self.CONDITIONS)}")
        self.backend, self.condition, self.max_turns, self.result_chars, self.transcript = (
            backend,
            condition,
            max_turns,
            result_chars,
            transcript,
        )
        self.name = f"llm-{condition}"

    def run(self, ws, reference, ignore):
        return asyncio.run(self._run(ws, reference, ignore))

    @staticmethod
    def as_tool(name: str, description: str, schema: dict) -> dict:
        return {"type": "function", "function": {"name": name, "description": description[:600], "parameters": schema}}

    def _tools(self, listed: dict) -> list[dict]:
        tools = []
        for name in self.CONDITIONS[self.condition]:
            if name in self.LOCAL:
                tools.append(self.as_tool(name, *self.LOCAL[name]))
            elif name == "edit_model":
                schema = json.loads(json.dumps(listed["apply_patches"].inputSchema))
                for k in ("force", "rationale"):
                    schema["properties"].pop(k, None)
                schema["required"] = [r for r in schema.get("required", []) if r not in ("force", "rationale")]
                tools.append(self.as_tool("edit_model", "Apply patches to the model (no verification).", schema))
            else:
                tools.append(self.as_tool(name, listed[name].description or "", listed[name].inputSchema))
        return tools

    async def _run(self, ws: Workspace, reference: str, ignore: set[str]) -> AgentRun:
        out, t0 = AgentRun(), time.time()
        async with Client(GemloopServer(ws).mcp) as mcp, httpx.AsyncClient(timeout=600) as http:
            await mcp.call_tool("enable_toolset", {"name": "analysis"})
            tools = self._tools({t.name: t for t in await mcp.list_tools()})
            out.messages = [
                {"role": "system", "content": self.SYSTEM.format(ignore=sorted(ignore) or "none", reference=reference)},
                {"role": "user", "content": "Repair the defect in model 'model'."},
            ]
            for _ in range(self.max_turns):
                out.turns += 1
                msg, p_tok, c_tok = await self.backend.chat(http, out.messages, tools)
                out.prompt_tokens += p_tok
                out.completion_tokens += c_tok
                out.messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
                calls = ChatBackend.tool_calls(msg)
                if not calls:
                    out.messages.append({"role": "user", "content": "Continue: call a tool, or call finish if the defect is repaired."})
                    continue
                for call_id, name, args in calls:
                    out.tool_calls += 1
                    result, error = await self._dispatch(mcp, ws, name, args)
                    out.tool_errors += error
                    if name == "finish" and not error:
                        out.finished, out.summary = True, str(args.get("summary", ""))
                    out.messages.append(self.backend.tool_message(call_id, name, result[: self.result_chars]))
                if out.finished:
                    break
        out.edits = self.count_edits(ws)
        out.seconds = time.time() - t0
        if self.transcript:
            out.save(self.transcript)
        return out

    async def _dispatch(self, mcp: Client, ws: Workspace, name: str, args: dict) -> tuple[str, bool]:
        allowed = self.CONDITIONS[self.condition]
        if name not in allowed:
            return f"error: unknown tool {name!r}; available: {allowed}", True
        try:
            if name == "finish":
                return "finished", False
            if name == "qc_summary":
                rep = ws.report(MODEL_ID)
                return json.dumps({"failing_checks": sorted(rep.ids), "objective": rep.objective}), False
            if name == "edit_model":
                rev, ver = ws.apply(MODEL_ID, args.get("patches", []), "edit", force=True)
                return (json.dumps({"applied": True, "revision": rev.number}), False) if rev else (f"error: {ver.notes}", True)
            res = await mcp.call_tool(name, args, raise_on_error=False)
            text = "".join(getattr(c, "text", "") for c in res.content) or json.dumps(res.data, default=str)
            return text, bool(res.is_error)
        except Exception as exc:  # malformed arguments from the model
            return f"error: {type(exc).__name__}: {str(exc)[:300]}", True
