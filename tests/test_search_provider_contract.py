from utils.tavily_client import _normalize_results
from utils.safe_urls import safe_public_http_url


def test_search_provider_contract_discards_unsafe_urls_and_bounds_content():
    results = _normalize_results(
        {
            "results": [
                {"title": "local", "url": "http://127.0.0.1/private", "content": "secret", "score": 1},
                {"title": "valid" * 200, "url": "https://example.com/source", "content": "evidence" * 1000, "score": 4},
                "malformed row",
            ]
        },
        5,
    )

    assert results is not None
    assert len(results) == 1
    assert len(results[0]["title"]) == 500
    assert len(results[0]["content"]) == 4000
    assert results[0]["score"] == 1.0


def test_public_url_validation_rejects_local_and_credentialed_targets():
    assert safe_public_http_url("https://example.com/research") == "https://example.com/research"
    assert safe_public_http_url("http://localhost/admin") is None
    assert safe_public_http_url("http://10.0.0.8/private") is None
    assert safe_public_http_url("http://[::1]/private") is None
    assert safe_public_http_url("https://trusted.example@evil.com/path") is None


def test_search_provider_contract_marks_malformed_result_envelopes():
    assert _normalize_results({"results": "not-a-list"}, 5) is None
    assert _normalize_results(None, 5) is None
