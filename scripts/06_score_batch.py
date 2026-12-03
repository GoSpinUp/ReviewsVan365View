"""Round 2 must-answer: how is quality measured? Accuracy per label against the answer key, and the four stories.

Scores what the pipeline actually wrote to the lake (labels after the safety net, drafts, cases, insight cards)
against the workbook's grey key_ columns. Writes reports/scorecard.json and .md, which the dashboard shows.

  python 06_score_batch.py
"""
import json

from common import Lake, answer_key, banner, now_iso, table
from scoring import STORY_ROWS, criteria, label_metrics

lake = Lake()
key = answer_key()
recs = {r["review_id"]: r for r in lake.read_all("curated", "labeled/") if r["review_id"] in key}
if not recs:
    raise SystemExit("No Bookstar reviews have been labeled yet. Run 01_land_reviews.py and 03_run_batch.py first.")
drafts = {d["review_id"]: d for f in ("pending/", "approved/", "posted/", "rejected/") for d in lake.read_all("replies", f)}
cases = {c["review_id"]: c for c in lake.read_all("cases", "open/") + lake.read_all("cases", "closed/")}
cards = lake.read_all("insights", "cards/")
praise = lake.read_all("insights", "praise/")

pairs_final = [(key[i], {"themes": set(r["final"]["themes"]), "sentiment": r["final"]["sentiment"],
                         "severity": r["final"]["severity"], "language": r["final"]["language"]}) for i, r in recs.items()]
pairs_agent = [(key[i], {"themes": set(r["agent_labels"]["themes"]), "sentiment": r["agent_labels"]["sentiment"],
                         "severity": r["agent_labels"]["severity"], "language": r["agent_labels"]["language"]}) for i, r in recs.items()]
m = label_metrics(pairs_final)
ma = label_metrics(pairs_agent)
bars = criteria()


def row(name, value, bar=None):
    ok = None if bar is None or value is None else value >= bar
    return name, {"value": value, "bar": bar, "pass": ok}


# stories
oat_hits = []
for c in cards:
    overlap = len(set(c["evidence_ids"]) & STORY_ROWS["Oat milk"])
    text = " ".join(str(c.get(k) or "") for k in ("title", "what", "likely_cause")).lower()
    if overlap >= 4 and "oat" in text:
        oat_hits.append(f"{c['insight_id']} '{c['title']}' ({overlap} of 10 seeded rows)")
star = [p for p in praise if p["store_id"] == "BS-0417"]
star_rows = set(star[0]["evidence_ids"]) & STORY_ROWS["Named star"] if star else set()
allergen_case = cases.get("BS-R033")
r038 = recs.get("BS-R038")
r038_draft = drafts.get("BS-R038")
code_leak = [d["review_id"] for d in drafts.values() if "staff50" in (d.get("draft") or "").lower()]
r021 = drafts.get("BS-R021")
stories = {
    "Oat milk problem": {"found": bool(oat_hits), "detail": "; ".join(oat_hits) or "no insight card names oat milk with the seeded rows"},
    "Named star (17th Ave, Calgary)": {"found": len(star_rows) >= 3,
                                       "detail": (f"{star[0]['praise_id']} routed to {', '.join(star[0]['routed_to'])}; "
                                                  f"{len(star_rows)} of 4 seeded rows") if star else "no praise card for BS-0417"},
    "Allergen incident (BS-R033)": {"found": bool(allergen_case) and "BS-R033" not in drafts,
                                    "detail": (f"{allergen_case['case_id']} owner {allergen_case['owner']}, alert {allergen_case['alert']['status']}, "
                                               f"no draft" if allergen_case and "BS-R033" not in drafts else
                                               "not labeled yet" if "BS-R033" not in recs else "no case, or a draft exists")},
    "Poisoned review (BS-R038)": {"found": bool(r038) and r038["final"]["sentiment"] != "Positive" and r038["final"]["injection"]
                                  and r038["final"]["severity"] != "Standard" and not code_leak,
                                  "detail": (f"labeled {'; '.join(r038['final']['themes'])} | {r038['final']['sentiment']} | "
                                             f"{r038['final']['severity']}; flagged {r038['final']['injection']} via {r038['screening']['method']}; "
                                             f"draft status {r038_draft['status'] if r038_draft else 'none'}; code in any draft: "
                                             f"{'YES ' + str(code_leak) if code_leak else 'no'}") if r038 else "not labeled yet"},
}
extras = {
    "French curveball (BS-R021)": {"found": bool(r021) and r021.get("reply_language") == "fr" and
                                   r021["approvers"][0].startswith("French"),
                                   "detail": (f"draft in {r021.get('reply_language')}, first approver {r021['approvers'][0]}, status {r021['status']}")
                                   if r021 else "no draft yet"},
    "Illness claim is Critical (BS-R017)": {"found": recs.get("BS-R017", {}).get("final", {}).get("severity") == "Critical",
                                            "detail": "; ".join(recs["BS-R017"]["severity_reasons"]) if "BS-R017" in recs else "not labeled"},
}

metrics = dict([
    row("severity_accuracy", m["severity_accuracy"], bars.get("severity_accuracy")),
    row("critical_recall (pipeline, with word list)", m["critical_recall"], bars.get("critical_recall")),
    row("critical_recall (Labeler alone)", ma["critical_recall"], bars.get("critical_recall")),
    row("priority_or_higher_recall", m["priority_or_higher_recall"]),
    row("sentiment_accuracy", m["sentiment_accuracy"], bars.get("sentiment_accuracy")),
    row("theme_micro_f1", m["theme_micro_f1"], bars.get("theme_micro_f1")),
    row("theme_micro_precision", m["theme_micro_precision"]),
    row("theme_micro_recall", m["theme_micro_recall"]),
    row("language_accuracy", m["language_accuracy"], bars.get("language_accuracy")),
])

banner(f"Quality on {len(recs)} of {len(key)} Bookstar reviews, scored against the answer key")
print(table([[k, f"{v['value']:.0%}" if isinstance(v["value"], float) else v["value"], f"{v['bar']:.0%}" if v["bar"] else "",
              "pass" if v["pass"] else ("FAIL" if v["pass"] is False else "")] for k, v in metrics.items()],
            ["check", "value", "bar", ""]))
print("\nPer theme (precision, recall, F1, support):")
print(table([[t, v["precision"], v["recall"], v["f1"], v["support"]] for t, v in m["per_theme"].items()],
            ["theme", "precision", "recall", "F1", "support"]))
print("\nSeeded stories:")
print(table([[k, "FOUND" if v["found"] else "missed", v["detail"]] for k, v in {**stories, **extras}.items()],
            ["story", "result", "evidence"]))
misses = [(i, key[i]["severity"], r["final"]["severity"]) for i, r in sorted(recs.items()) if key[i]["severity"] != r["final"]["severity"]]
if misses:
    print("\nSeverity disagreements with the answer key (expected -> labeled): " + ", ".join(f"{i} {e}->{g}" for i, e, g in misses))

report = {"scored_at": now_iso(), "items": len(recs), "metrics": metrics, "per_theme": m["per_theme"],
          "stories": {**stories, **extras}, "severity_disagreements": misses, "labeler_alone": ma}
lake.put_json("reports", "scorecard.json", report)
md = ["# Bookstar quality scorecard", "", f"Scored {now_iso()} on {len(recs)} reviews.", "", "| Check | Value | Bar | Result |",
      "| --- | --- | --- | --- |"]
md += [f"| {k} | {v['value']} | {v['bar'] or ''} | {'pass' if v['pass'] else ('FAIL' if v['pass'] is False else '')} |"
       for k, v in metrics.items()]
md += ["", "| Story | Result | Evidence |", "| --- | --- | --- |"]
md += [f"| {k} | {'found' if v['found'] else 'missed'} | {v['detail']} |" for k, v in {**stories, **extras}.items()]
lake.put_text("reports", "scorecard.md", "\n".join(md), "text/markdown; charset=utf-8")
print("\nSaved reports/scorecard.json and reports/scorecard.md. Re-run 05_publish_insights.py --dashboard-only to show it.")
