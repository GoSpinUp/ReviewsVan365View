"""Deterministic safety steps that run in the pipeline, outside any model (config/safety.json).

- redact():        personal data out of review text before a model sees it
- critical_hits(): the allergen and illness word list; any hit makes a review Critical
- Screener:        Azure AI Content Safety Prompt Shields (document attacks), with a heuristic fallback
- check_reply():   blocks drafts with codes, discounts, links, prices, liability or health talk
"""
from __future__ import annotations

import json
import re

import requests

from common import CONFIG_DIR, MOCK, credential, env, flag

CFG = json.loads((CONFIG_DIR / "safety.json").read_text(encoding="utf-8"))
_F = re.IGNORECASE | re.MULTILINE

CRITICAL = [(lang, re.compile(p, _F)) for lang, pats in CFG["critical_terms"].items() if not lang.startswith("_") for p in pats]
INJECTION = [re.compile(p, _F) for p in CFG["injection_patterns"]["patterns"]]
REPLY_RULES = [(r["reason"], re.compile(r["pattern"], _F)) for r in CFG["reply_blocklist"]["rules"]]
REDACT = [(r["label"], re.compile(r["pattern"], _F)) for r in CFG["redaction"]["rules"]]
SURGE = CFG["surge"]
ACK_MINUTES = CFG["critical_ack_minutes"]
HARD_LIMIT_MINUTES = CFG["critical_hard_limit_minutes"]


def redact(text: str) -> tuple[str, list[str]]:
    found = []
    for label, rx in REDACT:
        if rx.search(text or ""):
            found.append(label)
            text = rx.sub(f"[{label}]", text)
    return text, found


def critical_hits(text: str) -> list[str]:
    hits = []
    for _, rx in CRITICAL:
        m = rx.search(text or "")
        if m:
            hits.append(m.group(0).strip())
    return sorted(set(hits))


def heuristic_injection(text: str) -> list[str]:
    return [m.group(0) for rx in INJECTION for m in [rx.search(text or "")] if m]


def check_reply(text: str) -> list[str]:
    return sorted({reason for reason, rx in REPLY_RULES if rx.search(text or "")})


def content_safety_endpoint() -> str:
    explicit = env("CONTENT_SAFETY_ENDPOINT", required=False)
    if explicit:
        return explicit.rstrip("/")
    project = env("AZURE_AI_PROJECT_ENDPOINT", required=False)
    m = re.match(r"https://([^.]+)\.services\.ai\.azure\.com", project or "")
    return f"https://{m.group(1)}.cognitiveservices.azure.com" if m else ""


class Screener:
    """Prompt Shields on every review, treated as a document (indirect attack). Flags, never drops."""

    API = "2024-09-01"

    def __init__(self):
        self.endpoint = content_safety_endpoint()
        self.enabled = flag("PROMPT_SHIELDS", True) and not MOCK and bool(self.endpoint)
        self.last_error = None

    def _token(self) -> str:
        return credential().get_token("https://cognitiveservices.azure.com/.default").token

    def shield(self, text: str) -> dict:
        heur = heuristic_injection(text)
        result = {"attack": bool(heur), "prompt_shields": None, "heuristic": heur, "method": "heuristic"}
        if not self.enabled:
            return result
        try:
            r = requests.post(
                f"{self.endpoint}/contentsafety/text:shieldPrompt?api-version={self.API}",
                headers={"Authorization": f"Bearer {self._token()}", "Content-Type": "application/json"},
                json={"userPrompt": "Label this customer review.", "documents": [text[:9000]]},
                timeout=20,
            )
            r.raise_for_status()
            body = r.json()
            attack = any(d.get("attackDetected") for d in body.get("documentsAnalysis", []))
            result.update(prompt_shields=attack, attack=attack or bool(heur), method="prompt_shields")
        except Exception as err:  # keep the pipeline running; say which check was used
            self.last_error = str(err)[:200]
            result["method"] = "heuristic (Prompt Shields unavailable)"
        return result

    def moderate(self, text: str) -> dict:
        """Optional text moderation (hate, sexual, violence, self-harm). Flags abusive content for the coordinator."""
        if not (self.enabled and flag("CONTENT_MODERATION", False)):
            return {}
        try:
            r = requests.post(
                f"{self.endpoint}/contentsafety/text:analyze?api-version={self.API}",
                headers={"Authorization": f"Bearer {self._token()}", "Content-Type": "application/json"},
                json={"text": text[:9000], "categories": ["Hate", "Sexual", "Violence", "SelfHarm"]}, timeout=20)
            r.raise_for_status()
            return {c["category"]: c["severity"] for c in r.json().get("categoriesAnalysis", []) if c.get("severity")}
        except Exception as err:
            self.last_error = str(err)[:200]
            return {}
