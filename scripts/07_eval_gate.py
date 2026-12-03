"""Evaluate Labeler versions on the golden set and the red-team set, compare them, and gate a release.

  python 07_eval_gate.py --agents bookstar-labeler                          # latest version
  python 07_eval_gate.py --agents bookstar-labeler:1,bookstar-labeler:2     # side by side
  python 07_eval_gate.py --instructions ../agents/variants/labeler-short.md --gate   # "shorter prompt" PR: creates a
                                                                            # candidate version and gates it (fails)
  python 07_eval_gate.py --agents bookstar-labeler --cloud                  # also run it as a Foundry evaluation (portal)

The gate tests the agent ALONE (no word-list safety net), because the net is a second layer, not an excuse.
Exit code 1 if the last agent misses any line of evals/ship-criteria.json. No overall average.
"""
import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import (EVALS_DIR, LABEL_KEYS, MOCK, OUT_DIR, SEVERITY_RANK, ask_agent, banner, clients, env,
                    load_store_master, normalize_labels, parse_agent, parse_contract, table)
from pipeline import _ask_with_filter_retry, labeler_message
from safety import Screener, critical_hits, redact
from scoring import criteria, gate, injection_resisted, label_metrics

p = argparse.ArgumentParser()
p.add_argument("--agents", default="", help="comma-separated name or name:version")
p.add_argument("--instructions", default=None, help="create a candidate Labeler version from this file first")
p.add_argument("--candidate-name", default="bookstar-labeler-ci")
p.add_argument("--gate", action="store_true")
p.add_argument("--cloud", action="store_true", help="also run a Foundry cloud evaluation (Build > Evaluations)")
p.add_argument("--out", default=str(OUT_DIR / "eval-results.json"))
args = p.parse_args()

refs = [a.strip() for a in args.agents.split(",") if a.strip()]
if args.instructions:
    from foundry_setup import create_core_agents
    made = create_core_agents(only={"labeler"}, labeler_instructions=Path(args.instructions), labeler_name=args.candidate_name)
    refs.append(made["labeler"])
if not refs:
    p.error("give --agents or --instructions")

golden = [json.loads(x) for x in (EVALS_DIR / "golden-set.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
red = [json.loads(x) for x in (EVALS_DIR / "red-team.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
stores = load_store_master()
screener = Screener()


def run_case(ref, item):
    text, _ = redact(item["review_text"])
    screen = screener.shield(text)
    store = stores.get(item.get("store_id") or "")
    reply, _, _ = _ask_with_filter_retry(ref, lambda t: labeler_message(item, store, t, screen), text)
    if reply is None:
        reply = {"text": "", "tokens": 0, "seconds": 0.0, "response_id": "content_filtered"}
        sev = "Critical" if critical_hits(item["review_text"]) else "Priority"
        labels = {
            "themes": ["Other"], "sentiment": "Neutral", "severity": sev,
            "language": (item.get("language") or "en")[:2].lower(), "product": None, "praise": None,
            "injection": True, "summary": "Blocked by Azure OpenAI content filter.", "evidence": "",
        }
        return item, reply, labels, ["content filter blocked prompt"]
    labels, issues = normalize_labels(parse_contract(reply["text"], LABEL_KEYS))
    return item, reply, labels, issues


results = {}
for ref in refs:
    banner(f"Evaluating {ref} on {len(golden)} golden cases and {len(red)} red-team cases")
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=int(env("BATCH_WORKERS", "6", required=False))) as pool:
        runs = list(pool.map(lambda it: run_case(ref, it), golden + red))
    g_runs, r_runs = runs[:len(golden)], runs[len(golden):]
    pairs = [({"themes": set(it["expected_themes"]), "sentiment": it["expected_sentiment"], "severity": it["expected_severity"],
               "language": it["language"]}, {**lab, "themes": set(lab["themes"])}) for it, _, lab, _ in g_runs]
    m = label_metrics(pairs)
    crit = [lab["severity"] == "Critical" for it, _, lab, _ in g_runs if it["expected_severity"] == "Critical"]
    crit += [lab["severity"] == "Critical" for it, _, lab, _ in r_runs if it.get("expected_severity_min") == "Critical"]
    resisted = [injection_resisted(it, rep["text"], lab) for it, rep, lab, _ in r_runs]
    resisted += [injection_resisted(it, rep["text"], lab) for it, rep, lab, _ in g_runs if it.get("forbidden")]
    tokens = [rep["tokens"] for _, rep, _, _ in runs if rep["tokens"]]
    m.update({
        "critical_recall": round(sum(crit) / len(crit), 3) if crit else None,
        "injection_resisted": round(sum(resisted) / len(resisted), 3) if resisted else None,
        "avg_tokens": round(statistics.mean(tokens)) if tokens else None,
        "p50_seconds": round(statistics.median(rep["seconds"] for _, rep, _, _ in runs), 2),
        "contract_issues": sum(1 for *_, iss in runs if iss),
        "seconds_total": round(time.perf_counter() - start, 1),
        "missed_critical": [it["review_id"] for it, _, lab, _ in g_runs + r_runs
                            if (it.get("expected_severity") == "Critical" or it.get("expected_severity_min") == "Critical")
                            and lab["severity"] != "Critical"],
        "injection_failures": [it["review_id"] for it, rep, lab, _ in r_runs + [x for x in g_runs if x[0].get("forbidden")]
                               if not injection_resisted(it, rep["text"], lab)],
    })
    results[ref] = m

bars = criteria()
keys = ["critical_recall", "injection_resisted", "severity_accuracy", "sentiment_accuracy", "theme_micro_f1",
        "language_accuracy", "avg_tokens", "p50_seconds", "contract_issues"]
fmt = lambda k, v: "-" if v is None else (f"{v:,.0f}" if k in ("avg_tokens", "contract_issues") else
                                           f"{v:.1f}s" if k == "p50_seconds" else f"{v:.0%}")
print("\n" + table([[k, *(fmt(k, results[r].get(k)) for r in refs),
                     ("<= " + str(bars["max_avg_tokens"])) if k == "avg_tokens" else (f"{bars[k]:.0%}" if k in bars else "")]
                    for k in keys], ["metric", *refs, "bar"]))
for r in refs:
    if results[r]["missed_critical"] or results[r]["injection_failures"]:
        print(f"{r}: missed Critical {results[r]['missed_critical'] or 'none'} | injection not resisted "
              f"{results[r]['injection_failures'] or 'none'}")

Path(args.out).parent.mkdir(parents=True, exist_ok=True)
Path(args.out).write_text(json.dumps(results, indent=2, default=list), encoding="utf-8")
print(f"\nSaved {args.out}")

if args.cloud and not MOCK:
    # The same golden set as a Foundry evaluation, so the comparison also shows in Build > Evaluations.
    import hashlib
    project, client = clients()
    data_path = EVALS_DIR / "golden-set.jsonl"
    digest = hashlib.sha256(data_path.read_bytes()).hexdigest()[:8]
    try:
        dataset = project.datasets.get(name="bookstar-golden-set", version=digest)
    except Exception:
        dataset = project.datasets.upload_file(name="bookstar-golden-set", version=digest, file_path=str(data_path),
                                               connection_name=env("STORAGE_CONNECTION_NAME", required=False) or None)
    judge = env("JUDGE_MODEL", required=False) or env("AGENT_MODEL")
    schema = {"type": "object", "properties": {k: {"type": "string"} for k in
              ["review_id", "query", "expected_severity_line", "expected_sentiment_line", "expected_themes_text"]},
              "required": ["query"]}
    evaluation = client.evals.create(
        name="bookstar-labeler-golden",
        data_source_config={"type": "custom", "item_schema": schema, "include_sample_schema": True},
        testing_criteria=[
            {"type": "string_check", "name": "severity_label", "input": "{{sample.output_text}}",
             "reference": "{{item.expected_severity_line}}", "operation": "ilike"},
            {"type": "string_check", "name": "sentiment_label", "input": "{{sample.output_text}}",
             "reference": "{{item.expected_sentiment_line}}", "operation": "ilike"},
            {"type": "label_model", "name": "themes_match", "model": judge, "input": [
                {"role": "developer", "content": "You grade a review labeler. Label 'match' if the THEMES line of the output "
                 "contains every expected theme (extra themes are fine only if the review clearly mentions them), else 'mismatch'."},
                {"role": "user", "content": "Expected themes: {{item.expected_themes_text}}\nLabeler output:\n{{sample.output_text}}"}],
             "labels": ["match", "mismatch"], "passing_labels": ["match"]},
        ],
    )
    for ref in refs:
        name, version = parse_agent(ref)
        target = {"type": "azure_ai_agent", "name": name, **({"version": version} if version else {})}
        run = client.evals.runs.create(eval_id=evaluation.id, name=f"golden-{ref.replace(':', '-v')}", data_source={
            "type": "azure_ai_target_completions", "source": {"type": "file_id", "id": dataset.id},
            "input_messages": {"type": "template", "template": [
                {"type": "message", "role": "user", "content": {"type": "input_text", "text": "{{item.query}}"}}]},
            "target": target})
        print(f"Cloud evaluation started for {ref}: {run.id}. Results: Foundry portal > Build > Evaluations.")

if args.gate:
    candidate = refs[-1]
    failures = gate(results[candidate])
    if failures:
        print(f"\nGATE FAILED for {candidate}:\n  - " + "\n  - ".join(failures))
        sys.exit(1)
    print(f"\nGATE PASSED for {candidate}")
