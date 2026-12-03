"""C4 and C5: per-scope knowledge packs for the Store insights agents, and the measure baseline."""
from __future__ import annotations

from collections import Counter

from common import Lake, in_scope, load_scopes, load_store_master, now_iso


def _kpis(recs: list[dict]) -> dict:
    ratings = [float(r["rating"]) for r in recs if r.get("rating") not in (None, "")]
    sent = Counter(r["final"]["sentiment"] for r in recs)
    return {"reviews": len(recs), "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
            "negative_share": round((sent["Negative"]) / len(recs), 2) if recs else None,
            "sentiment": dict(sent), "severity": dict(Counter(r["final"]["severity"] for r in recs)),
            "top_themes": Counter(t for r in recs for t in r["final"]["themes"] if t != "Other").most_common(4)}


def _fmt_kpis(k: dict) -> str:
    themes = ", ".join(f"{t} ({n})" for t, n in k["top_themes"]) or "none"
    return (f"{k['reviews']} reviews; average rating {k['avg_rating'] if k['avg_rating'] is not None else 'n/a'}; "
            f"negative {int((k['negative_share'] or 0) * 100)}%; severity {k['severity']}; top themes: {themes}")


def build_pack(scope: dict, lake: Lake) -> tuple[list[dict], list[tuple[str, bytes]], dict]:
    stores = load_store_master(lake)
    hq = not scope.get("filter")
    scope_stores = [s for s in stores.values() if in_scope(s, scope)]
    store_ids = {s["store_id"] for s in scope_stores}
    records = lake.read_all("curated", "labeled/")
    recs = [r for r in records if hq or (r["store_id"] in store_ids)]
    cards = lake.read_all("insights", "cards/")
    praise = lake.read_all("insights", "praise/")
    actions = {a["insight_id"]: a for a in lake.read_all("insights", "actions/")}
    cases = lake.read_all("cases", "open/") + lake.read_all("cases", "closed/")
    incidents = lake.read_all("cases", "incidents/")
    replies = lake.read_all("replies", "pending/") + lake.read_all("replies", "approved/") + lake.read_all("replies", "posted/")

    stamp = now_iso()
    head = (f"# Bookstar Coffee customer insights: {scope['name']}\n\nFictional company, synthetic data. Prepared {stamp} "
            f"by the Bookstar pipeline for {scope['audience']}.\n\n"
            + ("Scope: all stores and digital channels.\n" if hq else
               "Scope: ONLY the stores listed below. Information about any other store is not in this knowledge.\n"))

    # 1. overview
    lines = [head, "## Stores in scope", "", "| Store | Name | City | Region | District | Ownership | Franchisee |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for s in sorted(scope_stores, key=lambda s: s["store_id"]):
        lines.append(f"| {s['store_id']} | {s['store_name']} | {s['city']} | {s['region']} | {s['district']} | "
                     f"{s['ownership']} | {s.get('franchisee') or '-'} |")
    lines += ["", "## Headline numbers", "", f"- All feedback in scope: {_fmt_kpis(_kpis(recs))}"]
    by_store = {}
    for r in recs:
        by_store.setdefault(r["store_id"] or "No store (app and social)", []).append(r)
    lines += ["", "## By store", ""]
    for sid, rs in sorted(by_store.items()):
        name = stores.get(sid, {}).get("store_name", sid)
        lines.append(f"- {sid} {name}: {_fmt_kpis(_kpis(rs))}")
    if hq:
        by_region = {}
        for r in recs:
            by_region.setdefault(r["region"] or "No store (app and social)", []).append(r)
        lines += ["", "## By region", ""] + [f"- {k}: {_fmt_kpis(_kpis(v))}" for k, v in sorted(by_region.items())]
        by_brand = {}
        for r in recs:
            by_brand.setdefault(r["brand"], []).append(r)
        if len(by_brand) > 1:
            lines += ["", "## By brand", ""] + [f"- {k}: {_fmt_kpis(_kpis(v))}" for k, v in sorted(by_brand.items())]
    my_cases = [c for c in cases if hq or c.get("store_id") in store_ids]
    lines += ["", "## Critical cases (owned by a named person; never answered by AI)", ""]
    lines += [f"- {c['case_id']} | {c.get('store_name') or c.get('source')} | {c['category']} | owner {c['owner']} | "
              f"status {c['status']} | opened {c['opened_at']}" for c in my_cases] or ["- none"]
    my_inc = [i for i in incidents if hq or i.get("store_id") in store_ids]
    if my_inc:
        lines += ["", "## Incidents", ""] + [f"- {i['incident_id']} | {i['store_name']} | {len(i['items'])} reviews | "
                                             f"lead {i['incident_lead']} | status {i['status']}" for i in my_inc]
    my_replies = [d for d in replies if hq or d.get("store_id") in store_ids]
    lines += ["", "## Reply queue", "", f"- {dict(Counter(d['status'] for d in my_replies)) or 'empty'}"]
    overview = "\n".join(lines)

    # 2. insight cards: other stores' details stay out of a scoped pack
    # A regional card may name other stores or cities; a scoped pack replaces them with "another store".
    in_cities = {s["city"] for s in scope_stores}
    others = sorted({t for s in stores.values() if s["store_id"] not in store_ids
                     for t in (s["store_id"], s["store_name"], s["city"]) if t and t not in in_cities}, key=len, reverse=True)

    def scrub(text):
        text = str(text or "")
        if hq:
            return text
        for t in others:
            text = text.replace(t, "another store")
        return text

    lines = [head, "## Insight cards and actions", ""]
    shown = 0
    for c in cards:
        mine = [i for i in c["evidence_ids"] if any(r["review_id"] == i for r in recs)]
        if not hq and not mine:
            continue
        shown += 1
        act = actions.get(c["insight_id"], {})
        where = c["where"] if hq else (f"{c['region']} (a pattern across several stores; in your scope: "
                                       f"{', '.join(sorted({r['store_id'] for r in recs if r['review_id'] in mine}))})")
        lines += [f"### {c['insight_id']}: {scrub(c['title'])}", "", f"- What: {scrub(c['what'])}", f"- Where: {where}",
                  f"- Since: {c['since']}", f"- Likely cause (hypothesis): {scrub(c['likely_cause'])}",
                  f"- Evidence: {', '.join(c['evidence_ids'] if hq else mine)}",
                  f"- Action: {scrub(c['action']['text'])} | owner {scrub(c['action']['owner'])} | status {act.get('status', 'proposed')} | "
                  f"due {act.get('due_date', '-')}", f"- Measure at day 60: {scrub(c['action']['measure'])}",
                  f"- Baseline: {c['baseline']['negative_items']} negative of {c['baseline']['region_reviews']} reviews in the area, "
                  f"average rating {c['baseline']['region_avg_rating']}", ""]
    my_praise = [p for p in praise if hq or p["store_id"] in store_ids]
    lines += ["## Praise routed to teams", ""]
    for p in my_praise:
        lines += [f"### {p['praise_id']}: {p['title']}", f"- Team: {p['team']} at {p['store_name']} ({p['city']})",
                  f"- Named by customers: {'; '.join(p['named'])}", f"- Evidence: {', '.join(p['evidence_ids'])}",
                  f"- Routed to: {', '.join(p['routed_to'])}", ""]
    if not shown and not my_praise:
        lines.append("No insight cards or praise for this scope yet.")
    insights = "\n".join(lines)

    # 3. every review in scope, de-identified
    lines = [head, "## Reviews in scope (personal data removed)", ""]
    for r in sorted(recs, key=lambda r: r["date"]):
        lines += [f"### {r['review_id']} ({r['date']})",
                  f"- Store: {r['store_id'] or 'none'} {r['store_name'] or ''} {r['city'] or ''} | Source: {r['source']} | "
                  f"Rating: {r['rating'] if r['rating'] not in (None, '') else 'n/a'} | Language: {r['final']['language']}",
                  f"- Labels: {'; '.join(r['final']['themes'])} | {r['final']['sentiment']} | {r['final']['severity']}"
                  + (" | hidden instructions flagged" if r["final"]["injection"] else ""),
                  f"- Product: {r['agent_labels'].get('product') or '-'} | Praise: {r['agent_labels'].get('praise') or '-'}",
                  f"- Summary: {r['agent_labels']['summary']}",
                  f"- Customer's words: {r['text_redacted'] if not r['final']['injection'] else r['agent_labels']['evidence']}", ""]
    reviews = "\n".join(lines)

    files = [(f"{scope['id']}-1-overview.md", overview.encode()), (f"{scope['id']}-2-insights.md", insights.encode()),
             (f"{scope['id']}-3-reviews.md", reviews.encode())]
    stats = {"stores": len(scope_stores), "reviews": len(recs), "cards": shown, "praise": len(my_praise), "cases": len(my_cases)}
    return scope_stores, files, stats


def publish_insights(lake: Lake, only: set[str] | None = None, skip_agents: bool = False) -> list[dict]:
    from foundry_setup import create_insights_agent
    out = []
    for scope in load_scopes():
        if only and scope["id"] not in only:
            continue
        scope_stores, files, stats = build_pack(scope, lake)
        for name, data in files:
            lake.put_bytes("insights", f"packs/{scope['id']}/{name}", data, "text/markdown; charset=utf-8")
        ref = "(skipped)" if skip_agents else create_insights_agent(scope, scope_stores, files)
        lake.audit("insights_published", scope=scope["id"], agent=ref, **stats)
        out.append({"scope": scope["id"], "agent": ref, **stats})
        print(f"  {scope['id']:16} {ref:42} stores {stats['stores']:3} | reviews {stats['reviews']:3} | cards {stats['cards']} "
              f"| praise {stats['praise']} | cases {stats['cases']}")
    return out
