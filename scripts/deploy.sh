#!/usr/bin/env bash
# Builds and deploys the whole stack. Usage: ALERT_EMAIL=you@example.com ./scripts/deploy.sh
# Without ALERT_EMAIL there are no budget alerts and alarms notify nobody.
set -euo pipefail
cd "$(dirname "$0")/.."

STACK="${STACK_NAME:-kohra}"
REGION="${AWS_REGION:-ap-south-1}"

for tool in aws sam docker java mvn; do
  command -v "$tool" >/dev/null || { echo "Missing required tool: $tool" >&2; exit 1; }
done
docker info >/dev/null 2>&1 || { echo "Docker is not running" >&2; exit 1; }
aws sts get-caller-identity >/dev/null || { echo "No working AWS credentials" >&2; exit 1; }

sam build --template infra/template.yaml
sam deploy \
  --stack-name "$STACK" --region "$REGION" \
  --resolve-s3 --resolve-image-repos --capabilities CAPABILITY_IAM \
  --no-confirm-changeset --no-fail-on-empty-changeset \
  --parameter-overrides \
    ${ALERT_EMAIL:+"AlertEmail=$ALERT_EMAIL"} \
    "LlmProvider=${LLM_PROVIDER:-bedrock}" \
    "DemoEndpoints=${DEMO_ENDPOINTS:-true}"

output() {
  aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
URL="$(output DashboardUrl)"
curl -fsS --retry 5 --retry-all-errors "$URL/health" >/dev/null
echo "Dashboard: $URL"
echo "Tokens are in Secrets Manager ($REGION). Read them yourself; they are not printed here:"
echo "  access: aws secretsmanager get-secret-value --region $REGION --query SecretString --output text --secret-id $(output ApiTokenSecretArn)"
echo "  host:   aws secretsmanager get-secret-value --region $REGION --query SecretString --output text --secret-id $(output HostTokenSecretArn)"
