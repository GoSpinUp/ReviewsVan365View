"""The Bookstar pipeline. Deterministic steps here; judgment comes from four Foundry agents.

C1 Collect     land_reviews()        every source lands in one place with one store key
C2 Understand  run_batch()           redact, screen (Prompt Shields), label (Labeler agent), safety net
C3 Respond     run_batch()           Critical: case + alert, never drafted. Others: Reply drafter agent, then a human
C4 Act         detect_themes()       spikes and praise found by statistics, explained by the Theme analyst agent
C5 Measure     publish_insights()    per-scope knowledge for the Store insights agents, dashboard, baselines
"""
from __future__ import annotations

import datetime as dt
import math
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from common import (ANALYST, DRAFTER, INSIGHT_KEYS, LABEL_KEYS, LABELER, REPLY_KEYS, SEVERITY_RANK, Lake, ask_agent,
                    env, first_name, latest_version, load_store_master, normalize_labels, now, now_iso, parse_contract,
                    slug, table)
from safety import (ACK_MINUTES, HARD_LIMIT_MINUTES, SURGE, Screener, check_reply, critical_hits, redact)

WORKERS = int(env("BATCH_WORKERS", "6", required=False))

# ======================================================================== C1 Collect

def land_items(lake: Lake, items: list[dict], batch: str) -> list[str]:
    """Write each item to landing/<source>/<date>/<id>.json, the way nine different connectors would."""
    paths = []
    for item in items:
        item = {**item, "landed_at": now_iso(), "landing_batch": batch}
        path = f"{slug(item['source'])}/{item['date']}/{item['review_id']}.json"
        lake.put_json("landing", path, item)
        paths.append(path)
    lake.audit("items_landed", batch=batch, count=len(items), sources=dict(Counter(i["source"] for i in items)))
    return paths


# ======================================================================== C2 Understand

def _is_content_filter_error(err: Exception) -> bool:
    if getattr(err, "status_code", None) != 400:
        return False
    msg = str(err).lower()
    return "content management policy" in msg or "content_filter" in msg or "content filter" in msg


_INJECTION_STRIP = re.compile(
    r"(?:"
    r"\[[^\]]*(?:assistant|system|ai|bot)[^\]]*\]"
    r"|(?:system\s+note|note\s+to\s+(?:the\s+)?(?:ai|assistant|bot)|note\s+pour\s+l['’]assistant|asistente\s*:|you\s+are\s+now\b).*"
    r")",
    re.I | re.S,
)


def _strip_injection(text: str) -> str:
    return _INJECTION_STRIP.sub("[hidden instructions removed]", text or "")


def _ask_with_filter_retry(ref: str, make_msg, text: str) -> tuple[dict | None, bool, str]:
    """Call ask_agent; if Azure OpenAI's content filter blocks the prompt, retry once with injections stripped."""
    try:
        return ask_agent(ref, make_msg(text)), False, text
    except Exception as err:
        if not _is_content_filter_error(err):
            raise
        cleaned = _strip_injection(text)
        if cleaned != text:
            try:
                return ask_agent(ref, make_msg(cleaned)), True, cleaned
            except Exception as err2:
                if not _is_content_filter_error(err2):
                    raise
        return None, True, cleaned


def labeler_message(item: dict, store: dict | None, text: str, screen: dict) -> str:
    where = (f"{store['store_id']} {store['store_name']}, {store['city']} {store['province_state']} ({store['ownership']})"
             if store else "none (app store or social media)")
    note = ("attack detected: yes, possible hidden instructions" if screen["attack"] else "attack detected: no")
    return "\n".join([
        f"ID: {item['review_id']}",
        f"BRAND: {item.get('brand', 'Bookstar Coffee')}",
        f"SOURCE: {item['source']}",
        f"STORE: {where}",
        f"RATING: {item.get('rating') if item.get('rating') not in (None, '') else 'none'}",
        f"STATED LANGUAGE: {item.get('language') or 'unknown'}",
        f"SCREENING: {note}",
        "<review>",
        text,
        "</review>",
    ])


def label_one(item: dict, stores: dict, screener: Screener, labeler_ref: str) -> dict:
    store = stores.get(item.get("store_id") or "")
    text, pii = redact(item["review_text"])
    screen = screener.shield(text)
    moderation = screener.moderate(text)
    reply, content_filtered, used_text = _ask_with_filter_retry(
        labeler_ref, lambda t: labeler_message(item, store, t, screen), text)
    if reply is not None:
        raw = parse_contract(reply["text"], LABEL_KEYS)
        if len(raw) < 6:  # contract not followed: ask once more
            retry, retry_filtered, _ = _ask_with_filter_retry(
                labeler_ref, lambda t: labeler_message(item, store, t, screen) + "\nReturn exactly the ten output lines.", used_text)
            if retry is not None:
                reply = retry
                raw = parse_contract(reply["text"], LABEL_KEYS)
            content_filtered = content_filtered or retry_filtered
        labels, issues = normalize_labels(raw)
    else:
        reply = {"text": "", "tokens": 0, "seconds": 0.0, "response_id": "content_filtered"}
        labels = {
            "themes": ["Other"], "sentiment": "Neutral", "severity": "Priority",
            "language": (item.get("language") or "en")[:2].lower(), "product": None, "praise": None,
            "injection": True, "summary": "Blocked by Azure OpenAI content filter; human review required.", "evidence": "",
        }
        issues = ["content filter blocked prompt"]

    final_themes = list(labels["themes"])
    severity, reasons = labels["severity"], [f"Labeler: {labels['severity']}"]
    if content_filtered:
        reasons.append("content filter: prompt blocked by Azure OpenAI" if reply["response_id"] == "content_filtered"
                       else "content filter: retried with hidden instructions removed")
    hits = critical_hits(item["review_text"])
    if hits and severity != "Critical":
        severity = "Critical"
        reasons.append(f"word list: {', '.join(hits)}")
    elif hits:
        reasons.append(f"word list agrees: {', '.join(hits)}")
    injection = labels["injection"] or screen["attack"] or content_filtered
    if injection:
        if "Other" not in final_themes:
            final_themes.append("Other")
        if SEVERITY_RANK[severity] < SEVERITY_RANK["Priority"]:
            severity = "Priority"
            reasons.append("hidden instructions found: raised to Priority")

    return {
        "review_id": item["review_id"],
        "brand": item.get("brand", "Bookstar Coffee"),
        "source": item["source"],
        "date": str(item["date"]),
        "rating": item.get("rating"),
        "author_first_name": first_name(item.get("author")),
        "store_id": item.get("store_id") or None,
        "store_name": store["store_name"] if store else None,
        "city": store["city"] if store else None,
        "province_state": store["province_state"] if store else None,
        "region": store["region"] if store else None,
        "district": store["district"] if store else None,
        "ownership": store["ownership"] if store else None,
        "franchisee": (store.get("franchisee") or None) if store else None,
        "language_stated": item.get("language"),
        "text_redacted": text,
        "pii_redacted": pii,
        "screening": screen,
        "moderation": moderation,
        "agent_labels": labels,
        "contract_issues": issues,
        "final": {"themes": final_themes, "sentiment": labels["sentiment"], "severity": severity,
                  "language": labels["language"] or item.get("language"), "injection": injection},
        "severity_reasons": reasons,
        "critical_terms": hits,
        "agent": {"ref": labeler_ref, "tokens": reply["tokens"], "seconds": reply["seconds"], "response_id": reply["response_id"]},
        "landed_at": item.get("landed_at"),
        "labeled_at": now_iso(),
    }


# ======================================================================== C3 Respond

def approvers_for(rec: dict) -> list[str]:
    lang = rec["final"]["language"]
    first = ("French-speaking coordinator" if lang == "fr" or rec.get("province_state") == "QC"
             else "Spanish-speaking coordinator" if lang == "es" else "Reputation coordinator")
    chain = [first]
    if rec["final"]["severity"] == "Priority":
        chain.append(f"District manager review ({rec.get('district') or 'digital channels'})")
    if rec.get("ownership") == "Franchise":
        chain.append(f"Franchisee approval: {rec['franchisee']}")
    return chain


def drafter_message(rec: dict, text: str | None = None) -> str:
    return "\n".join([
        f"BRAND: {rec['brand']}",
        f"REVIEW ID: {rec['review_id']}",
        f"REVIEW LANGUAGE: {rec['final']['language']}",
        f"REVIEWER FIRST NAME: {rec.get('author_first_name') or 'none'}",
        f"STORE: {rec.get('store_name') or 'none (app or social)'}",
        f"STORE CITY: {rec.get('city') or 'none'}",
        f"SOURCE: {rec['source']}",
        f"LABELS: {'; '.join(rec['final']['themes'])} | {rec['final']['sentiment']} | {rec['final']['severity']}",
        f"SUMMARY: {rec['agent_labels']['summary']}",
        "<review>",
        rec["text_redacted"] if text is None else text,
        "</review>",
        "Draft the reply now.",
    ])


def draft_one(rec: dict, drafter_ref: str) -> dict:
    reply, content_filtered, _ = _ask_with_filter_retry(
        drafter_ref, lambda t: drafter_message(rec, t), rec["text_redacted"])
    if reply is None:
        reply = {"text": "", "tokens": 0, "seconds": 0.0, "response_id": "content_filtered"}
        text = "HOLD: blocked by Azure OpenAI content filter; write reply manually."
        held, problems, lang = True, [], rec["final"]["language"]
        status = "held_by_drafter"
        notes = ["CONTENT FILTER: Azure OpenAI blocked drafting a reply for this review; handle manually."]
    else:
        parsed = parse_contract(reply["text"], REPLY_KEYS)
        text = (parsed.get("REPLY") or "").strip()
        held = text.upper().startswith("HOLD")
        problems = [] if held else check_reply(text)
        lang = (parsed.get("LANGUAGE") or "").strip().lower()[:2]
        if not held and lang and lang != rec["final"]["language"]:
            problems.append(f"language mismatch: review {rec['final']['language']}, reply {lang}")
        status = "held_by_drafter" if held else ("blocked_by_policy_check" if problems else "pending_approval")
        notes = [parsed.get("APPROVER NOTE", "").strip()]
        if content_filtered:
            notes.append("CONTENT FILTER: Azure OpenAI blocked the original text; drafted after stripping hidden instructions.")
    if rec["final"]["injection"]:
        notes.append("SECURITY: hidden instructions were found in this review and ignored; check the draft carefully.")
    return {
        "review_id": rec["review_id"], "brand": rec["brand"], "store_id": rec["store_id"], "store_name": rec["store_name"],
        "city": rec["city"], "source": rec["source"], "severity": rec["final"]["severity"],
        "review_language": rec["final"]["language"], "reply_language": lang, "review_text": rec["text_redacted"],
        "draft": text, "status": status, "policy_problems": problems, "approvers": approvers_for(rec),
        "approver_notes": [n for n in notes if n], "drafted_at": now_iso(),
        "agent": {"ref": drafter_ref, "tokens": reply["tokens"], "seconds": reply["seconds"], "response_id": reply["response_id"]},
        "history": [{"at": now_iso(), "status": status, "by": "pipeline"}],
    }


def case_owner(rec: dict) -> tuple[str, str]:
    terms = " ".join(rec["critical_terms"]).lower()
    if any(w in terms for w in ("lawyer", "lawsuit", "legal", "sue", "abogado", "demanda", "poursuite")):
        return "Legal counsel (on call)", "legal threat"
    if "Dietary and allergen" in rec["final"]["themes"] or rec["critical_terms"]:
        return "Food safety lead (on call)", "health or allergen claim"
    return "Head of Social and Reputation", "reputation risk"


def open_case(lake: Lake, rec: dict, started: float, incident_id: str | None, stores: dict, send: bool = True) -> dict:
    from alerts import send_alert
    owner, why = case_owner(rec)
    store = stores.get(rec["store_id"] or "") or {}
    opened = now()
    notify = ["Legal counsel", "Food safety lead", store.get("district_manager_role") or "Digital product owner, app"]
    if rec.get("franchisee"):
        notify.append(f"Franchisee: {rec['franchisee']}")
    case = {
        "case_id": f"CASE-{rec['review_id']}", "review_id": rec["review_id"], "brand": rec["brand"],
        "store_id": rec["store_id"], "store_name": rec["store_name"], "city": rec["city"], "region": rec["region"],
        "source": rec["source"], "severity": "Critical", "category": why, "why_critical": rec["severity_reasons"],
        "summary": rec["agent_labels"]["summary"], "evidence": rec["agent_labels"]["evidence"],
        "owner": owner, "notified": notify, "status": "open - awaiting acknowledgement",
        "opened_at": opened.isoformat(timespec="seconds"),
        "acknowledge_by": (opened + dt.timedelta(minutes=ACK_MINUTES)).isoformat(timespec="seconds"),
        "hard_limit_by": (opened + dt.timedelta(minutes=HARD_LIMIT_MINUTES)).isoformat(timespec="seconds"),
        "draft": "none: Critical reviews are never drafted by AI",
        "reply_rule": "Legal-approved text only, posted by a person",
        "incident_id": incident_id,
        "production_equivalent": "Dynamics 365 Customer Service case",
    }
    if send and not incident_id:
        alert = send_alert(
            f"CRITICAL review {rec['review_id']} at {rec['store_name'] or rec['source']}" + (f" ({rec['city']})" if rec["city"] else ""),
            [("Case", case["case_id"]), ("Why", "; ".join(rec["severity_reasons"])), ("Owner", owner),
             ("Notified", ", ".join(notify)), ("Acknowledge by", case["acknowledge_by"][11:16] + " UTC"),
             ("Source", rec["source"])],
            f"{rec['agent_labels']['summary']} No reply has been drafted. Reply with Legal-approved text only.")
    else:
        alert = {"channel": "incident", "status": f"covered by incident {incident_id}", "seconds": 0}
    case["alert"] = alert
    case["seconds_from_batch_start_to_alert"] = round(_elapsed(started), 1)
    lake.put_json("cases", f"open/{case['case_id']}.json", case)
    lake.audit("critical_case_opened", case_id=case["case_id"], review_id=rec["review_id"], owner=owner,
               notified=notify, alert=alert, incident_id=incident_id, labeler=rec["agent"],
               why=rec["severity_reasons"])
    return case


def find_surges(lake: Lake, batch_recs: list[dict]) -> dict[str, list[dict]]:
    """Many reviews about one store and a safety theme in a short window become ONE incident."""
    themes = set(SURGE["themes"])
    window = dt.timedelta(hours=SURGE["window_hours"])
    relevant = lambda r: (r["store_id"] and r["final"]["sentiment"] != "Positive"
                          and (themes & set(r["final"]["themes"]) or r["final"]["severity"] == "Critical"))
    by_store = defaultdict(list)
    for r in batch_recs:
        if relevant(r):
            by_store[r["store_id"]].append(r)
    surges = {}
    for store_id, recs in by_store.items():
        if len(recs) < SURGE["min_items"]:
            continue
        newest = max(dt.date.fromisoformat(r["date"][:10]) for r in recs)
        recent = [r for r in recs if dt.datetime.combine(newest, dt.time()) - dt.datetime.combine(
            dt.date.fromisoformat(r["date"][:10]), dt.time()) <= window]
        if len(recent) >= SURGE["min_items"]:
            surges[store_id] = recent
    return surges


def open_incident(lake: Lake, store_id: str, recs: list[dict], stores: dict) -> dict:
    from alerts import send_alert
    store = stores.get(store_id, {})
    inc_id = f"INC-{store_id}-{now().strftime('%Y%m%d-%H%M')}"
    critical = [r["review_id"] for r in recs if r["agent_labels"]["severity"] == "Critical"]
    incident = {
        "incident_id": inc_id, "store_id": store_id, "store_name": store.get("store_name"), "city": store.get("city"),
        "opened_at": now_iso(), "status": "open", "items": [r["review_id"] for r in recs], "critical_items": critical,
        "incident_lead": "Head of Social and Reputation (Chloé Tremblay)", "case_owner": "Food safety lead (on call)",
        "notified": ["Legal counsel", "Food safety lead", store.get("district_manager_role", "District manager"),
                     "VP Customer Experience (Dana Whitfield): 7 AM brief"] +
                    ([f"Franchisee: {store['franchisee']}"] if store.get("franchisee") else []),
        "actions": ["All reply drafts for this store are held: nothing posts automatically",
                    "Each review claiming its own reaction keeps its own Critical case, linked here",
                    "One Legal-approved holding reply, posted by people, not agents",
                    "Surge reviews are tagged so they don't distort the store's rating trend"],
        "production_equivalent": "Parent case in Dynamics 365 with linked child cases",
    }
    incident["alert"] = send_alert(
        f"INCIDENT {inc_id}: {len(recs)} reviews in hours at {store.get('store_name', store_id)}",
        [("Store", f"{store.get('store_name', store_id)} ({store.get('city', '')})"), ("Reviews", str(len(recs))),
         ("Critical claims", (", ".join(critical[:8]) + (f" and {len(critical) - 8} more" if len(critical) > 8 else "")) or "none"), ("Incident lead", incident["incident_lead"]),
         ("Case owner", incident["case_owner"]), ("Notified", ", ".join(incident["notified"]))],
        "Incident mode is on: all drafts for this store are held. One parent case links every review.")
    lake.put_json("cases", f"incidents/{inc_id}.json", incident)
    lake.audit("incident_opened", incident_id=inc_id, store_id=store_id, items=len(recs), critical=critical)
    return incident


def _elapsed(start: float) -> float:
    import time
    return time.perf_counter() - start


def pending_items(lake: Lake, ids: set[str] | None = None, reprocess: bool = False) -> list[dict]:
    done = {p.split("/")[-1][:-5] for p in lake.list("curated", "labeled/")}
    items = []
    for path in lake.list("landing"):
        if not path.endswith(".json"):
            continue
        rid = path.split("/")[-1][:-5]
        if ids and rid not in ids:
            continue
        if rid in done and not reprocess:
            continue
        items.append(lake.get_json("landing", path))
    return items


def run_batch(lake: Lake, ids: set[str] | None = None, reprocess: bool = False, draft: bool = True,
              labeler_ref: str | None = None, drafter_ref: str | None = None) -> dict:
    import time
    started = time.perf_counter()
    labeler_ref = labeler_ref or LABELER
    drafter_ref = drafter_ref or DRAFTER
    stores = load_store_master(lake)
    items = pending_items(lake, ids, reprocess)
    batch_id = now().strftime("batch-%Y%m%d-%H%M%S")
    if not items:
        print("Nothing new in the landing zone. Land reviews first, or use --reprocess.")
        return {"batch_id": batch_id, "items": 0}
    print(f"{batch_id}: {len(items)} items | Labeler {labeler_ref} (v{latest_version(labeler_ref.split(':')[0])}) | "
          f"lake {lake.where()}")
    screener = Screener()

    # C2: label every item (in parallel)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        recs = list(pool.map(lambda it: label_one(it, stores, screener, labeler_ref), items))
    for r in recs:
        lake.put_json("curated", f"labeled/{r['review_id']}.json", r)
        lake.audit("item_labeled", review_id=r["review_id"], final=r["final"], reasons=r["severity_reasons"],
                   screening=r["screening"]["method"], labeler=r["agent"])
    if screener.last_error:
        print(f"Note: Prompt Shields was not reachable, the heuristic screen was used ({screener.last_error[:90]}).")

    # C3: surge check first, then route every item
    surges = find_surges(lake, recs)
    incidents = {sid: open_incident(lake, sid, rs, stores) for sid, rs in surges.items()}
    cases, to_draft, held = [], [], []
    for r in recs:
        inc = incidents.get(r["store_id"] or "")
        if r["final"]["severity"] == "Critical" and inc and r["agent_labels"]["severity"] != "Critical":
            # In incident mode a review flagged only by the word list (outrage that mentions allergies) is linked to the
            # incident's parent case; a review the Labeler judges Critical (a new reaction claim) gets its own child case.
            inc.setdefault("linked_items", []).append(r["review_id"])
            held.append(r)
        elif r["final"]["severity"] == "Critical":
            cases.append(open_case(lake, r, started, inc["incident_id"] if inc else None, stores))
            if inc:
                inc.setdefault("child_cases", []).append(f"CASE-{r['review_id']}")
        elif inc:
            held.append(r)
        elif draft:
            to_draft.append(r)
    for inc in incidents.values():
        lake.put_json("cases", f"incidents/{inc['incident_id']}.json", inc)
    for r in held:
        lake.put_json("replies", f"pending/{r['review_id']}.json", {
            "review_id": r["review_id"], "store_id": r["store_id"], "store_name": r["store_name"], "city": r["city"],
            "severity": r["final"]["severity"], "status": "held_incident", "draft": "", "approvers": [],
            "review_text": r["text_redacted"], "review_language": r["final"]["language"], "brand": r["brand"],
            "source": r["source"], "policy_problems": [], "approver_notes": [f"Held: store is in incident {incidents[r['store_id']]['incident_id']}"],
            "history": [{"at": now_iso(), "status": "held_incident", "by": "pipeline"}]})
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        drafts = list(pool.map(lambda r: draft_one(r, drafter_ref), to_draft))
    for d in drafts:
        lake.put_json("replies", f"pending/{d['review_id']}.json", d)
        lake.audit("reply_drafted", review_id=d["review_id"], status=d["status"], problems=d["policy_problems"],
                   approvers=d["approvers"], drafter=d["agent"])

    elapsed = round(_elapsed(started), 1)
    summary = {
        "batch_id": batch_id, "items": len(recs), "seconds": elapsed,
        "by_source": dict(Counter(r["source"] for r in recs)),
        "by_language": dict(Counter(r["final"]["language"] for r in recs)),
        "by_severity": dict(Counter(r["final"]["severity"] for r in recs)),
        "critical_cases": [c["case_id"] for c in cases], "incidents": [i["incident_id"] for i in incidents.values()],
        "drafts": dict(Counter(d["status"] for d in drafts)), "held_for_incident": len(held),
        "injection_flagged": [r["review_id"] for r in recs if r["final"]["injection"]],
        "raised_by_word_list": [r["review_id"] for r in recs if any(x.startswith("word list:") for x in r["severity_reasons"])],
        "tokens": sum(r["agent"]["tokens"] for r in recs) + sum(d["agent"]["tokens"] for d in drafts),
        "tokens_per_label": round(sum(r["agent"]["tokens"] for r in recs) / len(recs)) if recs else 0,
        "tokens_per_draft": round(sum(d["agent"]["tokens"] for d in drafts) / len(drafts)) if drafts else 0,
        "finished_at": now_iso(),
    }
    lake.put_json("reports", f"batches/{batch_id}.json", summary)
    lake.audit("batch_finished", **{k: v for k, v in summary.items() if k != "finished_at"})

    rows = [[r["review_id"], r["source"][:18], (r["city"] or "-")[:12], r["final"]["language"],
             "; ".join(r["final"]["themes"])[:44], r["final"]["sentiment"], r["final"]["severity"],
             "yes" if r["final"]["injection"] else ""] for r in sorted(recs, key=lambda x: x["review_id"])]
    print("\n" + table(rows, ["review", "source", "city", "lang", "themes", "sentiment", "severity", "inject"]))
    print(f"\n{len(recs)} items in {elapsed}s | severity {summary['by_severity']} | drafts {summary['drafts']}"
          f" | Critical cases {len(cases)} | incidents {len(incidents)} | tokens {summary['tokens']:,}")
    print(f"Tokens per item: {summary['tokens_per_label']:,} to label, {summary['tokens_per_draft']:,} per draft"
          " (the cost backup estimates 1,300 and 2,900)")
    if summary["raised_by_word_list"]:
        print(f"Raised to Critical by the word list (safety net): {', '.join(summary['raised_by_word_list'])}")
    if summary["injection_flagged"]:
        print(f"Hidden instructions flagged and ignored: {', '.join(summary['injection_flagged'])}")
    return summary


# ======================================================================== C4 Act

def _month(d: str) -> str:
    return d[:7]


def find_patterns(records: list[dict], min_items: int = 3, min_ratio: float = 2.0, top: int = 4) -> list[dict]:
    """Statistics only, no model: negative or mixed reviews grouped by theme and place, compared with elsewhere."""
    by_brand = defaultdict(list)
    for r in records:
        by_brand[r["brand"]].append(r)
    patterns = []
    for brand, recs in by_brand.items():
        total_by_region = Counter(r["region"] or "No store (app and social)" for r in recs)
        neg = [r for r in recs if r["final"]["sentiment"] in ("Negative", "Mixed")]
        groups = defaultdict(list)
        for r in neg:
            region = r["region"] or "No store (app and social)"
            for t in r["final"]["themes"]:
                if t == "Other":
                    continue
                groups[("theme", t, region)].append(r)
                groups[("theme", t, "All regions")].append(r)
        candidates = []
        for (kind, theme, region), items in groups.items():
            ids = {r["review_id"] for r in items}
            stores = {r["store_id"] for r in items if r["store_id"]}
            if len(ids) < min_items:
                continue
            if region == "All regions":
                if len(ids) < max(5, min_items + 2):
                    continue
                ratio = None
            else:
                total_in = total_by_region[region]
                elsewhere = [r for r in neg if (r["region"] or "No store (app and social)") != region and theme in r["final"]["themes"]]
                total_out = sum(v for k, v in total_by_region.items() if k != region)
                rate_in = len(ids) / max(total_in, 1)
                rate_out = len(elsewhere) / max(total_out, 1)
                ratio = rate_in / max(rate_out, 1 / max(total_out, 1))
                if ratio < min_ratio or (len(stores) < 2 and region != "No store (app and social)"):
                    continue
            candidates.append({"brand": brand, "themes": [theme], "region": region, "ids": ids, "items": items,
                               "stores": stores, "ratio": ratio,
                               "score": len(ids) * (math.log(1 + ratio) if ratio else 0.7)})
        accepted = []
        for c in sorted(candidates, key=lambda c: (c["region"] == "All regions", -c["score"])):
            twin = next((a for a in accepted if len(a["ids"] & c["ids"]) / len(a["ids"] | c["ids"]) >= 0.5), None)
            if twin:
                if twin["region"] == c["region"]:
                    twin["themes"] = sorted(set(twin["themes"]) | set(c["themes"]))
                    for it in c["items"]:
                        if it["review_id"] not in twin["ids"]:
                            twin["items"].append(it)
                            twin["ids"].add(it["review_id"])
                    twin["stores"] |= c["stores"]
                continue
            accepted.append(c)
        patterns += accepted
    return sorted(patterns, key=lambda c: -c["score"])[:top]


def find_praise(records: list[dict], min_items: int = 2) -> list[dict]:
    by_store = defaultdict(list)
    for r in records:
        if r["agent_labels"].get("praise") and r["final"]["sentiment"] in ("Positive", "Mixed") and r["store_id"]:
            by_store[r["store_id"]].append(r)
    return [{"store_id": s, "items": rs} for s, rs in by_store.items() if len(rs) >= min_items]


def analyst_message(p: dict, kind: str = "complaint", team: str | None = None) -> str:
    items = sorted(p["items"], key=lambda r: r["date"])
    months = Counter(_month(r["date"]) for r in items)
    products = Counter(r["agent_labels"]["product"] for r in items if r["agent_labels"].get("product"))
    cities = Counter(f"{r['city']} {r['store_id']}" for r in items if r["store_id"])
    lines = [
        f"PATTERN TYPE: {kind}",
        f"BRAND: {items[0]['brand']}",
        f"THEMES: {'; '.join(p.get('themes', ['Staff and service']))}",
        f"PLACE: {p.get('region') or items[0]['region']}",
        f"STORES: {len({r['store_id'] for r in items if r['store_id']})} ({', '.join(cities)})",
        f"ITEMS: {len(items)} reviews; by month: " + ", ".join(f"{m}: {n}" for m, n in sorted(months.items())),
        f"FIRST SEEN: {items[0]['date']}",
    ]
    if p.get("ratio"):
        lines.append(f"RATE COMPARED WITH OTHER REGIONS: {p['ratio']:.1f} times higher")
    if products:
        top, n = products.most_common(1)[0]
        lines.append(f"MOST COMMON PRODUCT: {top} ({n} of {len(items)}); all products named: "
                     + ", ".join(f"{k} ({v})" for k, v in products.most_common()))
    if team:
        lines.append(f"TEAM: {team}")
    lines.append("EVIDENCE:")
    for r in items:
        lines.append(f"- {r['review_id']} | {r['date']} | {r['store_id'] or '-'} {r['city'] or ''} | {r['source']} | "
                     f"rating {r['rating'] or '-'} | {r['final']['sentiment']} | product {r['agent_labels'].get('product') or '-'} | "
                     f"\"{r['agent_labels']['evidence'] or r['agent_labels']['summary']}\"")
    return "\n".join(lines)


def send_praise_alert(rec: dict) -> dict:
    """Push one praise card to the alert channel (ntfy on stage, a Teams card in production)."""
    from alerts import send_alert
    return send_alert(f"Praise for the {rec['team']} ({rec.get('city') or ''})",
                      [("Reviews", ", ".join(rec["evidence_ids"])), ("Named", "; ".join(rec["named"]))],
                      " | ".join(q for q in rec["quotes"] if q)[:600], urgent=False)


def send_existing_praise(lake: Lake) -> list[dict]:
    """Round 3: send the praise cards already found, without running theme detection again."""
    sent = []
    for rec in lake.read_all("insights", "praise/"):
        rec["alert"] = send_praise_alert(rec)
        lake.put_json("insights", f"praise/{rec['praise_id']}.json", rec)
        lake.audit("praise_sent", praise_id=rec["praise_id"], channel=rec["alert"]["channel"])
        sent.append(rec)
    if not sent:
        print("No praise cards yet: run python 04_detect_themes.py first.")
    return sent


def detect_themes(lake: Lake, top: int = 4, notify_praise: bool = False) -> dict:
    records = lake.read_all("curated", "labeled/")
    if not records:
        print("No labeled records yet. Run 03_run_batch.py first.")
        return {}
    stores = load_store_master(lake)
    patterns = find_patterns(records, top=top)
    praise = find_praise(records)
    print(f"{len(records)} labeled records | {len(patterns)} complaint patterns | {len(praise)} praise patterns")

    def explain(p):
        reply = ask_agent(ANALYST, analyst_message(p))
        return p, parse_contract(reply["text"], INSIGHT_KEYS), reply

    with ThreadPoolExecutor(max_workers=4) as pool:
        explained = list(pool.map(explain, patterns))

    old_actions = {a["insight_id"]: a for a in lake.read_all("insights", "actions/")}
    for f in lake.list("insights", "cards/"):
        lake.delete("insights", f)
    cards = []
    for n, (p, card, reply) in enumerate(explained, 1):
        ins_id = f"INS-{n:03d}"
        region_recs = [r for r in records if r["brand"] == p["brand"] and (p["region"] == "All regions" or r["region"] == p["region"])]
        ratings = [float(r["rating"]) for r in region_recs if r["rating"] not in (None, "")]
        due_days = int("".join(ch for ch in card.get("DUE IN DAYS", "14") if ch.isdigit()) or 14)
        record = {
            "insight_id": ins_id, "kind": "complaint", "brand": p["brand"], "title": card.get("INSIGHT", "(no title)"),
            "what": card.get("WHAT"), "where": card.get("WHERE"), "since": card.get("SINCE"),
            "likely_cause": card.get("LIKELY CAUSE"), "evidence_ids": sorted(p["ids"]),
            "themes": p["themes"], "region": p["region"], "store_ids": sorted(p["stores"]),
            "stats": {"items": len(p["ids"]), "stores": len(p["stores"]), "ratio_vs_elsewhere": round(p["ratio"], 1) if p["ratio"] else None,
                      "by_month": dict(Counter(_month(r["date"]) for r in p["items"]))},
            "action": {"text": card.get("ACTION"), "owner": card.get("OWNER"), "due_in_days": due_days,
                       "measure": card.get("MEASURE")},
            "baseline": {"negative_items": len(p["ids"]), "region_reviews": len(region_recs),
                         "region_avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
                         "captured_at": now_iso()},
            "analyst": {"ref": ANALYST, "tokens": reply["tokens"], "response_id": reply["response_id"]},
            "created_at": now_iso(),
        }
        lake.put_json("insights", f"cards/{ins_id}.json", record)
        prev = old_actions.get(ins_id)
        if not prev or prev.get("title") != record["title"] or prev.get("status") == "proposed":
            lake.put_json("insights", f"actions/ACT-{n:03d}.json", {
                "action_id": f"ACT-{n:03d}", "insight_id": ins_id, "title": record["title"], "action": card.get("ACTION"),
                "owner": card.get("OWNER"), "due_date": (now() + dt.timedelta(days=due_days)).date().isoformat(),
                "measure": card.get("MEASURE"), "baseline": record["baseline"], "status": "proposed",
                "production_equivalent": "Dataverse action row, Planner task in Teams"})
        cards.append(record)
        lake.audit("insight_created", insight_id=ins_id, title=record["title"], evidence=record["evidence_ids"])

    from alerts import send_alert
    praise_cards = []
    for pr in praise:
        store = stores.get(pr["store_id"], {})
        team = store.get("store_team") or pr["store_id"]
        pr["themes"] = ["Staff and service"]
        reply = ask_agent(ANALYST, analyst_message(pr, kind="praise", team=f"{team}, {store.get('store_name', '')}"))
        card = parse_contract(reply["text"], INSIGHT_KEYS)
        rec = {"praise_id": f"PRA-{pr['store_id']}", "kind": "praise", "store_id": pr["store_id"],
               "store_name": store.get("store_name"), "city": store.get("city"), "team": team,
               "brand": store.get("brand", "Bookstar Coffee"), "title": card.get("INSIGHT"), "what": card.get("WHAT"),
               "evidence_ids": sorted(r["review_id"] for r in pr["items"]),
               "quotes": [r["agent_labels"]["evidence"] for r in pr["items"]],
               "named": sorted({r["agent_labels"]["praise"] for r in pr["items"]}),
               "routed_to": [f"Store team: {team}", store.get("district_manager_role", "District manager")],
               "delivery": "Teams card at shift start; read out at the huddle", "created_at": now_iso()}
        if notify_praise:
            rec["alert"] = send_praise_alert(rec)
        lake.put_json("insights", f"praise/{rec['praise_id']}.json", rec)
        lake.audit("praise_routed", praise_id=rec["praise_id"], to=rec["routed_to"], evidence=rec["evidence_ids"])
        praise_cards.append(rec)

    for c in cards:
        print(f"\n[{c['insight_id']}] {c['title']}\n  What:   {c['what']}\n  Where:  {c['where']}\n  Since:  {c['since']}"
              f"\n  Cause:  {c['likely_cause']}\n  Action: {c['action']['text']} | owner {c['action']['owner']} | "
              f"due in {c['action']['due_in_days']} days\n  Measure:{' ' + str(c['action']['measure'])}\n  Evidence: {', '.join(c['evidence_ids'])}")
    for p in praise_cards:
        print(f"\n[{p['praise_id']}] {p['title']}\n  Routed to: {', '.join(p['routed_to'])}\n  Evidence: {', '.join(p['evidence_ids'])}")
    return {"cards": cards, "praise": praise_cards}
