import boto3, base64, gzip
import cfnresponse

def handler(e, c):
 p = e["ResourceProperties"]
 b = p["Bucket"]
 pid = b + "/" + p["Key"]
 files = [{"Key": p["Key"], "Type": "text/html; charset=utf-8", "Content": p.get("Content")}] + p.get("Assets", [])
 try:
  s = boto3.client("s3")
  for f in files:
   if e["RequestType"] == "Delete":
    s.delete_object(Bucket=b, Key=f["Key"])
   else:
    s.put_object(Bucket=b, Key=f["Key"], ContentType=f["Type"], Body=gzip.decompress(base64.b64decode(f["Content"])))
  cfnresponse.send(e, c, "SUCCESS", {}, pid)
 except Exception as x:
  print(x)
  cfnresponse.send(e, c, "FAILED", {}, pid, reason=str(x))
