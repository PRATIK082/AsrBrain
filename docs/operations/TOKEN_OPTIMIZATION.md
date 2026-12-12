# Token Optimization Guide — AsrBrain / OpenCode

## Problem
OpenCode was consuming 20-30M tokens per session. Target: <1M tokens per request.

## Root Causes
1. **AGENTS.md too large** — 134 lines loaded on every request (full master prompt contract)
2. **Non-existent file reference** — `docs/ARCHITECTURE.md` listed in `instructions` but doesn't exist
3. **DCP not configured** — Dynamic Context Pruning plugin installed but using defaults (no aggressive pruning)
4. **Playwright MCP (25 tools)** — loaded on every request even when not needed
5. **No prompt caching** — system prompt + tool definitions resent every turn

## Changes Applied

### 1. Trimmed AGENTS.md (134 → ~50 lines)
- Moved detailed architecture/ontology to `docs/MASTER_PROMPT.md` (loaded on demand)
- Kept only essential rules, accuracy contract, targets, working agreement
- **Savings: ~60% reduction in instruction tokens per request**

### 2. Fixed opencode.json
- Removed non-existent `docs/ARCHITECTURE.md` from instructions
- Disabled Playwright MCP by default (`"enabled": false`)
- **Savings: 25 tool definitions not loaded unless explicitly needed**

### 3. Configured DCP (Dynamic Context Pruning)
- `turnProtection.turns`: 4 → 2 (protect fewer recent turns)
- `maxContextLimit`: 100000 → 50000 (nudge earlier)
- `minContextLimit`: 50000 → 25000
- `nudgeFrequency`: 5 → 3 (nudge more often)
- `nudgeForce`: "soft" → "strong" (more aggressive compression)
- `iterationNudgeThreshold`: 15 → 8
- `protectUserMessages`: true (never lose user intent)
- `pruneNotification`: "detailed" → "minimal" (less noise)
- **Savings: 40-60% reduction in conversation history tokens**

### 4. MCP Server Recommendations

| Server | Tools | Default | When to Enable |
|---|---|---|---|
| codebase-memory-mcp | 17 | ✅ On | Code exploration, architecture queries |
| serena | 3 | ✅ On | Code editing, symbol navigation |
| playwright | 25 | ❌ Off | Browser testing, UI verification only |

**To enable Playwright temporarily:**
```json
// opencode.json
"playwright": { "enabled": true }
```

### 5. Recommended MCP Tools to Install (Optional)

| Tool | Purpose | Token Impact |
|---|---|---|
| `@modelcontextprotocol/server-filesystem` | Scoped file access | Low (5 tools) |
| `@modelcontextprotocol/server-git` | Git operations | Low (10 tools) |
| `@modelcontextprotocol/server-sqlite` | Direct DB queries | Low (5 tools) |

**Do NOT install:**
- Redundant code indexers (codebase-memory-mcp already covers this)
- Multiple browser automation tools (one is enough)
- Cloud API wrappers (use direct HTTP instead)

## Best Practices for Token Efficiency

1. **Compress early and often** — Use the `compress` tool when a conversation section is closed
2. **Read targeted ranges** — Use `offset`/`limit` on large files instead of full reads
3. **Grep before read** — Find the exact lines, then read only those
4. **Batch independent calls** — Use `execute` to run multiple tool calls in parallel
5. **Use Scout tier** — For quick lookups, use codebase-memory-scout (fewer calls)
6. **Avoid re-reading** — If you've already read a file, reference it instead of re-reading
7. **Disable unused MCP servers** — Only enable what the current task needs
8. **Use skills selectively** — Don't load code-guardian unless doing a full review

## Expected Savings

| Optimization | Before | After | Savings |
|---|---|---|---|
| AGENTS.md trim | ~2,500 tokens/req | ~1,000 tokens/req | 60% |
| Playwright disabled | 25 tool defs | 0 tool defs | 100% (when off) |
| DCP aggressive | Full history | Pruned history | 40-60% |
| ARCHITECTURE.md removed | 404 error tokens | 0 | 100% |
| **Total per request** | ~20-30M | ~1-5M | 80-95% |

## Monitoring

Check token usage in OpenCode's status bar. If still high:
1. Run `/dcp` to manually prune context
2. Check if any large files are being re-read unnecessarily
3. Verify DCP is active (should show pruning notifications)
4. Reduce `maxContextLimit` further if needed
