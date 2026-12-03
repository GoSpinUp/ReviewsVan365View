# Setup

Reuses the Azure resources from the Prototype to Production workshop (Foundry resource `aif-agentlab-dev-cac-ac01`, project `proj-agentlab-dev-cac-ac01`, storage `stagentlabdevcacac01`, Canada Central). Change the names if yours differ.

## 1. Prerequisites

- Python 3.11 or later, Azure CLI, Git.
- A Foundry project with two model deployments: `gpt-chat-latest` (the agents) and `model-router` (the judge for cloud evaluations). Any chat model works; set `AGENT_MODEL`, or per-role `LABELER_MODEL`, `DRAFTER_MODEL`, `ANALYST_MODEL`, `INSIGHTS_MODEL`. Leave `AGENT_TEMPERATURE` empty for reasoning models.
- Your account needs **Foundry User** on the Foundry resource and **Storage Blob Data Contributor** on the storage account. Role assignments can take up to 5 minutes to apply.

## 2. Storage and roles

In Azure Cloud Shell:

```bash
cd infra
RG=rg-agentlab-dev-cac-ac01 ST=stagentlabdevcacac01 FOUNDRY=aif-agentlab-dev-cac-ac01 ./setup.sh
```

It assigns your roles, creates the seven `bookstar-*` containers and prints the `.env` lines. The scripts also create missing containers on first use.

## 3. `.env`

```bash
cd scripts
cp .env.sample .env
```

Fill in `AZURE_AI_PROJECT_ENDPOINT` (Foundry project Home page), `STORAGE_ACCOUNT_URL`, and the alert settings below. Everything else has a working default. Authentication is `DefaultAzureCredential`, so `az login` first (with `--tenant` if you have several).

## 4. The Critical alert (ntfy)

ntfy pushes each alert to every device subscribed to one topic. Pick a long random topic name, for example `bookstar-critical-7f3k9`, and use exactly the same text everywhere.

1. **Android phone:** install **ntfy** from Google Play, tap **+**, enter the topic (server ntfy.sh), tick "Instant delivery" if shown, **Subscribe**. In Android Settings > Apps > ntfy: allow notifications; Battery: **Unrestricted**.
2. **Laptop:** open https://ntfy.sh/app in Chrome or Edge, **Subscribe to topic**, same name, and **Allow** notifications. Keep the tab open. Turn off "do not disturb while presenting" (Windows: Settings > System > Notifications > untick "when duplicating your display"; Mac: allow notifications when mirroring or sharing). Share your **entire screen** in Teams so the audience sees the pop-up.
3. **`.env`:** `ALERT_KIND=ntfy` and `NTFY_TOPIC=<your topic>`.
4. **Test without Python:** `curl -d "Test alert" https://ntfy.sh/<topic>` (`curl.exe` in PowerShell). **Then** `python 00_check_setup.py --send-test-alert`, which sends at the same urgent priority as a Critical alert.

Critical alerts go out at priority 5 (pops up and vibrates); praise cards at 3. Keep the phone off silent on stage.

ntfy.sh topics are readable by anyone who guesses the name. Fine for synthetic demo data; never for real customer data. To lock it down, reserve the topic on an ntfy account (or self-host) and set `NTFY_TOKEN`.

With a work or school Microsoft 365 account you can use a Teams Workflows webhook instead (`ALERT_KIND=teams`, `TEAMS_WEBHOOK_URL`); personal Teams has no Workflows app.

## 5. Rehearse

```bash
python 00_check_setup.py
python run_all.py
python 06_score_batch.py
python 05_publish_insights.py --open
```

Check the scorecard finds all four stories and the French curveball. If a story is missed, look at the labeled record in `bookstar-curated/labeled/` and adjust `agents/*.md`, then `python 02_create_agents.py` and `python 03_run_batch.py --reprocess`.

Keep a processed copy as a fallback: set `CONTAINER_PREFIX=bookstar-rehearsal-` and run `run_all.py` once more, then set the prefix back.

### Reset for the night

```bash
python 12_reset.py --yes
python 01_land_reviews.py --exclude BS-R033 --reset-stores
```

Agents and vector stores persist; the Store insights agents are re-created when you run `05_publish_insights.py` on stage, or keep last rehearsal's versions.

## 6. Release pipeline (Round 3)

1. Push this folder to a new GitHub repository (without `scripts/.env`; `.gitignore` covers it).
2. In Cloud Shell: `./pipeline/setup-github-oidc.sh <owner/repo> <resource-group> <foundry-resource>`.
3. GitHub > Settings > Secrets and variables > Actions > **Variables**: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_AI_PROJECT_ENDPOINT` (and `PRODUCTION_LABELER`, for example `bookstar-labeler:3`, once you have a released version).
4. GitHub > Settings > **Environments** > New environment `production` > Required reviewers: yourself.
5. Make the failing pull request: a branch that copies `agents/variants/labeler-short.md` over `agents/labeler.md`, titled "Shorter, faster Labeler prompt". The **Evaluate** job should fail on the gate.
6. Make a passing change (for example a wording fix in `agents/labeler.md`), merge it, and leave the **Release** job waiting for approval to show on stage.

## Troubleshooting (lessons from the workshop)

| Symptom | Fix |
| --- | --- |
| `403` or `AuthorizationPermissionMismatch` on storage | Storage Blob Data Contributor on the account for the signed-in identity; wait 5 minutes |
| `PermissionDenied` creating agents | Foundry User on the Foundry resource (not only the project) |
| `DeploymentNotFound` | The deployment name in `.env` must match Build > Models exactly |
| `429` rate limits during the batch | Lower `BATCH_WORKERS` to 3, or raise the deployment's tokens per minute; the client retries 6 times |
| `temperature` rejected | Leave `AGENT_TEMPERATURE` empty for reasoning models |
| Prompt Shields `401` or `404` | Set `CONTENT_SAFETY_ENDPOINT=https://<foundry-resource>.cognitiveservices.azure.com`; your identity needs Foundry User (or Cognitive Services User) on it. The heuristic fallback keeps working meanwhile |
| Alert doesn't arrive | `curl -d test https://ntfy.sh/<topic>` (`curl.exe` in PowerShell). No reply: the network blocks ntfy.sh, use a phone hotspot. Shows in the ntfy.sh/app tab but no pop-up: browser or OS notification permission, or do not disturb. Nowhere: the topic name differs between devices (case-sensitive) |
| Wrong tenant | `az login --tenant <tenant-id>` and `az account show` |
| Venue Wi-Fi fails | Play the backup video for that round (docs/DEMO-GUIDE.md, section 9) |
