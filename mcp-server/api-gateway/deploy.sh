#!/usr/bin/env bash
# Build the Lambda package and deploy the hosted MCP server.
#   ./deploy.sh <bucket for the package> [stack name] [Parameter=Value ...]
# The bucket is one of yours, in the same Region as the stack. Needs uv and the AWS CLI.
set -euo pipefail
if [ $# -lt 1 ]; then sed -n '2,4s/^# *//p' "$0"; exit 1; fi
bucket=$1; shift
stack=sg-transport-mcp
if [ $# -gt 0 ] && [[ $1 != *=* ]]; then stack=$1; shift; fi
cd "$(dirname "$0")"

python3 package.py
aws cloudformation package --template-file template.yaml --s3-bucket "$bucket" --s3-prefix "$stack" --output-template-file .packaged.yaml > /dev/null
aws cloudformation deploy --stack-name "$stack" --template-file .packaged.yaml --capabilities CAPABILITY_IAM \
  --no-fail-on-empty-changeset ${1:+--parameter-overrides "$@"}
aws cloudformation describe-stacks --stack-name "$stack" --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output text
