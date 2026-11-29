# Arca MCP Server (for Gemini CLI)

Local stdio MCP server that connects **Gemini CLI** (or any MCP-compatible assistant) directly to your live Arca Personal Finance & Wealth OS API using a revocable Personal API Key.

## Setup

1. Generate a Personal API Key in **Arca → Hub → MCP & API Keys**.
2. Add the server to `~/.gemini/settings.json`:

```json
{
  "mcpServers": {
    "arca": {
      "command": "uv",
      "args": [
        "--directory",
        "/Users/hardikkhandelwal/Data/projects/arca/mcp",
        "run",
        "arca-mcp"
      ],
      "env": {
        "ARCA_API_URL": "https://arca.hardikkhandelwal.com/api/key/v1",
        "ARCA_API_KEY": "arca_your_personal_key_here"
      }
    }
  }
}
```
