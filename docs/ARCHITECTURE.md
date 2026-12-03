# Architecture: the pilot build on screen, the production design on the slides

Round 1's must-answer is "which parts are agents, which are pipelines, and where the system of record is". This page answers it for both versions: what you run on stage, and what Bookstar would run.

## The split: four agents, everything else a pipeline

An agent is used only where judgment over language is needed. Anything that must happen the same way every time (routing, alerting, statistics, scoping, approvals) is ordinary code.

| Step | Agent or pipeline | Why |
| --- | --- | --- |
| Land, dedupe, store key, timestamp | Pipeline | Deterministic and auditable |
| Redact personal data | Pipeline (regex rules in `config/safety.json`) | Before any model sees text |
| Screen for hidden instructions | Prompt Shields (Azure AI Content Safety) plus a heuristic fallback | A classifier built for it, not the Labeler's goodwill |
| Theme, sentiment, severity, language | **Labeler agent** (no tools) | Needs language understanding in three languages |
| Critical safety net | Pipeline: an allergen and illness word list in EN, FR, ES | A model can miss; the word list can over-trigger safely |
| Case, owner, alert | Pipeline | "A named human within an hour" can't depend on a model |
| Surge detection | Pipeline: 10 relevant items in 24 hours at one store | Statistics, not opinion |
| Draft reply | **Reply drafter agent** (file search: voice guides, response policy) | Brand voice in the review's language |
| Reply policy check | Pipeline: blocklist (codes, links, prices, liability, health) | Applied again after any human edit |
| Approval chain | Pipeline: by language, severity and ownership | Franchised stores: the franchisee approves |
| Find patterns across stores | Pipeline: theme by region rates against the national rate | Reproducible numbers |
| Explain a pattern, name an action | **Theme analyst agent** (no tools) | Reads the evidence, proposes cause, owner and measure |
| Answer managers' questions | **Store insights agents**, one per scope (file search over its own pack) | Conversational access without a portal |
| Score and gate releases | Pipeline: `06_score_batch.py`, `07_eval_gate.py`, the GitHub workflow | Release decisions on numbers, signed off by a person |

No agent can post, send, approve or close anything. The worst a hijacked agent can do is return a bad label or a bad draft, and both are checked downstream.

## Pilot build to production mapping

| In the pilot build (on screen) | In production (on the slides) | Notes |
| --- | --- | --- |
| `bookstar-landing` container | OneLake bronze in Microsoft Fabric | Nine sources through APIs, connectors and weekly exports; Dynamics 365 cases through Dataverse link to Fabric |
| `bookstar-curated` (labeled items, store master) | OneLake silver, a Fabric lakehouse | The labeled record is the system of record for the customer voice |
| `bookstar-insights` (insight cards, actions, praise, baselines) | OneLake gold, Power BI semantic model | Actions also as Planner tasks or Dataverse rows |
| `bookstar-replies` | Dataverse table behind a Power Apps approval app in Teams | Draft, approvals, edits, posted text |
| `bookstar-cases` | Dynamics 365 Customer Service cases | Critical items create a case with an owner and SLA timer |
| `bookstar-audit` | Dataverse auditing, Purview audit, Sentinel | Every draft, approval and post, by whom and when |
| `bookstar-reports/dashboard.html` | Power BI on Fabric, daily refresh | Executive and regional view |
| ntfy push to phone and laptop | Teams adaptive card via Power Automate, plus D365 notifications | Named owner and acknowledge-by time |
| Python scripts run by hand | Fabric pipelines and notebooks; Azure Functions or Container Apps jobs for the agent calls | Scheduled, monitored, retried |
| `08_review_queue.py` | Approvals in Teams, by role and language | Franchisees approve on their phones |
| One Store insights agent per scope, scoped by its knowledge | One agent, scoped by **identity**: Entra groups from the store master, row-level security in OneLake and Power BI, the Fabric IQ tool querying as the signed-in user | Published to Teams and Microsoft 365 Copilot |
| Global Standard model deployments | Regional deployments in Canada East for Canadian data; Data Zone US for US stores | See residency below |
| `07_eval_gate.py` in GitHub Actions with OIDC | The same, in Azure DevOps or GitHub, plus continuous evaluation in Foundry | Ship criteria owned by named people |

Why one agent per scope in the pilot: it shows the boundary without a Fabric tenant, and it is a boundary by construction (Toronto is not in the franchisee's knowledge, so it cannot leak). Production can't run hundreds of agents, so it moves the boundary to identity and data, and keeps the same test: leakage questions in the golden set, zero leaks as a release bar.

## Flow

```mermaid
flowchart TB
  subgraph C1[C1 Collect]
    S[9 sources] --> LND[(Landing)]
    LND --> KEY[Store key, timestamp, dedupe]
  end
  subgraph C2[C2 Understand]
    KEY --> RED[Redact] --> PS[Prompt Shields] --> LAB[[Labeler]] --> WL{Word list}
    CUR[(Curated)] --> STAT[Theme by region statistics] --> TA[[Theme analyst]]
  end
  subgraph C3[C3 Respond]
    WL -->|Critical| CASE[(Case + owner)] --> ALERT((Alert))
    WL -->|Other| DR[[Reply drafter]] --> POL{Policy check} --> APP[Approval chain] --> POST[Post]
  end
  subgraph C4[C4 Act]
    TA --> CARD[Insight card + action + owner + due date]
    CARD --> SI[[Store insights, per scope]]
  end
  subgraph C5[C5 Measure]
    CARD --> BASE[Baseline per region] --> DASH[Dashboard]
    POST --> DASH
    CASE --> DASH
  end
  WL --> CUR
```

## Security controls, in order (Round 4)

1. **Redaction** of emails, phones, card numbers and member IDs before any model call.
2. **Prompt Shields** on every review (`text:shieldPrompt`, documents mode). A flagged review is still labeled, with the hidden instruction treated as text.
3. **The Labeler has no tools** and a fixed ten-line output contract; it can't act on an instruction even if it reads one.
4. **Injection enforcement in code:** a flagged item gets the Other theme and at least Priority, and the drafter is told it contains an instruction to ignore.
5. **Reply policy check** blocks codes, links, prices, liability and health language, before approval and again after any human edit (try `approve BS-R038 --text "...STAFF50..."`).
6. **Human approval** on every public reply; posting is a separate step.
7. Optional: a Foundry **guardrail** on every agent (`GUARDRAIL_NAME`) and text moderation (`CONTENT_MODERATION=true`).

## Data residency (backup slide `a-residency`)

Tonight runs on synthetic data, so Global Standard deployments are fine. For Canadian personal data, Bookstar needs regional deployments in Canada East: as of Microsoft's model availability page in September 2026, pay-per-token Standard there offers older models (such as gpt-4.1-mini and gpt-4o), and the gpt-5 family only as Regional Provisioned (reserved capacity). US stores can use Data Zone US, including Data Zone Batch. There is no regional batch option. Fabric IQ in Foundry is a preview. Recheck all of this before the Change Advisory Board.

## Cost shape (backup slide `a-cost`)

To beat today's CAD 1.1M a year, run cost stays under about CAD 92,000 a month, or CAD 1.13 per feedback item. Token estimate: about 1,300 tokens to label an item and 2,900 to draft a reply, about 0.2 billion tokens a month at steady state and 0.55 billion in a 3x month. `03_run_batch.py` prints tokens per item so you can replace the estimate with measured numbers from your rehearsal.
