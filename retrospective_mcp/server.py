#!/usr/bin/env python3
"""
Retrospective MCP Server (stdio)

MVP stdio MCP exposing retrospective utilities as tools:
- retro_handshake(user, note?) -> ok
- retro_list(filters?) -> basic listing of retrospectives found
- retro_search(query, top_k?) -> substring-first; vector search if deps available
- retro_timeline_report() -> text report via utils.retrospective_timeline

Safe defaults:
- No network required. If sentence-transformers not available, search falls back to substring only.
"""
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict

PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")


# Configurable data directory - defaults to sibling lisa_brain but can be overridden
REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = Path(os.environ.get("RETROSPECTIVE_DOCS_DIR",
                               REPO_ROOT.parent / "lisa_brain" / ".local_context" / "docs"))


def mcp_result_text(text: str) -> Dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


def list_tools() -> Dict[str, Any]:
    return {
        "tools": [
            {"name": "retro_handshake", "description": "Register or verify user", "inputSchema": {"type": "object", "properties": {"user": {"type": "string"}, "note": {"type": "string"}}, "required": ["user"]}},
            {"name": "retro_list", "description": "List retrospectives discovered in docs/sprints", "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer"}}, "required": []}},
            {"name": "retro_search", "description": "Search retrospectives (substring; vector if available)", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "top_k": {"type": "integer"}}, "required": ["query"]}},
            {"name": "retro_timeline_report", "description": "Generate timeline report across retrospectives", "inputSchema": {"type": "object", "properties": {} , "required": []}},
        ]
    }


def _load_retro_files() -> list:
    # Match files containing 'retrospective' OR 'retro' (more flexible)
    retro_files = list((DOCS_DIR / "sprints").glob("*retrospective*.md"))
    retro_files.extend((DOCS_DIR / "sprints").glob("*retro*.md"))
    # Remove duplicates and templates
    files = list(set(retro_files))
    files = [f for f in files if not f.name.endswith("template.md")]
    items = []
    for f in sorted(files):
        try:
            txt = f.read_text(encoding="utf-8")
            items.append({"file": str(f), "name": f.name, "chars": len(txt)})
        except Exception:
            continue
    return items


def _substring_search(query: str, top_k: int = 5) -> Dict[str, Any]:
    results = []
    # Use same file discovery pattern as _load_retro_files
    retro_files = list((DOCS_DIR / "sprints").glob("*retrospective*.md"))
    retro_files.extend((DOCS_DIR / "sprints").glob("*retro*.md"))
    files = list(set(retro_files))

    for f in files:
        if f.name.endswith("template.md"):
            continue
        try:
            content = f.read_text(encoding="utf-8")
        except Exception:
            continue
        low = content.lower()
        q = query.lower()
        if q in low:
            idx = low.find(q)
            start = max(0, idx - 60)
            end = min(len(content), idx + len(q) + 60)
            snippet = content[start:end].replace("\n", " ")
            results.append({"file": f.name, "snippet": f"...{snippet}..."})
    results = results[:top_k]
    return {"query": query, "results": results}


def _vector_search(query: str, top_k: int = 5) -> Dict[str, Any]:
    try:
        from utils.retrospective_search import RetrospectiveSearchIndex
    except Exception:
        # Fallback
        return _substring_search(query, top_k)
    idx = RetrospectiveSearchIndex()
    count = idx.scan_retrospectives(DOCS_DIR)
    if count == 0:
        return {"query": query, "results": []}
    try:
        idx.build_vector_index(force_rebuild=False)
        results, stats = idx.search(query, top_k=top_k)
        out = []
        for r in results:
            out.append({
                "file": Path(r.file_path).name,
                "score": round(float(r.combined_score), 3),
                "snippet": (r.matching_snippets[0] if r.matching_snippets else "")
            })
        return {"query": query, "results": out, "stats": {
            "total_results": stats.total_results,
            "time_ms": round(float(stats.total_time_ms), 1)
        }}
    except Exception:
        # Model not available or other issue; fallback
        return _substring_search(query, top_k)


class RetroServer:
    def __init__(self):
        self._search_index = None

    def _get_search_index(self):
        """Lazy-load and cache the search index"""
        if self._search_index is None:
            try:
                from utils.retrospective_search import RetrospectiveSearchIndex
                self._search_index = RetrospectiveSearchIndex()
                count = self._search_index.scan_retrospectives(DOCS_DIR)
                if count > 0:
                    self._search_index.build_vector_index(force_rebuild=False)
            except Exception:
                self._search_index = False  # Mark as unavailable
        return self._search_index if self._search_index is not False else None

    def handle_call(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if name == "retro_handshake":
            user = args.get("user", "")
            note = args.get("note", "")
            return mcp_result_text(json.dumps({"user": user, "note": note, "repo": str(REPO_ROOT)}))

        if name == "retro_list":
            limit = int(args.get("limit", 50))
            items = _load_retro_files()[:limit]
            return mcp_result_text(json.dumps(items, ensure_ascii=False))

        if name == "retro_search":
            q = args.get("query", "")
            k = int(args.get("top_k", 5))

            # Use cached index if available
            idx = self._get_search_index()
            if idx:
                try:
                    results, stats = idx.search(q, top_k=k)
                    out = []
                    for r in results:
                        out.append({
                            "file": Path(r.file_path).name,
                            "score": round(float(r.combined_score), 3),
                            "snippet": (r.matching_snippets[0] if r.matching_snippets else "")
                        })
                    res = {"query": q, "results": out, "stats": {
                        "total_results": stats.total_results,
                        "time_ms": round(float(stats.total_time_ms), 1)
                    }}
                except Exception:
                    res = _substring_search(q, k)
            else:
                res = _substring_search(q, k)

            return mcp_result_text(json.dumps(res, ensure_ascii=False))

        if name == "retro_timeline_report":
            try:
                from utils.retrospective_timeline import RetrospectiveTimeline
                tl = RetrospectiveTimeline(DOCS_DIR)
                tl.load_retrospectives_with_dates()
                text = tl.generate_timeline_report()
                return mcp_result_text(text)
            except Exception as e:
                return mcp_result_text(f"Timeline unavailable: {e}")

        raise ValueError(f"Unknown tool: {name}")


def main():
    server = RetroServer()
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        try:
            req = json.loads(line)
            method = req.get('method')
            if 'id' not in req:
                continue  # JSON-RPC notifications have no response.
            _id = req.get('id')
            if method == 'initialize':
                requested = (req.get("params") or {}).get("protocolVersion")
                resp = {"jsonrpc": "2.0", "id": _id, "result": {
                    "protocolVersion": requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[-1],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "retrospective-mcp", "version": "0.1.0"},
                }}
            elif method == 'ping':
                resp = {"jsonrpc": "2.0", "id": _id, "result": {}}
            elif method == 'tools/list':
                resp = {"jsonrpc": "2.0", "id": _id, "result": list_tools()}
            elif method == 'tools/call':
                params = req.get('params') or {}
                name = params.get('name')
                args = params.get('arguments') or {}
                try:
                    result = server.handle_call(name, args)
                    resp = {"jsonrpc": "2.0", "id": _id, "result": result}
                except Exception as e:
                    resp = {"jsonrpc": "2.0", "id": _id, "error": {"code": -32603, "message": f"Internal error: {e}"}}
            else:
                resp = {"jsonrpc": "2.0", "id": _id, "error": {"code": -32601, "message": "Method not found"}}
        except Exception as e:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {e}"}}
        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()


if __name__ == '__main__':
    main()

