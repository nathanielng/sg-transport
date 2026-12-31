# MCP server

Lets AI assistants that speak the [Model Context Protocol](https://modelcontextprotocol.io) (Claude, for one) use Singapore Bus & Train: live arrivals, bus services and where their buses are, first and last buses, crowds, alerts and journey planning.

| Folder | Runs on | Who can use it | Costs |
|---|---|---|---|
| [`local/`](local/) | Your computer, over stdio | Programs on that computer | Nothing |
| [`api-gateway/`](api-gateway/) | AWS: API Gateway and Lambda | Whoever has the key | Next to nothing when idle, see its README |
| [`agentcore-gateway/`](agentcore-gateway/) | An optional add-on to `api-gateway/`: Amazon Bedrock AgentCore Gateway | Your AWS identities, or your identity provider's users | The same, plus a little a call |

All of them need an LTA DataMall key. A OneMap login is optional, and adds postal codes, addresses, places and OneMap's timetable-based journeys.

## Tools

| Tool | What it answers |
|---|---|
| `search` | Bus services, stations, stops and places that match |
| `bus_arrivals` | The next three buses of each service at a stop |
| `nearby_stops` | Bus stops near a place |
| `bus_service` | A service's stops, in order |
| `live_buses` | Where a service's buses are now |
| `first_last_bus` | First and last buses at a stop |
| `service_alerts` | Train disruptions, and train and bus notices |
| `station_crowd` | How busy a line's stations are |
| `plan_journey` | Journeys between two places |

They only read. Nothing they do changes anything outside.

## How it fits together

`sg_mcp.py` defines the tools once, for every deployment. They call `transport_core.py`, which the [command line](../CLI.md) uses too, and which calls `shared/app.py`, the web app's API code. So there is one planner and one way of finding buses, and all of them give the same answers.

After changing a tool, run `python3 mcp-server/agentcore-gateway/tool_schema.py`: AgentCore Gateway needs the list in its template.

The server uses the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) 2.x, which speaks the 2026-07-28 version of the protocol and the ones before it.
