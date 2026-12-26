"""Answers CloudFormation. Lambda only provides its own cfnresponse to functions written inside a template."""
import json
import urllib.request


def send(event, context, status, data, physical_id=None, noEcho=False, reason=None):
    body = json.dumps({
        "Status": status, "Reason": reason or f"See the log {context.log_stream_name}",
        "PhysicalResourceId": physical_id or context.log_stream_name, "StackId": event["StackId"],
        "RequestId": event["RequestId"], "LogicalResourceId": event["LogicalResourceId"], "NoEcho": noEcho, "Data": data,
    }).encode()
    # the address is signed for a request with no content type
    request = urllib.request.Request(event["ResponseURL"], data=body, method="PUT", headers={"Content-Type": ""})
    urllib.request.urlopen(request, timeout=10).close()
