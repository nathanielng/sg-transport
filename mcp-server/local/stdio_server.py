#!/usr/bin/env python3
"""
The MCP server on your own computer, over stdio: an MCP client such as Claude Desktop or Claude Code starts it.

Keys come from .env in the repository, or the environment:
    LTA_API_KEY                       required
    ONEMAP_EMAIL, ONEMAP_PASSWORD     optional: postal codes, addresses and OneMap's journey planner
"""
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "mcp-server")]

import transport_core  # noqa: E402
from sg_mcp import make_server  # noqa: E402


def main():
    # stdout carries the protocol, so the log goes to stderr (logging's default)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    load_dotenv(ROOT / ".env")
    transport = transport_core.load_local()          # stops here, saying why, when there is no LTA key
    logging.info("sg-transport MCP server ready")
    make_server(lambda: transport).run()


if __name__ == "__main__":
    main()
