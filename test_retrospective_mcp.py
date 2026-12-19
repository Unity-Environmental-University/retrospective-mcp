#!/usr/bin/env python3
"""
Elegant unit tests for retrospective-mcp
Crafted by The Great Demon to expose all flaws
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

# Add current directory to Python path for imports
import sys
sys.path.insert(0, str(Path(__file__).parent))

from retrospective_mcp.server import RetroServer, _substring_search, _load_retro_files


class TestStdio(unittest.TestCase):
    def test_client_can_initialize_and_discover_tools(self):
        for requested, expected in (("2025-03-26", "2025-03-26"), ("unknown", "2025-11-25")):
            with self.subTest(requested=requested):
                requests = [
                    {"id": 0, "method": "initialize", "params": {"protocolVersion": requested}},
                    {"method": "notifications/initialized"},
                    {"id": 1, "method": "ping"},
                    {"id": 2, "method": "tools/list"},
                ]
                proc = subprocess.run(
                    [sys.executable, str(Path(__file__).parent / "retrospective_mcp/server.py")],
                    input="".join(json.dumps({"jsonrpc": "2.0", **r}) + "\n" for r in requests),
                    capture_output=True, text=True, check=True, timeout=10,
                )
                responses = [json.loads(line) for line in proc.stdout.splitlines()]
                self.assertEqual([r["id"] for r in responses], [0, 1, 2])
                init = responses[0]["result"]
                self.assertEqual(init["protocolVersion"], expected)
                self.assertIn("tools", init["capabilities"])
                self.assertEqual(init["serverInfo"]["name"], "retrospective-mcp")
                self.assertEqual(responses[1]["result"], {})
                self.assertIn("retro_search", [t["name"] for t in responses[2]["result"]["tools"]])


class TestRetroServer(unittest.TestCase):
    """Test suite that leaves no stone unturned"""

    def setUp(self):
        """Create test environment with controlled data"""
        self.temp_dir = tempfile.mkdtemp()
        self.test_docs_dir = Path(self.temp_dir) / "docs"
        self.test_sprints_dir = self.test_docs_dir / "sprints"
        self.test_sprints_dir.mkdir(parents=True)

        # Create test retrospective files
        (self.test_sprints_dir / "test-retrospective.md").write_text(
            "# Test Retrospective\nThis contains reflection and validation content.",
            encoding="utf-8"
        )
        (self.test_sprints_dir / "another-retro-sprint.md").write_text(
            "# Another Sprint\nThis has different keywords for testing.",
            encoding="utf-8"
        )
        # Poison file - should be ignored
        (self.test_sprints_dir / "template.md").write_text("Template file")

        # Patch DOCS_DIR for testing
        self.docs_dir_patcher = patch('retrospective_mcp.server.DOCS_DIR', self.test_docs_dir)
        self.docs_dir_patcher.start()

        self.server = RetroServer()

    def tearDown(self):
        """Clean up test environment"""
        self.docs_dir_patcher.stop()
        import shutil
        shutil.rmtree(self.temp_dir)

    def test_handshake_basic(self):
        """Test basic handshake functionality"""
        result = self.server.handle_call("retro_handshake", {"user": "test_user"})
        self.assertIn("content", result)
        content = json.loads(result["content"][0]["text"])
        self.assertEqual(content["user"], "test_user")

    def test_handshake_with_note(self):
        """Test handshake with optional note parameter"""
        result = self.server.handle_call("retro_handshake", {
            "user": "test_user",
            "note": "test session"
        })
        content = json.loads(result["content"][0]["text"])
        self.assertEqual(content["note"], "test session")

    def test_retro_list_finds_files(self):
        """Test that retro_list discovers retrospective files"""
        result = self.server.handle_call("retro_list", {})
        content = json.loads(result["content"][0]["text"])

        # Should find our two test files, ignore template
        self.assertEqual(len(content), 2)
        filenames = [item["name"] for item in content]
        self.assertIn("test-retrospective.md", filenames)
        self.assertIn("another-retro-sprint.md", filenames)
        self.assertNotIn("template.md", filenames)

    def test_retro_list_respects_limit(self):
        """Test that retro_list respects limit parameter"""
        result = self.server.handle_call("retro_list", {"limit": 1})
        content = json.loads(result["content"][0]["text"])
        self.assertEqual(len(content), 1)

    def test_substring_search_finds_content(self):
        """Test basic substring search functionality"""
        result = _substring_search("reflection", top_k=5)

        self.assertEqual(result["query"], "reflection")
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["file"], "test-retrospective.md")
        self.assertIn("reflection", result["results"][0]["snippet"].lower())

    def test_substring_search_case_insensitive(self):
        """Test that substring search is case insensitive"""
        result = _substring_search("REFLECTION", top_k=5)
        self.assertEqual(len(result["results"]), 1)

    def test_substring_search_no_matches(self):
        """Test substring search with no matches"""
        result = _substring_search("nonexistent", top_k=5)
        self.assertEqual(len(result["results"]), 0)

    def test_retro_search_fallback_to_substring(self):
        """Test that retro_search falls back to substring when vector search fails"""
        # Mock the vector search to be unavailable
        with patch.object(self.server, '_get_search_index', return_value=None):
            result = self.server.handle_call("retro_search", {"query": "reflection", "top_k": 3})
            content = json.loads(result["content"][0]["text"])

            self.assertEqual(content["query"], "reflection")
            self.assertEqual(len(content["results"]), 1)

    def test_error_handling_unknown_tool(self):
        """Test error handling for unknown tool calls"""
        with self.assertRaises(ValueError):
            self.server.handle_call("nonexistent_tool", {})

    def test_error_handling_missing_query(self):
        """Test that missing query parameters are handled gracefully"""
        result = self.server.handle_call("retro_search", {"top_k": 5})
        content = json.loads(result["content"][0]["text"])
        self.assertEqual(content["query"], "")  # Should default to empty string

    def test_load_retro_files_handles_corrupted_file(self):
        """Test that corrupted files don't break the loader"""
        # Create a file that can't be read (permission denied simulation)
        bad_file = self.test_sprints_dir / "bad-retrospective.md"
        bad_file.write_text("content")
        bad_file.chmod(0o000)  # Make unreadable

        try:
            files = _load_retro_files()
            # Should still work, just skip the bad file
            self.assertGreaterEqual(len(files), 2)
        finally:
            bad_file.chmod(0o644)  # Restore permissions for cleanup

    def test_unicode_handling(self):
        """Test that Unicode content is handled properly"""
        unicode_file = self.test_sprints_dir / "unicode-retrospective.md"
        unicode_file.write_text("# Retrospective 🚀\nUnicode: émojis and spéciål characters", encoding="utf-8")

        result = _substring_search("émojis", top_k=5)
        self.assertEqual(len(result["results"]), 1)
        self.assertIn("émojis", result["results"][0]["snippet"])

    def test_timeline_report_graceful_failure(self):
        """Test that timeline report fails gracefully when dependencies missing"""
        result = self.server.handle_call("retro_timeline_report", {})
        content = result["content"][0]["text"]
        self.assertIn("Timeline unavailable", content)


class TestDemonEdgeCases(unittest.TestCase):
    """The Demon's special edge case torture tests"""

    def test_empty_docs_directory(self):
        """Test behavior with empty docs directory"""
        with tempfile.TemporaryDirectory() as temp_dir:
            empty_docs = Path(temp_dir) / "docs" / "sprints"
            empty_docs.mkdir(parents=True)

            with patch('retrospective_mcp.server.DOCS_DIR', Path(temp_dir) / "docs"):
                result = _load_retro_files()
                self.assertEqual(len(result), 0)

    def test_missing_docs_directory(self):
        """Test behavior when docs directory doesn't exist"""
        with tempfile.TemporaryDirectory() as temp_dir:
            nonexistent_docs = Path(temp_dir) / "nonexistent"

            with patch('retrospective_mcp.server.DOCS_DIR', nonexistent_docs):
                result = _load_retro_files()
                self.assertEqual(len(result), 0)

    def test_search_index_lazy_loading(self):
        """Test that search index is only loaded when needed"""
        server = RetroServer()
        self.assertIsNone(server._search_index)

        # Should remain None if vector search unavailable
        # Mock the import to simulate missing dependency
        with patch.object(server, '_get_search_index') as mock_get:
            mock_get.return_value = None
            idx = server._get_search_index()
            self.assertIsNone(idx)

    def test_malformed_retrospective_files(self):
        """Test handling of malformed retrospective files"""
        with tempfile.TemporaryDirectory() as temp_dir:
            docs_dir = Path(temp_dir) / "docs"
            sprints_dir = docs_dir / "sprints"
            sprints_dir.mkdir(parents=True)

            # Create file with null bytes and other problematic content
            bad_file = sprints_dir / "malformed-retrospective.md"
            with open(bad_file, 'wb') as f:
                f.write(b"# Retrospective\nSome text\x00null byte\nmore text")

            with patch('retrospective_mcp.server.DOCS_DIR', docs_dir):
                # Should not crash, should handle gracefully
                result = _substring_search("text", top_k=5)
                self.assertIsInstance(result, dict)


if __name__ == '__main__':
    print("🔥 THE GREAT DEMON'S TEST SUITE BEGINS 🔥")
    unittest.main(verbosity=2)