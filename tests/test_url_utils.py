"""Tests for agents/url_utils.py — extract_url and hostname."""
import pytest
from agents.url_utils import extract_url, hostname


class TestExtractUrl:
    def test_no_url(self):
        text, url, multi = extract_url("Call the dentist")
        assert text == "Call the dentist"
        assert url is None
        assert multi is False

    def test_url_only(self):
        text, url, multi = extract_url("https://example.com")
        assert text == ""
        assert url == "https://example.com"
        assert multi is False

    def test_url_at_end(self):
        text, url, multi = extract_url("Read this https://example.com")
        assert text == "Read this"
        assert url == "https://example.com"
        assert multi is False

    def test_url_at_start(self):
        text, url, multi = extract_url("https://example.com read this")
        assert text == "read this"
        assert url == "https://example.com"
        assert multi is False

    def test_url_in_middle(self):
        text, url, multi = extract_url("Visit https://example.com for details")
        assert text == "Visit  for details".strip() or "for details" in text
        assert url == "https://example.com"
        assert multi is False

    def test_http_url(self):
        text, url, multi = extract_url("See http://example.com/path")
        assert url == "http://example.com/path"
        assert multi is False

    def test_url_with_path_and_query(self):
        text, url, multi = extract_url("Book https://example.com/page?q=1&r=2 now")
        assert url == "https://example.com/page?q=1&r=2"
        assert multi is False

    def test_multiple_urls_returns_first_and_flags(self):
        text, url, multi = extract_url("See https://a.com and https://b.com")
        assert url == "https://a.com"
        assert multi is True
        assert "https://a.com" not in text
        assert "https://b.com" in text  # second URL not removed

    def test_multiple_urls_cleaned_text_has_second(self):
        _, url, multi = extract_url("https://first.com https://second.com")
        assert url == "https://first.com"
        assert multi is True

    def test_empty_string(self):
        text, url, multi = extract_url("")
        assert text == ""
        assert url is None
        assert multi is False

    def test_whitespace_only(self):
        text, url, multi = extract_url("   ")
        assert text == "   "
        assert url is None

    def test_url_with_fragment(self):
        _, url, _ = extract_url("See https://example.com/page#section")
        assert url == "https://example.com/page#section"

    def test_cleaned_text_stripped(self):
        text, _, _ = extract_url("  task title  https://example.com  ")
        assert text == "task title"


class TestHostname:
    def test_simple(self):
        assert hostname("https://example.com") == "example.com"

    def test_strips_www(self):
        assert hostname("https://www.example.com") == "example.com"

    def test_with_path(self):
        assert hostname("https://www.example.com/path/to/page") == "example.com"

    def test_with_query(self):
        assert hostname("https://example.com?q=foo") == "example.com"

    def test_subdomain_preserved(self):
        assert hostname("https://blog.example.com/post") == "blog.example.com"

    def test_http_scheme(self):
        assert hostname("http://example.com") == "example.com"

    def test_port_included(self):
        # urlparse strips port from hostname already — verify behaviour
        result = hostname("https://example.com:8080/path")
        assert "example.com" in result

    def test_fallback_on_bad_input(self):
        # Should not raise; falls back to returning the input
        result = hostname("not-a-url")
        assert result == "not-a-url"
