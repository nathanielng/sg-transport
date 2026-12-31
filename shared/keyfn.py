import boto3, secrets
import cfnresponse

def handler(e, c):
 n = e["ResourceProperties"]["ParameterName"]
 try:
  p, s, t = e["ResourceProperties"], boto3.client("ssm"), e["RequestType"]
  mine = p["Create"] == "true"
  if t == "Delete":
   if mine:
    try:
     s.delete_parameter(Name=n)
    except s.exceptions.ParameterNotFound:
     pass
   return cfnresponse.send(e, c, "SUCCESS", {}, n)
  if mine and (t == "Create" or p["Nonce"] != e["OldResourceProperties"].get("Nonce")):
   v = secrets.token_urlsafe(32)
   s.put_parameter(Name=n, Value=v, Type="SecureString", Overwrite=True)
  else:
   v = s.get_parameter(Name=n, WithDecryption=True)["Parameter"]["Value"]
  cfnresponse.send(e, c, "SUCCESS", {"Value": v}, n, noEcho=True)
 except Exception as x:
  print(x)
  cfnresponse.send(e, c, "FAILED", {}, n, reason=str(x))
