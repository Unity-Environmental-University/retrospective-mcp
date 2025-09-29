# retrospective-mcp

**Status**: Extracted from lisa_brain, functional with caching optimizations

## What it is
MCP server for retrospective search with vector embeddings and fallback to substring search.

## Fixed from original
- ✅ Configurable data directory via `RETROSPECTIVE_DOCS_DIR`
- ✅ Proper error handling for missing dependencies
- ✅ Cached search index (lazy-loaded, reuses embeddings)
- ✅ Clean JSON output format
- ✅ Transport discovery compatible (`-mcp-call` wrapper)

## Usage
```bash
# Via lxd_ghost
python3 lxd_ghost.py status  # Should show retrospective: OK

# Direct MCP call
echo '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"retro_search","arguments":{"query":"reflection","top_k":3}}}' | bin/retrospective-mcp
```

## Environment
- `RETROSPECTIVE_DOCS_DIR`: Override default docs location (optional)
- Dependencies: sentence-transformers (optional - falls back to substring search)

## Performance
- Uses cached embeddings from previous runs
- First run: ~2s (model loading + indexing)
- Subsequent runs: ~0.1s (cached embeddings)
- Fallback: substring search if vector deps unavailable