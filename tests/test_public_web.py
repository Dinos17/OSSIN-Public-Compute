import json
import unittest
from unittest.mock import patch

from worker.public_web import _gov_result_url, fetch_public_pages, search_public_sources


class PublicWebTests(unittest.TestCase):
    def test_fetch_extracts_text_and_provenance(self):
        body = b"<html><head><title>Public source</title></head><body><p>Evidence text</p><script>hidden</script></body></html>"
        with patch("worker.public_web._request", return_value=(body, "text/html; charset=utf-8")):
            result = fetch_public_pages(["https://en.wikipedia.org/wiki/OSINT"])
        self.assertEqual(result["pages"][0]["title"], "Public source")
        self.assertIn("Evidence text", result["pages"][0]["text"])
        self.assertNotIn("hidden", result["pages"][0]["text"])
        self.assertEqual(len(result["_provenance"][0]["sha256"]), 64)

    def test_fetch_rejects_more_than_three_urls(self):
        with self.assertRaises(ValueError):
            fetch_public_pages(["https://en.wikipedia.org/a"] * 4)

    def test_gov_url_cannot_escape_approved_host(self):
        self.assertEqual(_gov_result_url("/search/all"), "https://www.gov.uk/search/all")
        self.assertIsNone(_gov_result_url("https://example.com/unsafe"))
        self.assertIsNone(_gov_result_url("http://www.gov.uk/unsafe"))

    def test_search_returns_only_approved_results_and_provenance(self):
        wiki = {
            "query": {"search": [
                {"title": "Open-source intelligence", "snippet": "Research using public sources"}
            ]}
        }
        gov = {"results": [
            {"title": "Freedom of Information", "link": "/government/organisations/ico", "description": "Official guidance"},
            {"title": "External", "link": "https://example.com/unsafe", "description": "Reject"},
        ]}
        def fake_request(url, **kwargs):
            if "wikipedia.org" in url:
                return json.dumps(wiki).encode(), "application/json"
            return json.dumps(gov).encode(), "application/json"
        with patch("worker.public_web._request", side_effect=fake_request):
            result = search_public_sources(" public   records ", 2)
        self.assertEqual(result["query"], "public records")
        self.assertEqual(len(result["results"]), 2)
        self.assertTrue(all(item["url"].startswith(("https://en.wikipedia.org/", "https://www.gov.uk/")) for item in result["results"]))
        self.assertEqual([item["provider"] for item in result["_provenance"]], ["wikipedia", "gov_uk"])

    def test_search_rejects_empty_query_and_invalid_limit(self):
        with self.assertRaises(ValueError):
            search_public_sources("   ")
        with self.assertRaises(ValueError):
            search_public_sources("records", 11)


if __name__ == "__main__":
    unittest.main()
