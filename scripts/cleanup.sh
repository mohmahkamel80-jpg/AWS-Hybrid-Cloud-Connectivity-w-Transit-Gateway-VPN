#!/usr/bin/env bash
# Delete the main stack and the lab stack. Asks first.
set -euo pipefail

STACK_NAME="${STACK_NAME:-hybrid-net}"
LAB_STACK="${LAB_STACK:-hybrid-onprem-lab}"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"

read -r -p "Delete stacks '$STACK_NAME' and '$LAB_STACK' in $REGION? [y/N] " answer
[[ "$answer" == "y" || "$answer" == "Y" ]] || { echo "Cancelled."; exit 0; }

for stack in "$STACK_NAME" "$LAB_STACK"; do
  if aws cloudformation describe-stacks --region "$REGION" --stack-name "$stack" >/dev/null 2>&1; then
    echo "Deleting $stack (the main stack takes a while: VPN and Transit Gateway attachments)..."
    aws cloudformation delete-stack --region "$REGION" --stack-name "$stack"
    aws cloudformation wait stack-delete-complete --region "$REGION" --stack-name "$stack"
  else
    echo "$stack does not exist, skipping."
  fi
done
echo "Done."
