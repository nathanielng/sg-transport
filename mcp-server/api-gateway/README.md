# Hosted MCP server: API Gateway and Lambda

A CloudFormation stack of its own, apart from the web app's: nothing here changes that one, and either can be deleted without the other.

```
MCP client --(x-api-key)--> API Gateway --> Lambda --> LTA DataMall, OneMap
                                              |
                                              +--> S3: a copy of LTA's bus lists
```

## Deploy

You need the AWS CLI, [uv](https://docs.astral.sh/uv/), and an S3 bucket of yours, in the same Region, for the Lambda package.

1. Store your LTA key in Parameter Store, unless the web app's pipeline already has it there:
   ```bash
   aws ssm put-parameter --type SecureString --name /bus-stop-finder/lta-api-key --value <lta-datamall-key>
   ```
2. Build and deploy:
   ```bash
   mcp-server/api-gateway/deploy.sh <bucket>
   ```
   To choose the stack's name or its parameters: `deploy.sh <bucket> <stack> OneMapParameterPrefix=/bus-stop-finder/onemap`. Without a name it is `sg-transport-mcp`.
3. It ends by printing the server's address (`McpUrl`) and a command that shows the key (`GetKeyCommand`).

| Parameter | Default | What it is |
|---|---|---|
| `LtaKeyParameterName` | `/bus-stop-finder/lta-api-key` | The SecureString with the LTA key |
| `OneMapParameterPrefix` | empty: off | As for the [web app](../../README.md#place-search): a OneMap login in `<prefix>-email` and `<prefix>-password` |
| `DailyRequests` | 500 | MCP requests a day. Connecting and listing the tools count too |

Later runs of `deploy.sh` keep the values you set. The web app's pipeline does not deploy this stack.

## Connect a client

Any MCP client that supports Streamable HTTP and can send a header of its own. The key goes in `x-api-key`.

**Claude Code**

```bash
claude mcp add --transport http sg-transport <McpUrl> --header "x-api-key: <key>"
```

**Claude on the web, desktop and phone**: **Customize > Connectors > Add custom connector**. Enter the address, choose **No sign-in**, and under **Request headers** add `x-api-key` with the key. This part of the dialog has been in beta: Claude's documentation says one thing in [one place](https://claude.com/docs/connectors/building/authentication) (every plan) and another in [the other](https://claude.com/docs/connectors/custom/add-unlisted) (some organizations). If you don't see **Request headers**, use Claude Code or the [local server](../local/).

Clients that can only sign in with OAuth can't use this server. See [`agentcore-gateway/`](../agentcore-gateway/) for one that takes OAuth tokens.

## Who can use it

- API Gateway turns away every request without the key, before Lambda runs. There is no other way in.
- One key is shared by everyone you give it to. AWS [advises](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-api-usage-plans.html) an IAM role, Lambda authorizer or Cognito over API keys for controlling access. The key is used here because Claude and most other MCP clients can send one, the data is public, the tools only read, and this usage plan holds a single API. For IAM or OAuth, put [`agentcore-gateway/`](../agentcore-gateway/) in front.
- Limits: 5 requests a second (bursts of 10) and `DailyRequests` a day. AWS applies these on a best-effort basis, so they are not a hard cap on cost. [AWS Budgets](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-managing-costs.html) can warn you.
- Requests from web pages (with an `Origin` header) are refused, as the MCP specification asks.
- The LTA key and the OneMap login stay in Parameter Store. The functions read them when they need them, and only their names are in the template.
- What is asked for is not logged. Errors are, for 30 days.

To change the key, delete `ApiKey` and `UsagePlanKey` and make them again: rename both in `template.yaml` (and where they are referred to), and deploy.

After changing the LTA key in Parameter Store, run `deploy.sh` with a changed parameter, or wait: a running Lambda keeps the old key until AWS replaces it, usually within hours.

## Cost

US East prices, read in December 2026 on AWS's pages for [API Gateway](https://aws.amazon.com/api-gateway/pricing/) and [Lambda](https://aws.amazon.com/lambda/pricing/). Those pages did not show Singapore's to us, and they are usually somewhat higher.

- **Idle:** well under a cent a month, for less than 1 MB in S3, small logs, and the package in your bucket.
- **In use:** $3.50 per million requests, and Lambda at $0.0000166667 per GB-second. A 0.5 s call with this memory is about $0.000015. Using all 500 requests every day would come to about $0.30 a month, before any free tier.

## Good to know

- API Gateway waits 29 seconds at most, and the function stops at 28. A new Lambda with the copy of the bus lists needs a few seconds; without one, right after the first deployment, it may need 4 to 12 s or more.
- Protocol versions from 2025-03-26 to 2026-07-28, without sessions, answered as JSON rather than a stream.
- `package.py` pins `mcp` and `mangum`; their own dependencies are the newest when you build.
- To remove it: `aws cloudformation delete-stack --stack-name sg-transport-mcp`. Delete the AgentCore stack first, if you have one.
