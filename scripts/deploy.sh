#!/usr/bin/env bash
# Deploy the main stack. Extra arguments are CloudFormation parameter overrides, for example:
#   ./scripts/deploy.sh CustomerGatewayIp=198.51.100.7 DeployTestInstances=true
#   STACK_NAME=hybrid-net AWS_REGION=eu-west-1 ./scripts/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/.."

STACK_NAME="${STACK_NAME:-hybrid-net}"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"

command -v aws >/dev/null || { echo "aws CLI not found" >&2; exit 1; }

echo "Deploying $STACK_NAME to $REGION (the VPN connection can take 5-10 minutes)..."
aws cloudformation deploy \
  --region "$REGION" \
  --stack-name "$STACK_NAME" \
  --template-file template.yaml \
  --capabilities CAPABILITY_IAM \
  --no-fail-on-empty-changeset \
  ${1:+--parameter-overrides "$@"}

echo
aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK_NAME" \
  --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output table

cat <<MSG

Next steps
  * Real data center: download the device configuration (docs/customer-gateway.md).
  * No hardware: deploy the lab (./scripts/deploy_lab.sh), then redeploy this stack with
    CustomerGatewayIp=<RouterPublicIp>, then run scripts/configure_onprem_router.py.
  * DNS: point your on-premises DNS forwarder for the private zone at the inbound endpoint IPs:
      aws route53resolver list-resolver-endpoint-ip-addresses --region $REGION \\
        --resolver-endpoint-id \$(aws cloudformation describe-stacks --region $REGION --stack-name $STACK_NAME \\
        --query "Stacks[0].Outputs[?OutputKey=='InboundEndpointId'].OutputValue" --output text)
MSG
