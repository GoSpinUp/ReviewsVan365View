"""C5 Measure: a one-page HTML dashboard built from the lake (Power BI on Fabric in production).

Writes out/dashboard.html locally and reports/dashboard.html in the lake. Open it in a browser on stage.
"""
from __future__ import annotations

import html
import statistics
from collections import Counter, defaultdict

from common import OUT_DIR, THEMES, Lake, now_iso

CSS = """
body{font-family:Segoe UI,Inter,Arial,sans-serif;margin:0;background:#F5F6F2;color:#0F2236}
header{background:#0F2236;color:#F5F6F2;padding:28px 40px}header h1{margin:0;font-size:30px}
header p{margin:6px 0 0;color:#C3D2E2}main{padding:28px 40px;display:grid;gap:28px}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:14px}
.tile{background:#FCFCFA;border:1px solid #C9D3DD;border-radius:12px;padding:16px}
.tile b{display:block;font-size:30px;color:#C2410C}.tile span{color:#3E4A5A;font-size:14px}
section{background:#FCFCFA;border:1px solid #C9D3DD;border-radius:12px;padding:20px 24px}
h2{margin:0 0 12px;font-size:20px}table{border-collapse:collapse;width:100%;font-size:14px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid #E6ECF2;vertical-align:top}th{color:#1F5FA8}
.heat td.n{text-align:center;font-weight:600}.card{border-left:6px solid #C2410C;padding:8px 14px;margin:10px 0;background:#F5F6F2}
.card h3{margin:0 0 6px;font-size:16px}.muted{color:#3E4A5A;font-size:13px}.ok{color:#1d7a4a;font-weight:600}
.bad{color:#b42318;font-weight:600}.pill{display:inline-block;background:#E6ECF2;border-radius:10px;padding:1px 8px;margin:1px;font-size:12px}
"""


def _e(x) -> str:
    return html.escape("" if x is None else str(x))


def _baseline(b: dict) -> str:
    rating = f", average rating {b['region_avg_rating']}" if b.get("region_avg_rating") is not None else ""
    return f"{b['negative_items']} negative of {b['region_reviews']} reviews in the area{rating}, captured {b['captured_at'][:10]}"


def _val(v) -> str:
    return f"{v:.0%}" if isinstance(v, float) else ("-" if v is None else str(v))


def build_dashboard(lake: Lake) -> str:
    recs = lake.read_all("curated", "labeled/")
    cards = lake.read_all("insights", "cards/")
    praise = lake.read_all("insights", "praise/")
    actions = {a["insight_id"]: a for a in lake.read_all("insights", "actions/")}
    cases = lake.read_all("cases", "open/") + lake.read_all("cases", "closed/")
    incidents = lake.read_all("cases", "incidents/")
    replies = [d for f in ("pending/", "approved/", "posted/", "rejected/") for d in lake.read_all("replies", f)]
    scorecard = lake.get_json("reports", "scorecard.json") if lake.exists("reports", "scorecard.json") else None

    alert_secs = [c["seconds_from_batch_start_to_alert"] for c in cases if c.get("seconds_from_batch_start_to_alert") is not None]
    tiles = [
        (len(recs), "feedback items labeled"),
        (len({r['source'] for r in recs}), "sources in one place"),
        (", ".join(sorted({r['final']['language'] or '?' for r in recs})), "languages"),
        (len(cases), "Critical cases, none drafted"),
        (f"{statistics.median(alert_secs):.0f} s" if alert_secs else "-", "median time to alert (target 15 min)"),
        (sum(1 for d in replies if d["status"] == "pending_approval"), "drafts waiting for a human"),
        (sum(1 for d in replies if d["status"] == "blocked_by_policy_check"), "drafts blocked by policy checks"),
        (sum(1 for r in recs if r["final"]["injection"]), "hidden instructions flagged and ignored"),
        (len(cards), "insight cards with an owner"),
        (len(praise), "praise cards routed to teams"),
    ]
    out = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>Bookstar customer voice</title><style>{CSS}</style></head><body>",
           "<header><h1>Bookstar Coffee: one customer voice</h1>",
           f"<p>Pilot build on Azure Blob Storage and Microsoft Foundry. Fictional company, synthetic data. Generated {_e(now_iso())}.</p></header><main>",
           "<div class='tiles'>" + "".join(f"<div class='tile'><b>{_e(v)}</b><span>{_e(l)}</span></div>" for v, l in tiles) + "</div>"]

    # themes by region (negative or mixed)
    regions = sorted({r["region"] or "No store (app and social)" for r in recs})
    grid = defaultdict(int)
    for r in recs:
        if r["final"]["sentiment"] in ("Negative", "Mixed"):
            for t in r["final"]["themes"]:
                grid[(t, r["region"] or "No store (app and social)")] += 1
    peak = max(grid.values() or [1])
    rows = []
    for t in THEMES:
        cells = []
        for g in regions:
            n = grid.get((t, g), 0)
            shade = int(235 - 140 * n / peak)
            cells.append(f"<td class='n' style='background:rgb(255,{shade},{max(shade-60,0)})'>{n}</td>" if n else "<td class='n'></td>")
        rows.append(f"<tr><td>{_e(t)}</td>{''.join(cells)}</tr>")
    out.append("<section><h2>C2 Understand: negative and mixed feedback by theme and region</h2><table class='heat'><tr><th>Theme</th>"
               + "".join(f"<th>{_e(g)}</th>" for g in regions) + "</tr>" + "".join(rows) + "</table></section>")

    # insight cards and actions
    body = []
    for c in cards:
        a = actions.get(c["insight_id"], {})
        body.append(f"<div class='card'><h3>{_e(c['insight_id'])}: {_e(c['title'])}</h3><div>{_e(c['what'])}</div>"
                    f"<div class='muted'>Where: {_e(c['where'])} | Since: {_e(c['since'])} | Evidence: {_e(', '.join(c['evidence_ids']))}</div>"
                    f"<div class='muted'>Likely cause: {_e(c['likely_cause'])}</div>"
                    f"<div><b>Action</b> {_e(c['action']['text'])} | owner {_e(c['action']['owner'])} | "
                    f"<span class='pill'>{_e(a.get('status', 'proposed'))}</span> due {_e(a.get('due_date', '-'))}</div>"
                    f"<div class='muted'>Measure at day 60: {_e(c['action']['measure'])} | baseline: {_e(_baseline(c['baseline']))}</div></div>")
    for p in praise:
        body.append(f"<div class='card' style='border-left-color:#1F5FA8'><h3>{_e(p['praise_id'])}: {_e(p['title'])}</h3>"
                    f"<div class='muted'>Named: {_e('; '.join(p['named']))} | Evidence: {_e(', '.join(p['evidence_ids']))} | "
                    f"Routed to: {_e(', '.join(p['routed_to']))}</div></div>")
    out.append("<section><h2>C4 Act: insights with an owner, praise routed to the team</h2>" + ("".join(body) or "<p>None yet.</p>") + "</section>")

    # critical cases and incidents
    rows = "".join(f"<tr><td>{_e(c['case_id'])}</td><td>{_e(c.get('store_name') or c.get('source'))}</td><td>{_e(c['category'])}</td>"
                   f"<td>{_e('; '.join(c['why_critical']))}</td><td>{_e(c['owner'])}</td><td>{_e(', '.join(c['notified']))}</td>"
                   f"<td>{_e(c['alert']['status'])}</td><td>{_e(c['status'])}</td><td>{_e(c.get('incident_id') or '')}</td></tr>" for c in cases)
    inc = "".join(f"<li><b>{_e(i['incident_id'])}</b>: {len(i['items'])} reviews at {_e(i['store_name'])}; lead {_e(i['incident_lead'])}; "
                  f"{_e('; '.join(i['actions']))}</li>" for i in incidents)
    out.append("<section><h2>C3 Respond: Critical path (never drafted, a named human owns it)</h2><table><tr><th>Case</th><th>Store</th>"
               "<th>Category</th><th>Why Critical</th><th>Owner</th><th>Notified</th><th>Alert</th><th>Status</th><th>Incident</th></tr>"
               + (rows or "<tr><td colspan='9'>No Critical cases.</td></tr>") + "</table>" + (f"<ul>{inc}</ul>" if inc else "") + "</section>")

    # reply queue
    by = Counter((d["status"], (d.get("approvers") or ["-"])[0]) for d in replies)
    rows = "".join(f"<tr><td>{_e(s)}</td><td>{_e(a)}</td><td>{n}</td></tr>" for (s, a), n in sorted(by.items()))
    blocked = "".join(f"<li>{_e(d['review_id'])}: {_e(', '.join(d['policy_problems']))}</li>" for d in replies if d["policy_problems"])
    out.append("<section><h2>C3 Respond: reply queue (a human approves every reply)</h2><table><tr><th>Status</th><th>First approver</th>"
               "<th>Drafts</th></tr>" + (rows or "<tr><td colspan='3'>Empty.</td></tr>") + "</table>"
               + (f"<p class='muted'>Blocked by the policy check:</p><ul>{blocked}</ul>" if blocked else "") + "</section>")

    # measure baseline
    reg = defaultdict(list)
    for r in recs:
        reg[(r["brand"], r["region"] or "No store (app and social)")].append(r)
    rows = []
    for (brand, g), rs in sorted(reg.items()):
        ratings = [float(r["rating"]) for r in rs if r["rating"] not in (None, "")]
        neg = sum(1 for r in rs if r["final"]["sentiment"] == "Negative")
        rows.append(f"<tr><td>{_e(brand)}</td><td>{_e(g)}</td><td>{len(rs)}</td><td>{(sum(ratings)/len(ratings)):.2f}</td>"
                    f"<td>{100*neg/len(rs):.0f}%</td></tr>" if ratings else
                    f"<tr><td>{_e(brand)}</td><td>{_e(g)}</td><td>{len(rs)}</td><td>-</td><td>{100*neg/len(rs):.0f}%</td></tr>")
    out.append("<section><h2>C5 Measure: baseline for the 60-day check</h2><p class='muted'>Each accepted action is measured 60 days "
               "after it closes, against regions that had no action.</p><table><tr><th>Brand</th><th>Region</th><th>Reviews</th>"
               "<th>Average rating</th><th>Negative</th></tr>" + "".join(rows) + "</table></section>")

    if scorecard:
        rows = "".join(f"<tr><td>{_e(k)}</td><td>{_val(v.get('value'))}</td><td>{_val(v.get('bar')) if v.get('bar') else ''}</td>"
                       f"<td class='{'ok' if v.get('pass') else ('bad' if v.get('pass') is False else '')}'>"
                       f"{'pass' if v.get('pass') else ('fail' if v.get('pass') is False else '')}</td></tr>"
                       for k, v in scorecard.get("metrics", {}).items())
        stories = "".join(f"<tr><td>{_e(k)}</td><td class='{'ok' if v['found'] else 'bad'}'>{'found' if v['found'] else 'missed'}</td>"
                          f"<td>{_e(v['detail'])}</td></tr>" for k, v in scorecard.get("stories", {}).items())
        out.append("<section><h2>Quality: accuracy per label against the answer key</h2><table><tr><th>Check</th><th>Value</th><th>Bar</th>"
                   f"<th></th></tr>{rows}</table><h2 style='margin-top:18px'>The four seeded stories</h2><table><tr><th>Story</th>"
                   f"<th>Result</th><th>Evidence</th></tr>{stories}</table></section>")

    out.append("<section class='muted'>Pilot build: Blob containers stand in for OneLake (landing, curated, insights), Dataverse (replies, "
               "audit), Dynamics 365 Customer Service (cases) and Power BI (this page). See docs/ARCHITECTURE.md.</section></main></body></html>")
    page = "\n".join(out)
    OUT_DIR.mkdir(exist_ok=True)
    (OUT_DIR / "dashboard.html").write_text(page, encoding="utf-8")
    lake.put_text("reports", "dashboard.html", page, "text/html; charset=utf-8")
    return str(OUT_DIR / "dashboard.html")
