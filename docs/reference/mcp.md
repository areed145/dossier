# MCP server

`dossier mcp` on stdio, or `dossier mcp --transport http --port 8107`. Every tool only reads.

| Tool | Gives |
|---|---|
| `search_documents(q, entity, project, type, document_id, limit)` | What documents say about a thing, with these words, or both. Each fact has `cite` |
| `list_documents(project, type, q)` | Drawings, procedures and tables |
| `list_limits(entity, project)` | The limits that documents give for a thing's readings |
| `list_connections(document_id, project)` | What the drawings join, and whether Lattice has it |
| `list_projects()` | The projects Dossier reads for |

There is no tool to settle a name, a connection or a version: a person does that.
