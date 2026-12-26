# Optional: AgentCore Gateway

[Amazon Bedrock AgentCore Gateway](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway.html) in front of the [hosted server](../api-gateway/)'s Lambda function. It adds IAM or OAuth sign-in for callers, and lets agents built on AgentCore use these tools beside others.

```
MCP client --(AWS signature or OAuth token)--> AgentCore Gateway --> the same Lambda function
```

It is off unless you deploy this second stack. AgentCore Gateway speaks MCP itself and calls the function directly, so its requests do not pass API Gateway and **do not count towards `DailyRequests`**. It is available in Singapore (`ap-southeast-1`) and [many other Regions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agentcore-regions.html).

## Deploy

Deploy [`../api-gateway`](../api-gateway/) first. Then, in the same Region and account:

```bash
fn=$(aws cloudformation describe-stacks --stack-name sg-transport-mcp \
  --query "Stacks[0].Outputs[?OutputKey=='McpFunctionArn'].OutputValue" --output text)
aws cloudformation deploy --stack-name sg-transport-agentcore --template-file mcp-server/agentcore-gateway/template.yaml \
  --capabilities CAPABILITY_IAM --parameter-overrides McpFunctionArn=$fn
aws cloudformation describe-stacks --stack-name sg-transport-agentcore --query 'Stacks[0].Outputs'
```

## Who can use it, and with what

**By default, AWS identities** allowed `bedrock-agentcore:InvokeGateway` on the `GatewayArn` output. Few MCP clients can sign requests for AWS, so AWS's [mcp-proxy-for-aws](https://github.com/aws/mcp-proxy-for-aws) does it for them, with your AWS credentials:

```bash
claude mcp add sg-transport-aws -- uvx mcp-proxy-for-aws-cli@latest <GatewayUrl>
```

The same command works in Claude Desktop's configuration, and Strands, LangChain and LlamaIndex agents can use the library. Claude on the web and phone can't sign for AWS.

**With OAuth tokens** from an identity provider of yours, such as Amazon Cognito: set `DiscoveryUrl` (its `.../.well-known/openid-configuration` address) and `AllowedClientIds`. Clients then bring a token or, if the provider supports what they need, have you sign in. This stack does not set up an identity provider. Changing between the two replaces how everyone connects.

Tools are named after the target here: `sg___search`, `sg___plan_journey` and so on.

## Cost

From the [AgentCore pricing page](https://aws.amazon.com/bedrock/agentcore/pricing/), read in December 2026: $0.005 per 1,000 calls to the gateway, and no charge listed for an idle one. Semantic tool search, which costs extra, is not turned on. Lambda's cost comes on top, as in [`../api-gateway`](../api-gateway/README.md#cost).

## After changing a tool

Run `python3 mcp-server/agentcore-gateway/tool_schema.py` and deploy both stacks again. AgentCore needs the tools listed in the template.

To remove it: `aws cloudformation delete-stack --stack-name sg-transport-agentcore`. The server behind it stays.
