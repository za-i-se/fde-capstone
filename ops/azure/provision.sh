#!/usr/bin/env bash
# The staging environment on Azure, made once from a signed-in `az`.
#
#   ops/azure/provision.sh base                 # resource group, budget alert, registry, key vault, identity, environment
#   ops/azure/provision.sh stores               # PostgreSQL and Qdrant as containers nobody outside can reach
#   ops/azure/provision.sh dataset              # upload data/generated (synthetic) to a private store; a read-only link goes into the key vault
#   uv run python ops/azure/backup.py <suffix> setup|run   # backups on a private share; the stores restore themselves after a restart
#   ops/azure/provision.sh console <commit>     # the API with the console (public, HTTPS) and the seed job
#   ops/azure/provision.sh seed                 # run the seed job once: fills the empty database with synthetic data
#   ops/azure/provision.sh address              # the address to open
#   ops/azure/provision.sh remove               # delete everything again (asks first)
#
# What it never does: it holds no secret. Secrets are created in the key vault by
# ops/azure/secrets.py; the containers read them as their own identity (a managed identity with
# the right to read secrets and to pull images, nothing else). The pipeline deploys later
# releases itself (.github/workflows/ci.yml, job `deploy`); this script makes what it deploys into.
#
# Everything is in one resource group, so that deleting the group deletes it all.
# Data: synthetic only, generated inside the environment by the seed job.
#
# Azure の staging 環境。ログイン済みの `az` から、1回だけ作る。
#
# このスクリプトは、シークレットを持たない。シークレットは ops/azure/secrets.py が Key Vault の中に作り、
# コンテナは「自分の身分」で読む（managed identity。シークレットを読む権限と、イメージを取り出す権限だけを持つ）。
# このあとのリリースは、pipeline が自分で配備する（.github/workflows/ci.yml の `deploy` ジョブ）。
# このスクリプトは、配備先を作る。
#
# すべてを1つのリソースグループに入れる。グループを消せば、全部が消える。
# データ: 合成だけ。seed のジョブが、環境の中で作る。
set -euo pipefail

GROUP="${AZURE_RESOURCE_GROUP:-rg-riskcopilot-staging}"
PLACE="${AZURE_LOCATION:-centralindia}"
# Names that must be unique in all of Azure end in a short suffix of your own choosing.
# Azure 全体で重複できない名前には、自分で決めた短い接尾辞を付ける。
SUFFIX="${AZURE_SUFFIX:?set AZURE_SUFFIX to five lowercase letters or digits of your own}"
REGISTRY="riskcopilot${SUFFIX}"
VAULT="kv-riskcopilot-${SUFFIX}"
ENVIRONMENT="cae-riskcopilot"
IDENTITY="id-riskcopilot-apps"
BUDGET_USD="${AZURE_BUDGET_USD:-30}"
APP_NOW="${APP_NOW:-2026-12-02T00:00:00Z}"
LLM_DAILY_CALL_LIMIT="${LLM_DAILY_CALL_LIMIT:-300}"
# How many cases the simulated analysts close in staging (the full dataset: 1,500, as on a laptop).
# staging で、模擬のアナリストが閉じるケースの数（全体のデータセットでは 1,500。手元と同じ）。
SEED_OUTCOMES="${SEED_OUTCOMES:-1500}"

identity_id() { az identity show -g "$GROUP" -n "$IDENTITY" --query id -o tsv; }
secret() { echo "$1=keyvaultref:https://${VAULT}.vault.azure.net/secrets/$1,identityref:$(identity_id)"; }

base() {
  for service in Microsoft.App Microsoft.ContainerRegistry Microsoft.OperationalInsights Microsoft.KeyVault Microsoft.ManagedIdentity; do
    az provider register -n "$service" --only-show-errors
  done
  az group create -n "$GROUP" -l "$PLACE" --tags project=fde-capstone purpose=staging -o none
  # The budget only tells: it sends a message at 50, 80 and 100 percent and stops nothing.
  # 予算は、知らせるだけ: 50・80・100% でメッセージを送る。何も止めない。
  local subscription email
  subscription=$(az account show --query id -o tsv)
  email=$(az account show --query user.name -o tsv)
  az rest --method put -o none \
    --url "https://management.azure.com/subscriptions/${subscription}/providers/Microsoft.Consumption/budgets/riskcopilot-staging?api-version=2023-05-01" \
    --body "{\"properties\": {\"category\": \"Cost\", \"amount\": ${BUDGET_USD}, \"timeGrain\": \"Monthly\",
      \"timePeriod\": {\"startDate\": \"$(date -u +%Y-%m-01T00:00:00Z)\", \"endDate\": \"2027-03-01T00:00:00Z\"},
      \"notifications\": {
        \"half\": {\"enabled\": true, \"operator\": \"GreaterThan\", \"threshold\": 50, \"contactEmails\": [\"${email}\"], \"thresholdType\": \"Actual\"},
        \"most\": {\"enabled\": true, \"operator\": \"GreaterThan\", \"threshold\": 80, \"contactEmails\": [\"${email}\"], \"thresholdType\": \"Actual\"},
        \"all\": {\"enabled\": true, \"operator\": \"GreaterThan\", \"threshold\": 100, \"contactEmails\": [\"${email}\"], \"thresholdType\": \"Actual\"}}}}"
  az acr create -g "$GROUP" -n "$REGISTRY" --sku Basic -l "$PLACE" --admin-enabled false -o none
  az identity create -g "$GROUP" -n "$IDENTITY" -l "$PLACE" -o none
  az keyvault create -g "$GROUP" -n "$VAULT" -l "$PLACE" --enable-rbac-authorization true -o none
  local me apps vault registry
  me=$(az ad signed-in-user show --query id -o tsv)
  apps=$(az identity show -g "$GROUP" -n "$IDENTITY" --query principalId -o tsv)
  vault=$(az keyvault show -g "$GROUP" -n "$VAULT" --query id -o tsv)
  registry=$(az acr show -g "$GROUP" -n "$REGISTRY" --query id -o tsv)
  az role assignment create --assignee-object-id "$me" --assignee-principal-type User --role "Key Vault Secrets Officer" --scope "$vault" -o none
  az role assignment create --assignee-object-id "$apps" --assignee-principal-type ServicePrincipal --role "Key Vault Secrets User" --scope "$vault" -o none
  az role assignment create --assignee-object-id "$apps" --assignee-principal-type ServicePrincipal --role AcrPull --scope "$registry" -o none
  az containerapp env create -g "$GROUP" -n "$ENVIRONMENT" -l "$PLACE" -o none
  echo "Next: uv run python ops/azure/secrets.py ${VAULT}, then: $0 stores"
}

stores() {
  # The images are copied into our registry on Azure's side, so that nothing depends on a public registry at start.
  # イメージは、Azure の側で自分の registry に写す。起動が、公開の registry に頼らないようにするため。
  az acr import -n "$REGISTRY" --source docker.io/library/postgres:17-alpine --image postgres:17-alpine --force -o none
  az acr import -n "$REGISTRY" --source docker.io/qdrant/qdrant:v1.20.3 --image qdrant/qdrant:v1.20.3 --force -o none
  local identity
  identity=$(identity_id)
  # PostgreSQL as a container: the managed service was not offered to a free trial subscription
  # (ADR 0036). Its disk lives as long as the container; after a restart it loads the last backup
  # by itself (ops/azure/backup.py), and without a backup the seed job fills it again.
  # PostgreSQL をコンテナで動かす: 管理型のサービスは、無料の試用では使えなかった（ADR 0036）。
  # ディスクは、コンテナと同じ寿命。再起動のあとは、最後のバックアップを自分で読み込む
  # （ops/azure/backup.py）。バックアップがなければ、seed のジョブがもう一度満たす。
  az containerapp create -g "$GROUP" -n postgres --environment "$ENVIRONMENT" \
    --image "${REGISTRY}.azurecr.io/postgres:17-alpine" --registry-server "${REGISTRY}.azurecr.io" \
    --registry-identity "$identity" --user-assigned "$identity" \
    --ingress internal --transport tcp --target-port 5432 --exposed-port 5432 \
    --cpu 1.0 --memory 2.0Gi --min-replicas 1 --max-replicas 1 \
    --secrets "$(secret postgres-password)" \
    --env-vars POSTGRES_DB=riskcopilot POSTGRES_USER=riskcopilot POSTGRES_PASSWORD=secretref:postgres-password \
      PGDATA=/var/lib/postgresql/data/pgdata -o none
  az containerapp create -g "$GROUP" -n qdrant --environment "$ENVIRONMENT" \
    --image "${REGISTRY}.azurecr.io/qdrant/qdrant:v1.20.3" --registry-server "${REGISTRY}.azurecr.io" \
    --registry-identity "$identity" --user-assigned "$identity" \
    --ingress internal --transport http --target-port 6333 --allow-insecure \
    --cpu 0.5 --memory 1.0Gi --min-replicas 1 --max-replicas 1 \
    --env-vars QDRANT__TELEMETRY_DISABLED=true -o none
}

# The full synthetic dataset (data/generated, made by `make data`) goes to a private container. The
# seed job reads it through a link that allows reading that one file for five days; the link is a
# secret and is kept in the key vault. Nothing else is uploaded, and nothing in it is a real person's.
# 全体の合成データセット（data/generated。`make data` が作る）を、非公開のコンテナに置く。seed のジョブは、
# そのファイル1つを 5 日間だけ読めるリンクを通して読む。リンクはシークレットなので、Key Vault に置く。
# ほかには何も上げない。中に、本物の人の情報はない。
dataset() {
  local store="striskcopilot${SUFFIX}" packed link me scope
  packed=$(mktemp -d)/dataset.tar.gz
  link=$(mktemp)
  az provider register -n Microsoft.Storage --wait --only-show-errors
  az storage account create -g "$GROUP" -n "$store" -l "$PLACE" --sku Standard_LRS --kind StorageV2 \
    --min-tls-version TLS1_2 --allow-blob-public-access false --https-only true -o none
  me=$(az ad signed-in-user show --query id -o tsv)
  scope=$(az storage account show -g "$GROUP" -n "$store" --query id -o tsv)
  az role assignment create --assignee-object-id "$me" --assignee-principal-type User \
    --role "Storage Blob Data Contributor" --scope "$scope" -o none
  az storage container create --account-name "$store" -n seed --auth-mode login -o none
  # Without the extra files a Mac adds to an archive, which a reader of the folder would take for data.
  # Mac がアーカイブに足す余分なファイルは入れない。フォルダーを読む側が、データと取り違えるため。
  COPYFILE_DISABLE=1 tar --exclude=".DS_Store" --exclude="._*" -czf "$packed" -C data generated
  az storage blob upload --account-name "$store" -c seed -n dataset.tar.gz -f "$packed" --auth-mode login --overwrite -o none
  (umask 077 && az storage blob generate-sas --account-name "$store" -c seed -n dataset.tar.gz --permissions r \
    --expiry "$(date -u -v+5d +%Y-%m-%dT%H:%MZ 2>/dev/null || date -u -d '+5 days' +%Y-%m-%dT%H:%MZ)" \
    --https-only --as-user --auth-mode login --full-uri -o tsv > "$link")
  az keyvault secret set --vault-name "$VAULT" --name seed-data-url --file "$link" --encoding utf-8 -o none
  rm -f "$packed" "$link"
  echo "The dataset is in ${store}/seed; the link to it is the secret seed-data-url."
}

# What the API, the worker and the seed job are told about their surroundings. No value here is a secret.
# API、worker、seed のジョブに伝える、まわりの情報。ここに、シークレットの値はない。
settings() {
  echo APP_ENV=staging "APP_NOW=${APP_NOW}" POSTGRES_HOST=postgres POSTGRES_DB=riskcopilot \
    QDRANT_URL=http://qdrant:80 EMBEDDING_CACHE_DIR=/tmp/embedding-models HOME=/tmp HF_HOME=/tmp/huggingface \
    "LLM_DAILY_CALL_LIMIT=${LLM_DAILY_CALL_LIMIT}" \
    APP_DB_PASSWORD=secretref:app-db-password TOKEN_HMAC_KEY=secretref:token-hmac-key \
    VAULT_ENC_KEY=secretref:vault-enc-key OPENAI_API_KEY=secretref:openai-api-key
}

console() {
  local commit="${1:?give the commit the pipeline pushed to the registry}" identity
  identity=$(identity_id)
  # shellcheck disable=SC2046
  az containerapp create -g "$GROUP" -n api --environment "$ENVIRONMENT" \
    --image "${REGISTRY}.azurecr.io/riskcopilot:${commit}" --registry-server "${REGISTRY}.azurecr.io" \
    --registry-identity "$identity" --user-assigned "$identity" \
    --ingress external --target-port 8000 --cpu 1.0 --memory 2.0Gi --min-replicas 1 --max-replicas 1 \
    --secrets "$(secret app-db-password)" "$(secret token-hmac-key)" "$(secret vault-enc-key)" "$(secret openai-api-key)" \
    --env-vars $(settings) -o none
  # shellcheck disable=SC2046
  az containerapp job create -g "$GROUP" -n seed --environment "$ENVIRONMENT" \
    --trigger-type Manual --replica-timeout 3600 --replica-retry-limit 0 \
    --image "${REGISTRY}.azurecr.io/riskcopilot-seed:${commit}" --registry-server "${REGISTRY}.azurecr.io" \
    --registry-identity "$identity" --mi-user-assigned "$identity" --cpu 2.0 --memory 4.0Gi \
    --secrets "$(secret app-db-password)" "$(secret token-hmac-key)" "$(secret vault-enc-key)" "$(secret openai-api-key)" \
      "$(secret postgres-password)" "$(secret demo-user-password)" "$(secret metrics-db-password)" \
      "$(secret seed-data-url)" \
    --env-vars $(settings) POSTGRES_PASSWORD=secretref:postgres-password \
      DEMO_USER_PASSWORD=secretref:demo-user-password METRICS_DB_PASSWORD=secretref:metrics-db-password \
      SEED_DATA_URL=secretref:seed-data-url "SEED_OUTCOMES=${SEED_OUTCOMES}" -o none
  address
}

seed() {
  az containerapp job start -g "$GROUP" -n seed --query name -o tsv
  echo "Follow it with: az containerapp job execution list -g $GROUP -n seed -o table"
}

address() {
  echo "https://$(az containerapp show -g "$GROUP" -n api --query properties.configuration.ingress.fqdn -o tsv)/"
}

remove() {
  read -r -p "Delete the resource group ${GROUP} and everything in it? Type its name to confirm: " answer
  [ "$answer" = "$GROUP" ] && az group delete -n "$GROUP" --yes --no-wait && echo "Deleting. The key vault stays recoverable for some days; purge it to reuse its name."
}

case "${1:-}" in
  base | stores | dataset | seed | address | remove) "$1" ;;
  console) console "${2:-}" ;;
  *) sed -n '2,10p' "$0" ;;
esac
