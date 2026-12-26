"""The MCP servers: the local one with a real client over stdio, and the hosted one's Lambda function called as API Gateway
and AgentCore Gateway do. Skipped when the libraries in requirements-dev.txt are missing."""
import asyncio
import io
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest

import fake_lta
from conftest import ROOT, load_module

pytest.importorskip("mcp")
pytest.importorskip("mangum")

from mcp import Client, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

HOSTED = ROOT / "mcp-server" / "api-gateway"
AGENTCORE = ROOT / "mcp-server" / "agentcore-gateway"
STDIO = ROOT / "mcp-server" / "local" / "stdio_server.py"
TOOLS = ["search", "bus_arrivals", "nearby_stops", "bus_service", "live_buses", "first_last_bus", "service_alerts", "station_crowd", "plan_journey"]
CALLS = {
    "search": {"query": "bishan"}, "bus_arrivals": {"stop_code": "00005"}, "nearby_stops": {"place": "Orchard", "radius_km": 1},
    "bus_service": {"service_no": "12"}, "live_buses": {"service_no": "12", "direction": 1}, "first_last_bus": {"stop_code": "00005"},
    "service_alerts": {}, "station_crowd": {"line": "NS"}, "plan_journey": {"origin": "Bishan", "destination": "Changi Airport"},
}


# ---------------------------------------------------------------- the tools
def test_every_tool_answers(transport):
    from sg_mcp import make_server

    async def main():
        async with Client(make_server(lambda: transport)) as client:
            listed = (await client.list_tools()).tools
            assert [t.name for t in listed] == TOOLS == list(CALLS)
            assert all(t.annotations.read_only_hint and t.description and t.title for t in listed)
            assert "transport" not in json.dumps([t.input_schema for t in listed]), "our own argument is not shown"
            for name, arguments in CALLS.items():
                result = await client.call_tool(name, arguments)
                assert not result.is_error, result.content
                assert result.structured_content
            for name, arguments, says in (("bus_arrivals", {"stop_code": "99999x"}, "stop_code"), ("bus_service", {"service_no": "999"}, "not found"),
                                          ("plan_journey", {"origin": "zzqx", "destination": "Bishan"}, "nothing found")):
                result = await client.call_tool(name, arguments)
                assert result.is_error and says in result.content[0].text

    asyncio.run(main())


# ---------------------------------------------------------------- local, over stdio
@pytest.fixture
def stdio_env(tmp_path, synthetic):
    """LTA's lists already in the temp folder, and no way out to the network"""
    for name, rows in fake_lta.lists(synthetic).items():
        (tmp_path / f"bus-stop-finder-{name[3:].lower()}.json").write_text(json.dumps(rows))
    return {**os.environ, "TMPDIR": str(tmp_path), "TEMP": str(tmp_path), "LTA_API_KEY": "test-key", "ONEMAP_EMAIL": "", "ONEMAP_PASSWORD": "",
            "https_proxy": "http://127.0.0.1:9", "no_proxy": "", "NO_PROXY": ""}


@pytest.mark.parametrize("mode, version", [("auto", "2026-07-28"), ("legacy", "2025-11-25")])
def test_stdio_server_with_a_real_client(stdio_env, tmp_path, mode, version):
    async def main():
        # started from another folder, as MCP clients do
        params = StdioServerParameters(command=sys.executable, args=[str(STDIO)], env=stdio_env, cwd=str(tmp_path))
        async with Client(stdio_client(params), mode=mode) as client:
            assert client.protocol_version == version
            assert [t.name for t in (await client.list_tools()).tools] == TOOLS
            result = await client.call_tool("plan_journey", CALLS["plan_journey"])
            assert result.structured_content["journeys"][0]["legs"]
            result = await client.call_tool("bus_arrivals", CALLS["bus_arrivals"])       # logs, and must not break the protocol
            assert result.is_error and "did not answer" in result.content[0].text
            assert not (await client.call_tool("bus_service", {"service_no": "12"})).is_error

    asyncio.run(main())


def test_stdio_server_without_a_key_says_so(stdio_env):
    # an empty value counts as set for load_dotenv, so a .env on this computer does not matter
    out = subprocess.run([sys.executable, str(STDIO)], env={**stdio_env, "LTA_API_KEY": ""}, input="", capture_output=True, text=True, timeout=30)
    assert out.returncode == 1 and "LTA_API_KEY is not set" in out.stderr and out.stdout == ""


# ---------------------------------------------------------------- hosted: the package as it is sent to Lambda, without the libraries
@pytest.fixture
def package(tmp_path, monkeypatch):
    target = tmp_path / "package"
    load_module(HOSTED / "package.py", "package_under_test").write_code(target)
    ours = {p.stem for p in target.glob("*.py")}
    before = {name: sys.modules.pop(name) for name in ours if name in sys.modules}
    monkeypatch.syspath_prepend(str(target))
    for name, value in {"LTA_KEY_PARAMETER": "/key", "ONEMAP_PARAM_PREFIX": "", "BUS_DATA_BUCKET": "", "BUS_DATA_FUNCTION": ""}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("LTA_API_KEY", raising=False)
    yield target
    for name in ours:
        sys.modules.pop(name, None)
    sys.modules.update(before)


@pytest.fixture
def hosted(package, tmp_path, synthetic, monkeypatch):
    import app
    import handler

    assert app.__file__.startswith(str(package))
    for name in ("CACHE", "ROUTES_CACHE", "SERVICES_CACHE"):
        monkeypatch.setattr(app, name, str(tmp_path / name))
    fake_lta.set_up(app, synthetic)
    keys = []
    monkeypatch.setattr(handler, "lta_key", lambda: keys.append(1) or "from-parameter-store")
    return SimpleNamespace(app=app, handler=handler, keys=keys)


def gateway_event(body=None, method="POST", **headers):
    """What API Gateway (REST, Lambda proxy) sends"""
    headers = {"Host": "abc123.execute-api.ap-southeast-1.amazonaws.com", "Content-Type": "application/json",
               "Accept": "application/json, text/event-stream", "x-api-key": "k", **headers}
    return {"resource": "/mcp", "path": "/mcp", "httpMethod": method, "headers": headers, "multiValueHeaders": {k: [v] for k, v in headers.items()},
            "queryStringParameters": None, "multiValueQueryStringParameters": None, "pathParameters": None, "stageVariables": None,
            "requestContext": {"path": "/prod/mcp", "stage": "prod", "httpMethod": method, "domainName": headers["Host"],
                               "identity": {"sourceIp": "203.0.113.5", "userAgent": "test"}, "resourcePath": "/mcp"},
            "body": None if body is None else json.dumps(body), "isBase64Encoded": False}


CONTEXT = SimpleNamespace(client_context=None, aws_request_id="1", log_stream_name="log")


def rpc(hosted, method, params=None, id=1, **headers):
    out = hosted.handler.lambda_handler(gateway_event({"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}, **headers), CONTEXT)
    return out["statusCode"], json.loads(out["body"]) if out["body"] else None


def test_hosted_older_protocol(hosted):
    status, body = rpc(hosted, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
    assert status == 200 and body["result"]["protocolVersion"] == "2025-06-18" and body["result"]["serverInfo"]["name"] == "sg-transport"
    event = gateway_event({"jsonrpc": "2.0", "method": "notifications/initialized"}, **{"MCP-Protocol-Version": "2025-06-18"})
    assert hosted.handler.lambda_handler(event, CONTEXT)["statusCode"] == 202
    version = {"MCP-Protocol-Version": "2025-06-18"}
    status, body = rpc(hosted, "tools/list", **version)
    assert status == 200 and [t["name"] for t in body["result"]["tools"]] == TOOLS
    assert not hosted.keys, "connecting and listing need no LTA key"
    for name, arguments in CALLS.items():
        status, body = rpc(hosted, "tools/call", {"name": name, "arguments": arguments}, **version)
        assert status == 200 and not body["result"].get("isError") and body["result"]["structuredContent"], name
    assert hosted.keys == [1] and hosted.app.KEY == "from-parameter-store"


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_hosted_with_a_real_client(hosted, mode):
    """The SDK's own HTTP client, with each of its requests turned into an API Gateway event"""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    lock = threading.Lock()

    class Gateway(BaseHTTPRequestHandler):
        def handle_any(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            event = gateway_event(method=self.command, **dict(self.headers))
            event["body"] = body.decode() or None
            with lock:
                out = hosted.handler.lambda_handler(event, CONTEXT)     # Lambda gives a function one request at a time
            data = (out.get("body") or "").encode()
            self.send_response(out["statusCode"])
            headers = {**{k: v[0] for k, v in (out.get("multiValueHeaders") or {}).items()}, **(out.get("headers") or {})}
            for k, v in headers.items():
                if k.lower() != "content-length":
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_DELETE = handle_any

        def log_message(self, *a):
            pass

    web = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
    threading.Thread(target=web.serve_forever, daemon=True).start()

    async def main():
        async with Client(f"http://127.0.0.1:{web.server_port}/mcp", mode=mode) as client:
            assert [t.name for t in (await client.list_tools()).tools] == TOOLS
            result = await client.call_tool("plan_journey", CALLS["plan_journey"])
            assert result.structured_content["journeys"]

    try:
        asyncio.run(main())
    finally:
        web.shutdown()


def test_hosted_refuses_what_it_does_not_serve(hosted):
    for method in ("GET", "DELETE"):
        out = hosted.handler.lambda_handler(gateway_event(method=method), CONTEXT)
        assert out["statusCode"] == 405 and out["headers"]["Allow"] == "POST"
    event = gateway_event({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, Origin="https://example.com")
    assert hosted.handler.lambda_handler(event, CONTEXT)["statusCode"] == 403, "a web page"
    bad = gateway_event()
    bad["body"] = "{not json"
    assert hosted.handler.lambda_handler(bad, CONTEXT)["statusCode"] == 400


def agentcore(hosted, tool, arguments):
    context = SimpleNamespace(client_context=SimpleNamespace(custom={"bedrockAgentCoreToolName": f"sg___{tool}"}))
    out = hosted.handler.lambda_handler(arguments, context)
    return json.loads(json.dumps(out))           # Lambda has to be able to send it


def test_hosted_through_agentcore(hosted):
    for name, arguments in CALLS.items():
        assert "error" not in agentcore(hosted, name, arguments), name
    assert "not found" in agentcore(hosted, "bus_service", {"service_no": "999"})["error"]
    assert "stop_code" in agentcore(hosted, "bus_arrivals", {})["error"]
    assert "Unknown tool" in agentcore(hosted, "nope", {})["error"]


def test_bus_data_function(package, monkeypatch):
    """Uses the web app's code, with the key from Parameter Store, and always answers CloudFormation"""
    import bus_data
    import datafn

    sent, seen = [], []
    monkeypatch.setattr(datafn.cfnresponse, "send", lambda e, c, status, *a, **k: sent.append(status))
    monkeypatch.setattr(datafn, "refresh", lambda s3: seen.append(datafn.KEY))
    monkeypatch.setattr(bus_data, "lta_key", lambda: "secret")
    monkeypatch.setitem(sys.modules, "boto3", SimpleNamespace(client=lambda name: SimpleNamespace(delete_object=lambda **k: seen.append(k["Key"]))))
    event = {"RequestType": "Create", "ResourceProperties": {"Bucket": "b"}, "PhysicalResourceId": "b"}
    bus_data.handler(event, CONTEXT)
    bus_data.handler({}, CONTEXT)
    assert sent == ["SUCCESS"] and seen == ["secret", "secret"]

    def no_key():
        raise RuntimeError("ParameterNotFound")

    monkeypatch.setattr(bus_data, "lta_key", no_key)
    bus_data.handler(event, CONTEXT)
    assert sent == ["SUCCESS"] * 2
    with pytest.raises(RuntimeError):
        bus_data.handler({}, CONTEXT)
    seen.clear()
    bus_data.handler({**event, "RequestType": "Delete"}, CONTEXT)
    assert sent == ["SUCCESS"] * 3 and len(seen) == 3, "the bucket is emptied, key or no key"


def test_cfnresponse(package, monkeypatch):
    import cfnresponse

    asked = []
    monkeypatch.setattr(cfnresponse.urllib.request, "urlopen", lambda r, timeout: asked.append(r) or io.BytesIO())
    cfnresponse.send({"StackId": "s", "RequestId": "r", "LogicalResourceId": "l", "ResponseURL": "https://example.com/x?y=1"}, CONTEXT, "SUCCESS", {}, "id")
    body = json.loads(asked[0].data)
    assert asked[0].method == "PUT" and body["Status"] == "SUCCESS" and body["PhysicalResourceId"] == "id"
    assert urllib.parse.urlsplit(asked[0].full_url).query == "y=1"


# ---------------------------------------------------------------- the templates
def test_agentcore_template_lists_the_current_tools():
    module = load_module(AGENTCORE / "tool_schema.py", "tool_schema_under_test")
    template = (AGENTCORE / "template.yaml").read_text()
    assert module.fill(template) == template, "run mcp-server/agentcore-gateway/tool_schema.py"
    assert [t["Name"] for t in module.tools()] == TOOLS


def test_hosted_template_is_closed_by_default():
    api = (HOSTED / "template.yaml").read_text()
    assert api.count("AWS::ApiGateway::Method\n") == api.count("ApiKeyRequired: true") == 1
    assert "AWS::Lambda::Url" not in api and "NoEcho" not in api, "no other way in, and no key passed to the stack"
    agentcore_template = (AGENTCORE / "template.yaml").read_text()
    assert re.search(r"AuthorizerType: !If \[UsesTokens, CUSTOM_JWT, AWS_IAM\]", agentcore_template)


def test_templates_lint(tmp_path):
    lint = shutil.which("cfn-lint", path=os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]]))
    if not lint:
        pytest.skip("cfn-lint is not installed")
    # `aws cloudformation package` puts the uploaded code's address in place of the folder
    packaged = tmp_path / "packaged.yaml"
    packaged.write_text((HOSTED / "template.yaml").read_text().replace("Code: .build/", "Code: { S3Bucket: example, S3Key: k }"))
    out = subprocess.run([lint, "-r", "ap-southeast-1", "--", str(packaged), str(AGENTCORE / "template.yaml")],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout
