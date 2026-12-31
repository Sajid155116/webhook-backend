import pytest
from app.modules.endpoints.curl import CurlParseError, parse_curl, tokenize_curl


def test_parse_common_curl_options() -> None:
    parsed = parse_curl(
        """
        curl --request POST \\
          'https://api.example.com/orders?source=webhook' \\
          --header 'Authorization: Bearer example-token' \\
          --header 'Content-Type: application/json' \\
          --data '{
            "order_id": "ORD-1001",
            "status": "created"
          }'
        """
    )
    assert parsed.http_method == "POST"
    assert parsed.url == "https://api.example.com/orders"
    assert parsed.query_params[0]["key"] == "source"
    assert parsed.auth_type == "bearer"
    assert parsed.auth_config["token"] == "example-token"
    assert parsed.body_type == "json"
    assert "ORD-1001" in str(parsed.body_template)
    assert any("credentials" in warning.lower() or "bearer" in warning.lower() for warning in parsed.warnings)


def test_parse_quoted_and_escaped_values() -> None:
    tokens = tokenize_curl(
        r"""curl -X POST "https://api.example.com/hooks" -H "X-Note: hello \"world\"" --data-raw '{"ok": true}'"""
    )
    assert tokens[0] == "curl"
    parsed = parse_curl(r"""curl -X POST "https://api.example.com/hooks" --data-raw "{\"ok\": true}" """)
    assert parsed.body_type == "json"
    assert parsed.http_method == "POST"


def test_reject_unsupported_curl_option() -> None:
    with pytest.raises(CurlParseError, match="Unsupported"):
        parse_curl("curl --proxy http://127.0.0.1:8080 https://api.example.com")


def test_parse_chrome_copied_curl_flags() -> None:
    parsed = parse_curl(
        "curl --location --globoff 'https://api.example.com/orders' "
        "--header 'Content-Type: application/json' --data '{\"ok\":true}'"
    )
    assert parsed.http_method == "POST"
    assert parsed.url == "https://api.example.com/orders"
    assert parsed.follow_redirects is True
    assert any("redirect" in warning.lower() for warning in parsed.warnings)


def test_parse_basic_auth_and_get_mode() -> None:
    parsed = parse_curl("curl -G --user alice:secret --url 'https://api.example.com/search' --data 'q=orders'")
    assert parsed.http_method == "GET"
    assert parsed.auth_type == "basic"
    assert parsed.auth_config["username"] == "alice"
    assert parsed.query_params[-1]["key"] == "q"
