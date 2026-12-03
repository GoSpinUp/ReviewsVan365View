"""Alert a named human. ALERT_KIND in .env picks the channel:

  ntfy   a push notification to every device subscribed to NTFY_TOPIC: the ntfy app on a phone and
         https://ntfy.sh/app in a laptop browser. No account needed. The topic name is the only secret
         (unless NTFY_TOKEN is set), so pick a long random one, and send synthetic data only.
         Critical alerts go out at priority 5 (urgent); praise and other notices at 3 (default).
  teams  a Teams Workflows webhook ("Post to a channel/chat when a webhook request is received").
         Needs a work or school Microsoft 365 account; personal Teams accounts have no Workflows app.
  none   print the alert in the terminal only.

In production the same alert is a Teams card to the case owner (docs/ARCHITECTURE.md).

Every alert is also written into the case record and the audit trail by the caller.
"""
from __future__ import annotations

import time

import requests

from common import env


def _teams_payload(title: str, facts: list[tuple[str, str]], body: str, color: str) -> dict:
    card = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": [
            {"type": "TextBlock", "text": title, "weight": "Bolder", "size": "Large", "color": color, "wrap": True},
            {"type": "FactSet", "facts": [{"title": k, "value": v} for k, v in facts]},
            {"type": "TextBlock", "text": body, "wrap": True},
            {"type": "TextBlock", "text": "Bookstar Coffee is fictional. Synthetic demo data.", "isSubtle": True,
             "size": "Small", "wrap": True},
        ],
    }
    return {"type": "message",
            "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": card}]}


def send_alert(title: str, facts: list[tuple[str, str]], body: str, urgent: bool = True) -> dict:
    kind = (env("ALERT_KIND", "none", required=False) or "none").lower()
    start = time.perf_counter()
    result = {"channel": kind, "status": "printed", "seconds": 0.0}
    print(f"\n  ALERT >>> {title}\n" + "\n".join(f"           {k}: {v}" for k, v in facts) + f"\n           {body}")
    try:
        if kind == "teams":
            url = env("TEAMS_WEBHOOK_URL")
            r = requests.post(url, json=_teams_payload(title, facts, body, "Attention" if urgent else "Accent"), timeout=20)
            result["status"] = f"teams {r.status_code}"
            r.raise_for_status()
        elif kind == "ntfy":
            server = env("NTFY_SERVER", "https://ntfy.sh", required=False).rstrip("/")
            message = "\n".join(f"{k}: {v}" for k, v in facts) + f"\n{body}"
            token = env("NTFY_TOKEN", "", required=False)
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            r = requests.post(server, json={"topic": env("NTFY_TOPIC"), "title": title, "message": message,
                                            "priority": 5 if urgent else 3, "tags": ["rotating_light" if urgent else "coffee"]},
                              headers=headers, timeout=20)
            result["status"] = f"ntfy {r.status_code}"
            r.raise_for_status()
    except Exception as err:
        result["status"] = f"FAILED ({str(err)[:120]})"
        print(f"           alert channel failed: {result['status']}. The case is still open and owned.")
    result["seconds"] = round(time.perf_counter() - start, 2)
    return result
