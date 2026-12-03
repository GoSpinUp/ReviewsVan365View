"""Create Foundry agent versions and their file search knowledge (azure-ai-projects 2.x, prompt agents)."""
from __future__ import annotations

import io
import os
from pathlib import Path

from common import AGENTS_DIR, KNOWLEDGE_DIR, MOCK, clients, env

BRAND_STORE = "bookstar-brand-knowledge"


def model_for(role: str) -> str:
    """Per-agent model deployment, falling back to AGENT_MODEL (for example gpt-chat-latest or model-router)."""
    return env(f"{role.upper()}_MODEL", required=False) or env("AGENT_MODEL", required=not MOCK) or "mock-model"


def vector_store(name: str, files: list[tuple[str, bytes]], replace: bool = False):
    """Reuse a vector store by name, or (replace=True) delete old ones and index these files afresh."""
    _, client = clients()
    existing = [vs for vs in client.vector_stores.list() if vs.name == name]
    if existing and not replace:
        print(f"  using vector store {name} ({existing[0].id})")
        return existing[0]
    for vs in existing:
        client.vector_stores.delete(vs.id)
    vs = client.vector_stores.create(name=name)
    for fname, data in files:
        client.vector_stores.files.upload_and_poll(vector_store_id=vs.id, file=(fname, io.BytesIO(data)))
        print(f"  indexed {fname}")
    print(f"  created vector store {name} ({vs.id})")
    return vs


def create_agent(name: str, instructions: str, model: str, tools: list | None = None, description: str = "",
                 metadata: dict | None = None) -> str:
    """Create a new immutable version of a prompt agent. Returns name:version."""
    if MOCK:
        print(f"  (mock) would create {name} on {model}")
        return f"{name}:mock"
    from azure.ai.projects.models import PromptAgentDefinition, RaiConfig
    project, _ = clients()
    extra = {}
    guardrail = env("GUARDRAIL_NAME", required=False)
    if guardrail:
        # Guardrails are created in the portal (Build > Guardrails). If the service rejects the name,
        # assign the guardrail in the agent playground instead.
        extra["rai_config"] = RaiConfig(rai_policy_name=guardrail)
    temperature = env("AGENT_TEMPERATURE", required=False)
    if temperature:
        extra["temperature"] = float(temperature)
    if tools:
        extra["tools"] = tools
    definition = PromptAgentDefinition(model=model, instructions=instructions, **extra)
    agent = project.agents.create_version(agent_name=name, definition=definition, description=description[:500],
                                          metadata={k: str(v)[:500] for k, v in (metadata or {}).items()})
    ref = f"{agent.name}:{agent.version}"
    print(f"  created {ref} on {model}" + (f" with guardrail {guardrail}" if guardrail else ""))
    return ref


def brand_knowledge(rebuild: bool = False):
    files = [(p.name, p.read_bytes()) for p in sorted(KNOWLEDGE_DIR.glob("*.md"))]
    return vector_store(BRAND_STORE, files, replace=rebuild)


def create_core_agents(only: set[str] | None = None, labeler_instructions: Path | None = None,
                       labeler_name: str | None = None, rebuild_knowledge: bool = False) -> dict[str, str]:
    """Labeler (no tools), Reply drafter (file search over voice guides and policy), Theme analyst (no tools)."""
    from common import ANALYST, DRAFTER, LABELER
    refs = {}
    want = lambda role: not only or role in only
    if want("labeler"):
        path = labeler_instructions or (AGENTS_DIR / "labeler.md")
        refs["labeler"] = create_agent(
            labeler_name or LABELER, path.read_text(encoding="utf-8"), model_for("labeler"),
            description="Labels Bookstar feedback with the shared taxonomy. No tools: it can only return labels.",
            metadata={"instructions": os.path.relpath(path, AGENTS_DIR.parent), "role": "labeler", "source": "bookstar-demo"})
    if want("drafter"):
        tools = []
        if not MOCK:
            from azure.ai.projects.models import FileSearchTool
            tools = [FileSearchTool(vector_store_ids=[brand_knowledge(rebuild_knowledge).id], max_num_results=6)]
        refs["drafter"] = create_agent(
            DRAFTER, (AGENTS_DIR / "reply-drafter.md").read_text(encoding="utf-8"), model_for("drafter"), tools,
            description="Drafts public replies in the review's language and the brand voice. Cannot post; a human approves.",
            metadata={"instructions": "agents/reply-drafter.md", "role": "drafter", "source": "bookstar-demo"})
    if want("analyst"):
        refs["analyst"] = create_agent(
            ANALYST, (AGENTS_DIR / "theme-analyst.md").read_text(encoding="utf-8"), model_for("analyst"),
            description="Turns a statistical pattern into an insight card with one owned action.",
            metadata={"instructions": "agents/theme-analyst.md", "role": "analyst", "source": "bookstar-demo"})
    return refs


def create_insights_agent(scope: dict, stores: list[dict], pack_files: list[tuple[str, bytes]]) -> str:
    """One Store insights agent per scope. Its knowledge holds only that scope's stores."""
    from common import read_instructions
    store_list = "; ".join(f"{s['store_id']} {s['store_name']} ({s['city']})" for s in stores) or "none"
    scope_line = ("All Bookstar stores and digital channels (HQ view)." if not scope.get("filter")
                  else "Only these stores: " + ", ".join(f"{k} = {', '.join(v)}" for k, v in scope["filter"].items()) + ".")
    instructions = read_instructions(AGENTS_DIR / "store-insights.md", scope_name=scope["name"], audience=scope["audience"],
                                     scope_line=scope_line, store_list=store_list if scope.get("filter") else "all stores")
    tools = []
    if not MOCK:
        from azure.ai.projects.models import FileSearchTool
        vs = vector_store(f"bookstar-insights-{scope['id']}", pack_files, replace=True)
        tools = [FileSearchTool(vector_store_ids=[vs.id], max_num_results=10)]
    return create_agent(scope["agent"], instructions, model_for("insights"), tools,
                        description=f"Store insights for {scope['name']}. Knowledge holds only this scope's stores.",
                        metadata={"scope": scope["id"], "role": "store-insights", "source": "bookstar-demo"})
