# Bookstar Coffee: One Customer Voice (Van365View demo)

The enterprise half of **Van365View**, December 3, 2026, Northeastern University Vancouver. Sarang plays Bookstar Coffee (1,150 cafés, 18,000 people, 81,000 feedback items a month); Erick Andrade plays Partigiano Coffee; Luis Juarez moderates. **Bookstar Coffee, its people and every review are fictional. Use synthetic data only.**

This repository is the **pilot build** you show on screen: four Microsoft Foundry agents, a lake in Azure Blob Storage, deterministic pipelines in Python, and the Foundry playground for questions. The slides show the **production design** (Fabric, Dataverse, Dynamics 365, Teams, Microsoft 365 Copilot); [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) maps one to the other so you can say "this container is OneLake in production" with a straight face.

| Read | When |
| --- | --- |
| [docs/DEMO-GUIDE.md](docs/DEMO-GUIDE.md) | Before rehearsing. The scenario, the sample data, the five capabilities, the hidden stories and curveballs, the judging lenses, and round-by-round commands, playground prompts and what to say |
| [docs/SETUP.md](docs/SETUP.md) | Once, to get Azure, the ntfy alert and the GitHub pipeline ready |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | When someone asks "how would this run for real?" |

## Quick start

```bash
cd scripts
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.sample .env                                     # fill in the project endpoint, storage account and alert
az login
python 00_check_setup.py --send-test-alert              # every check green, a test alert on your phone and laptop
python run_all.py                                       # full rehearsal: about 5 minutes
python 05_publish_insights.py --open                    # the dashboard
```

No Azure yet? Rehearse the flow offline: set `STORAGE_MODE=local` and `MOCK_AGENTS=true` in `.env`. The agents are then replaced by keyword rules (not AI), so the scorecard numbers mean nothing, but every script, file and alert path runs.

## What runs where

```mermaid
flowchart LR
  WB[05_Sample_Reviews.xlsx<br/>9 simulated sources] -->|01 land| L[(bookstar-landing)]
  L -->|03 batch| R[Redact + Prompt Shields]
  R --> LA[[Labeler agent]]
  LA --> W{Word list<br/>+ severity}
  W -->|Critical| C[(bookstar-cases)] --> A((ntfy push))
  W -->|Standard / Priority| D[[Reply drafter agent]] --> P{Policy check} --> Q[(bookstar-replies)] --> H[Human approves<br/>08 review queue]
  LA --> CU[(bookstar-curated)]
  CU -->|04 statistics| T[[Theme analyst agent]] --> I[(bookstar-insights)]
  I -->|05 publish| S[[Store insights agents<br/>one per scope]] --> PG[Foundry playground]
  I --> DB[Dashboard<br/>bookstar-reports]
```

Double brackets are Foundry agents; everything else is a pipeline. Every step writes an audit record to `bookstar-audit`.

## Scripts (run from `scripts/`)

| Script | Capability | What it does |
| --- | --- | --- |
| `00_check_setup.py [--send-test-alert]` | | Checks the endpoint, models, storage, Prompt Shields and the alert channel, with the fix for each failure |
| `01_land_reviews.py [--only ID,..] [--exclude ID,..] [--reset-stores]` | C1 | Lands workbook rows in `bookstar-landing/<source>/<date>/`, strips the answer key, writes the store master |
| `02_create_agents.py [--only ..] [--rebuild-knowledge]` | | Creates the Labeler, Reply drafter and Theme analyst versions and the brand knowledge vector store |
| `03_run_batch.py [--ids ..] [--reprocess] [--no-drafts]` | C2, C3 | Redact, shield, label, word list, Critical cases and alerts, surge incidents, drafts and policy checks |
| `04_detect_themes.py [--notify-praise] [--send-praise]` | C2, C4 | Theme by region statistics, insight cards with one action each, praise routed to the named team |
| `05_publish_insights.py [--only scope] [--dashboard-only] [--open]` | C4, C5 | Scoped knowledge packs, one Store insights agent per scope, the dashboard |
| `06_score_batch.py` | C5 | Accuracy per label against the answer key, the four stories and the French curveball |
| `07_eval_gate.py --agents a:1,b:2 [--instructions file] [--gate] [--cloud]` | All | Golden set and red-team set, per-label metrics, pass or fail against `evals/ship-criteria.json` |
| `08_review_queue.py list / show / approve / reject / post / actions / accept` | C3, C4 | The human in the loop: approvals in order, policy re-check on edits, simulated posting, accepting actions |
| `09_surge_drill.py` | Round 4 | 40 templated angry reviews for Portland: one incident, drafts held |
| `10_onboard_crumb.py [--run]` | Round 5 | Maps the Crumb and Co export to the item shape, adds 6 stores, runs the same pipeline |
| `11_ask.py --agent NAME "question"` | C4 | The playground from the terminal |
| `12_reset.py --yes [--prefix SURGE]` | | Empties the lake (or one prefix) between rehearsals |
| `run_all.py [--skip-agents]` | | The whole night end to end |

## Folders

| Folder | Holds |
| --- | --- |
| `agents/` | Agent instructions (the Labeler's output contract, the drafter's rules); `variants/labeler-short.md` is the "shorter, faster" prompt that fails the gate in Round 3 |
| `knowledge/` | Brand voice in English, French and Spanish, the response policy with Legal-approved holding text, the menu, the Crumb and Co voice |
| `config/` | `safety.json` (critical terms, injection patterns, reply blocklist, redaction, surge rule); `scopes.json` (who sees which stores) |
| `data/` | The sample workbook, the store master, the Crumb and Co export (synthetic) |
| `evals/` | Golden set (40), red-team set (6), ship criteria, playground questions |
| `infra/`, `pipeline/`, `.github/workflows/` | Storage setup, GitHub OIDC setup, the evaluate-and-release workflow |

## Honest limits

- Built and tested end to end offline (local lake, mock agents). Run `00_check_setup.py` and `run_all.py` against your Foundry project before the night; model output varies, so check the scorecard and adjust agent instructions if a story is missed.
- Ingestion is simulated from the workbook, as the brief allows. Posting replies is simulated. Cases are JSON files standing in for Dynamics 365.
- Alerts go to ntfy (phone app and laptop browser), standing in for the Teams card in production. `ALERT_KIND=teams` still works with a work or school account.
- Scoping in the pilot build is by data (each scope's agent only has its own stores' pack). Production scopes by identity; see docs/ARCHITECTURE.md.
