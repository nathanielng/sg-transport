# Local MCP server

Runs on your computer. The MCP client starts it and talks to it over stdin and stdout, so nothing listens on the network. Needs Python 3.11 or later.

## Set up

From the repository's folder:

```bash
uv pip install -r mcp-server/local/requirements.txt    # into ~/.venv or whichever environment is active
cp .env.example .env                                   # if you have none yet; then add your LTA_API_KEY
```

`ONEMAP_EMAIL` and `ONEMAP_PASSWORD` in `.env` are optional.

## Connect Claude Code

```bash
claude mcp add --scope user sg-transport -- ~/.venv/bin/python "$PWD/mcp-server/local/stdio_server.py"
```

## Connect Claude Desktop

In **Settings > Developer > Edit Config**, add this with your own paths (whole ones, without `~`), then restart Claude Desktop:

```json
{
  "mcpServers": {
    "sg-transport": {
      "command": "/Users/you/.venv/bin/python",
      "args": ["/Users/you/sg-transport/mcp-server/local/stdio_server.py"]
    }
  }
}
```

Other clients that start stdio servers take the same command and argument.

## Good to know

- The first question of the day takes some seconds, while LTA's bus lists are fetched. They are kept in the temp folder for a day, and shared with `local_server.py` and `sg_transport.py`.
- Its log goes to stderr, which clients keep in their own logs.
- If it stops at once with "LTA_API_KEY is not set", `.env` is missing or has no key.
