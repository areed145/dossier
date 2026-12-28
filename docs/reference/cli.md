# Command line

`dossier [--config FILE] <command>`

| Command | Does |
|---|---|
| `serve [--host] [--port]` | The HTTP API and the web page, looking at the sources as it runs |
| `mcp [--transport stdio\|http] [--host] [--port]` | The MCP server; over HTTP on port 8107 |
| `look [--site SITE] [--json]` | Look at the sources once, now |
| `search WORDS… [--limit N] [--json]` | What documents say with these words in it |
| `check [--setup FILE]` | Check the config file, and a site's setup, without starting anything |
| `demo [--port]` | Run alone, with a made-up oilfield |
