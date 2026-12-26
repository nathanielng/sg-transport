"""The LTA key, from Parameter Store. Only its name is in the template and the functions' settings."""
import os


def lta_key():
    import boto3

    found = boto3.client("ssm").get_parameter(Name=os.environ["LTA_KEY_PARAMETER"], WithDecryption=True)
    return found["Parameter"]["Value"]
