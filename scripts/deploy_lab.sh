#!/usr/bin/env bash
# Deploy the simulated on-premises network (lab only). See lab/onprem-simulation.yaml.
set -euo pipefail
cd "$(dirname "$0")/.."

LAB_STACK="${LAB_STACK:-hybrid-onprem-lab}"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"

aws cloudformation deploy \
  --region "$REGION" \
  --stack-name "$LAB_STACK" \
  --template-file lab/onprem-simulation.yaml \
  --capabilities CAPABILITY_IAM \
  --no-fail-on-empty-changeset

IP=$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$LAB_STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='RouterPublicIp'].OutputValue" --output text)

cat <<MSG

Lab router public IP: $IP

  1. ./scripts/deploy.sh CustomerGatewayIp=$IP DeployTestInstances=true
  2. python3 scripts/configure_onprem_router.py --region $REGION
  3. python3 scripts/test_connectivity.py --region $REGION

The router needs a minute after first boot to finish installing packages; if step 2 fails on a missing
service, wait and run it again (it is safe to repeat).
MSG
