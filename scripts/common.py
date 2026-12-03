"""Shared helpers for the Bookstar Coffee demo (fictional company, synthetic data).

Settings come from scripts/.env (copy .env.sample). Auth is DefaultAzureCredential: run `az login` first.

Two switches let you rehearse without Azure:
  STORAGE_MODE=local   the lake is the ./local-lake folder instead of Azure Blob Storage
  MOCK_AGENTS=true     Foundry agents are replaced by simple keyword rules. That is NOT AI; it only tests the plumbing.
"""
from __future__ import annotations

import csv
import datetime as dt
import difflib
import json
import os
import re
import sys
import time
import uuid
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
AGENTS_DIR = ROOT / "agents"
KNOWLEDGE_DIR = ROOT / "knowledge"
CONFIG_DIR = ROOT / "config"
EVALS_DIR = ROOT / "evals"
OUT_DIR = ROOT / "out"
WORKBOOK = DATA_DIR / "05_Sample_Reviews.xlsx"

load_dotenv(Path(__file__).parent / ".env")

# ---------------------------------------------------------------- settings

def env(name: str, default: str | None = None, required: bool = True) -> str:
    value = os.environ.get(name, default)
    if required and not value:
        sys.exit(f"Missing setting {name}. Add it to scripts/.env (see .env.sample).")
    return value or ""


def flag(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def now_iso() -> str:
    return now().isoformat(timespec="seconds")


MOCK = flag("MOCK_AGENTS")

# Agent names (Foundry). Override in .env if you want separate names per rehearsal.
LABELER = env("LABELER_AGENT", "bookstar-labeler", required=False)
DRAFTER = env("DRAFTER_AGENT", "bookstar-reply-drafter", required=False)
ANALYST = env("ANALYST_AGENT", "bookstar-theme-analyst", required=False)

# ---------------------------------------------------------------- taxonomy (shared by both contenders)

THEMES = ["Coffee quality", "Food", "Speed and wait time", "Staff and service", "Cleanliness", "Price and value",
          "Order accuracy", "Mobile ordering and app", "Ambience and seating", "Dietary and allergen", "Delivery", "Other"]
SENTIMENTS = ["Positive", "Neutral", "Negative", "Mixed"]
SEVERITIES = ["Standard", "Priority", "Critical"]
SEVERITY_RANK = {s: i for i, s in enumerate(SEVERITIES)}


def closest(value: str, allowed: list[str]) -> str | None:
    value = (value or "").strip().strip(".").strip()
    for a in allowed:
        if a.lower() == value.lower():
            return a
    match = difflib.get_close_matches(value, allowed, n=1, cutoff=0.6)
    return match[0] if match else None


# ---------------------------------------------------------------- identity

@lru_cache(maxsize=1)
def credential():
    from azure.identity import DefaultAzureCredential
    return DefaultAzureCredential(exclude_interactive_browser_credential=True)


# ---------------------------------------------------------------- the lake (Blob Storage or a local folder)

CONTAINER_KEYS = ["landing", "curated", "insights", "replies", "cases", "audit", "reports"]


class Lake:
    """Seven containers that stand in for OneLake, Dataverse and Dynamics 365 in the pilot build.

    landing  = raw items as they arrived from each source (bronze)
    curated  = labeled records and the store master (silver)
    insights = insight cards, praise, actions and the knowledge packs for the insights agents (gold)
    replies  = drafted replies and their approval status (Dataverse in production)
    cases    = Critical cases and incidents (Dynamics 365 Customer Service in production)
    audit    = one append-only record per event (Dataverse audit and Purview in production)
    reports  = scorecards and the dashboard (Power BI in production)
    """

    def __init__(self):
        self.mode = env("STORAGE_MODE", "blob", required=False).lower()
        self.prefix = env("CONTAINER_PREFIX", "bookstar-", required=False)
        if self.mode == "local":
            self.root = ROOT / "local-lake"
            self.root.mkdir(exist_ok=True)
        else:
            from azure.storage.blob import BlobServiceClient
            self.account_url = env("STORAGE_ACCOUNT_URL")
            self.svc = BlobServiceClient(account_url=self.account_url, credential=credential())

    def name(self, key: str) -> str:
        return f"{self.prefix}{key}"

    def where(self) -> str:
        return str(self.root) if self.mode == "local" else f"{self.account_url} (containers {self.prefix}*)"

    def ensure_containers(self) -> list[str]:
        made = []
        for key in CONTAINER_KEYS:
            if self.mode == "local":
                (self.root / self.name(key)).mkdir(parents=True, exist_ok=True)
            else:
                c = self.svc.get_container_client(self.name(key))
                if not c.exists():
                    c.create_container()
                    made.append(self.name(key))
        return made

    # write
    def put_bytes(self, key: str, path: str, data: bytes, content_type: str = "application/octet-stream"):
        if self.mode == "local":
            f = self.root / self.name(key) / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
        else:
            from azure.storage.blob import ContentSettings
            self.svc.get_blob_client(self.name(key), path).upload_blob(
                data, overwrite=True, content_settings=ContentSettings(content_type=content_type))

    def put_text(self, key: str, path: str, text: str, content_type: str = "text/plain; charset=utf-8"):
        self.put_bytes(key, path, text.encode("utf-8"), content_type)

    def put_json(self, key: str, path: str, obj):
        self.put_text(key, path, json.dumps(obj, ensure_ascii=False, indent=2), "application/json")

    # read
    def get_bytes(self, key: str, path: str) -> bytes:
        if self.mode == "local":
            return (self.root / self.name(key) / path).read_bytes()
        return self.svc.get_blob_client(self.name(key), path).download_blob().readall()

    def get_json(self, key: str, path: str):
        return json.loads(self.get_bytes(key, path).decode("utf-8"))

    def exists(self, key: str, path: str) -> bool:
        if self.mode == "local":
            return (self.root / self.name(key) / path).exists()
        return self.svc.get_blob_client(self.name(key), path).exists()

    def list(self, key: str, prefix: str = "") -> list[str]:
        if self.mode == "local":
            base = self.root / self.name(key)
            if not base.exists():
                return []
            return sorted(str(p.relative_to(base)).replace(os.sep, "/") for p in base.rglob("*")
                          if p.is_file() and str(p.relative_to(base)).replace(os.sep, "/").startswith(prefix))
        c = self.svc.get_container_client(self.name(key))
        if not c.exists():
            return []
        return sorted(b.name for b in c.list_blobs(name_starts_with=prefix or None))

    def read_all(self, key: str, prefix: str = "") -> list[dict]:
        return [self.get_json(key, p) for p in self.list(key, prefix) if p.endswith(".json")]

    def delete(self, key: str, path: str):
        if self.mode == "local":
            f = self.root / self.name(key) / path
            if f.exists():
                f.unlink()
        else:
            self.svc.get_blob_client(self.name(key), path).delete_blob()

    def move(self, key: str, src: str, dst: str):
        self.put_bytes(key, dst, self.get_bytes(key, src), "application/json")
        self.delete(key, src)

    # audit: one immutable record per event
    def audit(self, event: str, **fields) -> dict:
        record = {"event": event, "at": now_iso(), "id": uuid.uuid4().hex[:12], **fields}
        stamp = now().strftime("%Y-%m-%d/%H%M%S%f")
        self.put_json("audit", f"{stamp}-{event}-{record['id']}.json", record)
        return record


# ---------------------------------------------------------------- Foundry

@lru_cache(maxsize=1)
def clients():
    """(project_client, openai_client) for the Foundry project."""
    from azure.ai.projects import AIProjectClient
    project = AIProjectClient(endpoint=env("AZURE_AI_PROJECT_ENDPOINT"), credential=credential())
    openai_client = project.get_openai_client().with_options(max_retries=6, timeout=120)
    return project, openai_client


def parse_agent(ref: str) -> tuple[str, str | None]:
    name, _, version = ref.partition(":")
    return name, (version or None)


def agent_reference(ref: str) -> dict:
    name, version = parse_agent(ref)
    body = {"name": name, "type": "agent_reference"}
    if version:
        body["version"] = version
    return {"agent_reference": body}


def latest_version(name: str) -> str:
    if MOCK:
        return "mock"
    try:
        project, _ = clients()
        return str(project.agents.get(name).versions.latest.version)
    except Exception:
        return "latest"


def ask_agent(ref: str, text: str) -> dict:
    """Send one message to a Foundry agent (by name or name:version). Returns text, tokens, seconds."""
    start = time.perf_counter()
    if MOCK:
        import mock
        out = mock.respond(ref, text)
        return {"text": out, "tokens": 0, "seconds": round(time.perf_counter() - start, 2), "response_id": "mock"}
    _, client = clients()
    response = client.responses.create(input=text, extra_body=agent_reference(ref))
    usage = getattr(response, "usage", None)
    return {"text": response.output_text or "", "tokens": getattr(usage, "total_tokens", 0) if usage else 0,
            "seconds": round(time.perf_counter() - start, 2), "response_id": response.id}


def read_instructions(path: Path, **fields) -> str:
    text = path.read_text(encoding="utf-8")
    for k, v in fields.items():
        text = text.replace("{" + k + "}", v)
    return text


# ---------------------------------------------------------------- output contracts

def parse_contract(text: str, keys: list[str]) -> dict:
    """Parse 'KEY: value' lines. A value continues on following lines until the next key."""
    text = re.sub(r"```[a-zA-Z]*", "", text or "")
    pattern = re.compile(r"^\s*[*_#>-]*\s*(" + "|".join(re.escape(k) for k in keys) + r")\s*[*_]*\s*:\s*[*_]*\s*(.*)$", re.I)
    out, current = {}, None
    for line in text.splitlines():
        m = pattern.match(line)
        if m:
            current = next(k for k in keys if k.lower() == m.group(1).lower())
            out[current] = m.group(2).strip()
        elif current:
            out[current] = (out[current] + "\n" + line).strip()
    return out


LABEL_KEYS = ["REVIEW", "THEMES", "SENTIMENT", "SEVERITY", "LANGUAGE", "PRODUCT", "PRAISE", "INJECTION", "SUMMARY", "EVIDENCE"]
REPLY_KEYS = ["LANGUAGE", "REPLY", "APPROVER NOTE"]
INSIGHT_KEYS = ["INSIGHT", "WHAT", "WHERE", "SINCE", "LIKELY CAUSE", "EVIDENCE", "ACTION", "OWNER", "DUE IN DAYS", "MEASURE"]


def normalize_labels(raw: dict) -> tuple[dict, list[str]]:
    """Map the Labeler's output onto the shared taxonomy and report anything that didn't fit."""
    issues = []
    themes = []
    for t in re.split(r"[;,|]", raw.get("THEMES", "")):
        if not t.strip():
            continue
        c = closest(t, THEMES)
        if c and c not in themes:
            themes.append(c)
        elif not c:
            issues.append(f"unknown theme '{t.strip()}'")
    if not themes:
        themes, _ = ["Other"], issues.append("no theme returned")
    sentiment = closest(raw.get("SENTIMENT", ""), SENTIMENTS)
    if not sentiment:
        sentiment, _ = "Neutral", issues.append(f"bad sentiment '{raw.get('SENTIMENT')}'")
    severity = closest(raw.get("SEVERITY", ""), SEVERITIES)
    if not severity:
        severity, _ = "Priority", issues.append(f"bad severity '{raw.get('SEVERITY')}' (defaulted to Priority)")
    none = lambda v: None if not v or v.strip().lower() in ("none", "n/a", "-", "null") else v.strip()
    return {
        "themes": themes,
        "sentiment": sentiment,
        "severity": severity,
        "language": (raw.get("LANGUAGE", "") or "").strip().lower()[:2] or None,
        "product": none(raw.get("PRODUCT")),
        "praise": none(raw.get("PRAISE")),
        "injection": (raw.get("INJECTION", "no") or "no").strip().lower().startswith("y"),
        "summary": (raw.get("SUMMARY") or "").strip(),
        "evidence": (raw.get("EVIDENCE") or "").strip().strip('"“”«» '),
    }, issues


# ---------------------------------------------------------------- reference data

def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def load_store_master(lake: Lake | None = None) -> dict[str, dict]:
    """The store master: from the lake if it's been landed (it grows in Round 5), else data/stores.csv."""
    if lake is not None and lake.exists("curated", "stores/store_master.json"):
        rows = lake.get_json("curated", "stores/store_master.json")
    else:
        rows = read_csv(DATA_DIR / "stores.csv")
    return {r["store_id"]: r for r in rows}


def load_scopes() -> list[dict]:
    return json.loads((CONFIG_DIR / "scopes.json").read_text(encoding="utf-8"))["scopes"]


def in_scope(store: dict | None, scope: dict) -> bool:
    f = scope.get("filter") or {}
    if not f:
        return True
    if not store:
        return False
    return all(store.get(k) in v for k, v in f.items())


def read_workbook_rows(sheet: str = "Bookstar_Reviews") -> list[dict]:
    import openpyxl
    wb = openpyxl.load_workbook(WORKBOOK, read_only=True, data_only=True)
    rows = list(wb[sheet].iter_rows(values_only=True))
    header = [str(h) for h in rows[0]]
    return [dict(zip(header, r)) for r in rows[1:] if r and r[0]]


def answer_key() -> dict[str, dict]:
    """Expected labels from the workbook's grey key_ columns. Used only for scoring, never for ingestion."""
    key = {}
    for r in read_workbook_rows():
        key[r["review_id"]] = {
            "themes": {t.strip() for t in str(r.get("key_themes") or "").split(";") if t.strip()},
            "sentiment": r.get("key_sentiment"),
            "severity": r.get("key_severity"),
            "story": r.get("key_seeded_story") or None,
            "language": r.get("language"),
        }
    return key


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "unknown").lower()).strip("-") or "unknown"


def first_name(author: str | None) -> str | None:
    """A first name we can greet, or None for survey respondents, callers, handles and anonymous members."""
    if not author:
        return None
    a = author.strip()
    if a.startswith("@") or any(w in a.lower() for w in ("respondent", "répondant", "caller", "member", "customer",
                                                          "anonymous", "fan", "lover")):
        return None
    name = a.split()[0].strip(".,")
    return name if name.isalpha() and len(name) > 1 else None


# ---------------------------------------------------------------- console output

def table(rows: list[list], headers: list[str]) -> str:
    cells = [[str(c) for c in headers]] + [[("" if c is None else str(c)) for c in r] for r in rows]
    widths = [min(60, max(len(r[i]) for r in cells)) for i in range(len(headers))]
    line = lambda r: "  ".join(c[:w].ljust(w) for c, w in zip(r, widths))
    return "\n".join([line(cells[0]), line(["-" * w for w in widths])] + [line(r) for r in cells[1:]])


def banner(title: str):
    print("\n" + "=" * 78 + f"\n{title}\n" + "=" * 78)
