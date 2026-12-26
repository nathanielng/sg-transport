"""
The hosted MCP server's Lambda function. It is called in two ways:

- by API Gateway, with MCP requests over HTTP (Streamable HTTP, without sessions, answered as JSON)
- by AgentCore Gateway, which speaks MCP itself and passes on one tool call at a time (see ../../agentcore-gateway)
"""
import asyncio
import logging
import threading

from mangum import Mangum
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.transport_security import TransportSecuritySettings

import app
from settings import lta_key
from sg_mcp import make_server
from transport_core import Transport

logging.getLogger().setLevel(logging.WARNING)       # tool arguments are places people go: keep them out of the log
_shared = {}
_lock = threading.Lock()


def get_transport():
    """Made at the first tool call, so that connecting and listing tools do not need the LTA key"""
    with _lock:
        if "transport" not in _shared:
            app.KEY = lta_key()
            _shared["transport"] = Transport(app)
    return _shared["transport"]


server = make_server(get_transport)
# API Gateway takes requests for its own host only. An Origin header means a web page is calling, which nothing here is
# for: the server refuses those, as the MCP specification asks.
SECURITY = TransportSecuritySettings(validate_host=False, allowed_origins=[])


def text(status, body, **headers):
    return {"statusCode": status, "headers": {"Content-Type": "text/plain", **headers}, "body": body}


def over_http(event, context):
    if event["httpMethod"] != "POST":
        # GET would open a stream for messages from the server, and DELETE end a session. There are neither.
        return text(405, "Only POST is supported", Allow="POST")
    # An MCP app can be started once only and Mangum starts it for each request, so each gets its own (about a millisecond)
    asgi = server.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, json_response=True, transport_security=SECURITY)
    # the path without the stage, whatever name or domain the API is reached by
    return Mangum(asgi)({**event, "path": "/mcp"}, context)


def from_agentcore(name, arguments):
    """One tool's answer. AgentCore Gateway turns it into MCP."""
    try:
        return asyncio.run(server.call_tool(name, arguments)).structured_content
    except UnexpectedToolError:
        raise
    except ToolError as e:                  # something the model can act on, such as a stop that does not exist
        return {"error": str(e)}


def lambda_handler(event, context):
    custom = getattr(getattr(context, "client_context", None), "custom", None) or {}
    tool = custom.get("bedrockAgentCoreToolName")
    if tool:
        return from_agentcore(tool.split("___", 1)[-1], event or {})        # named <target>___<tool>
    return over_http(event, context)
