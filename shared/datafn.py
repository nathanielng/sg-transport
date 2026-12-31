import cfnresponse
# @@SHARED@@

# Fewer rows than this means LTA's answer was cut short: keep the copy there is. (LTA has about 5,200 stops and 27,000 route rows.)
LEAST = {"BusStops": 3000, "BusRoutes": 15000, "BusServices": 300}


def refresh(s3):
 for name in LISTS:
  rows = from_lta(name)
  if len(rows) < LEAST[name]:
   raise ValueError(f"LTA gave only {len(rows)} rows of {name}")
  s3.put_object(Bucket=SHARED_BUCKET, Key=shared_key(name), Body=gzip.compress(json.dumps(rows).encode()),
                ContentType="application/gzip")
  print("stored", name, len(rows))


def handler(e, c):
 """Called by CloudFormation, with a RequestType, and by the API function, with nothing"""
 import boto3
 s3, t = boto3.client("s3"), e.get("RequestType")
 if t == "Delete":
  try:
   for name in LISTS:
    s3.delete_object(Bucket=e["ResourceProperties"]["Bucket"], Key=shared_key(name))
   return cfnresponse.send(e, c, "SUCCESS", {}, e["PhysicalResourceId"])
  except Exception as x:
   print(x)
   return cfnresponse.send(e, c, "FAILED", {}, e["PhysicalResourceId"], reason=str(x))
 if t:
  # Answer first: a deployment should not wait for LTA, or fail when LTA does. Without the copy the API still works.
  cfnresponse.send(e, c, "SUCCESS", {}, e["ResourceProperties"]["Bucket"])
 refresh(s3)                # if it fails, Lambda tries twice more
