"""Shared constants for tool and MCP stdio validation."""

#: Allowlist of stdio commands that may be used by MCP servers or built-in tools.
ALLOWED_STDIO_COMMANDS: frozenset[str] = frozenset({"python", "python3", "node"})

#: Shell metacharacters that are forbidden in MCP argv entries.
SHELL_META: frozenset[str] = frozenset(";&|`$\n\r")
