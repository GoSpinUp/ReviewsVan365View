#!/usr/bin/env bash
# Prepare the Bookstar lake on the same Azure resources as the Prototype to Production workshop.
#
# What it does (idempotent; safe to run twice):
#   1. Uses (or creates) the resource group and a StorageV2 account with public blob access off.
#   2. Gives YOU Storage Blob Data Contributor on it and Foundry User on the Foundry resource.
#   3. Creates the seven bookstar-* containers.
#   4. Prints the .env lines to paste into scripts/.env.
# It does not create the Foundry resource, project or model deployments: reuse the workshop's
# (gpt-chat-latest and model-router), or create them in the Foundry portal first. See docs/SETUP.md.
#
# Usage (Azure Cloud Shell, Bash):
#   RG=rg-agentlab-dev-cac-ac01 ST=stagentlabdevcacac01 FOUNDRY=aif-agentlab-dev-cac-ac01 ./setup.sh
set -euo pipefail
RG="${RG:-rg-agentlab-dev-cac-ac01}"
LOCATION="${LOCATION:-canadacentral}"
ST="${ST:-stagentlabdevcacac01}"
FOUNDRY="${FOUNDRY:-aif-agentlab-dev-cac-ac01}"
PREFIX="${PREFIX:-bookstar-}"

az group show -n "$RG" >/dev/null 2>&1 || az group create -n "$RG" -l "$LOCATION" >/dev/null
echo "Resource group: $RG"

if ! az storage account show -g "$RG" -n "$ST" >/dev/null 2>&1; then
  az storage account create -g "$RG" -n "$ST" -l "$LOCATION" --sku Standard_LRS --kind StorageV2 \
    --min-tls-version TLS1_2 --allow-blob-public-access false >/dev/null
  echo "Created storage account $ST"
fi
ST_ID=$(az storage account show -g "$RG" -n "$ST" --query id -o tsv)

ME=$(az ad signed-in-user show --query id -o tsv)
az role assignment create --assignee-object-id "$ME" --assignee-principal-type User \
  --role "Storage Blob Data Contributor" --scope "$ST_ID" >/dev/null 2>&1 || true
echo "Role: Storage Blob Data Contributor on $ST (for you)"

if FOUNDRY_ID=$(az cognitiveservices account show -g "$RG" -n "$FOUNDRY" --query id -o tsv 2>/dev/null); then
  az role assignment create --assignee-object-id "$ME" --assignee-principal-type User \
    --role 53ca6127-db72-4b80-b1b0-d745d6d5456d --scope "$FOUNDRY_ID" >/dev/null 2>&1 || true
  echo "Role: Foundry User on $FOUNDRY (for you)"
else
  echo "Foundry resource $FOUNDRY not found in $RG: create it and the project in the Foundry portal, then re-run."
fi

echo "Creating containers (if this fails with 403, wait 5 minutes for the role to apply and run again)..."
for c in landing curated insights replies cases audit reports; do
  az storage container create --account-name "$ST" --name "${PREFIX}${c}" --auth-mode login -o none
  echo "  ${PREFIX}${c}"
done

echo
echo "Paste into scripts/.env:"
echo "  STORAGE_MODE=blob"
echo "  STORAGE_ACCOUNT_URL=https://${ST}.blob.core.windows.net"
echo "  CONTAINER_PREFIX=${PREFIX}"
echo "  AZURE_AI_PROJECT_ENDPOINT=<copy from your Foundry project Home page>"
