"""Copies LTA's bus lists to this stack's S3 bucket, with the web app's code (shared/datafn.py)."""
import logging

import datafn
from settings import lta_key


def handler(event, context):
    if event.get("RequestType") != "Delete":
        try:
            datafn.KEY = lta_key()
        except Exception:                   # CloudFormation still has to be answered. Without the copy, LTA is asked directly.
            logging.exception("could not read the LTA key")
            if not event.get("RequestType"):
                raise
    return datafn.handler(event, context)
