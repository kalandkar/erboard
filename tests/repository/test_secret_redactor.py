from __future__ import annotations

from erboard.repository.secret_redactor import redact_secrets


def test_redact_secrets_tier_a_provider_and_structured_tokens() -> None:
    sample = "\n".join(
        [
            'GOOGLE_KEY = "AIzaSyD-9xYzAbCdEfGhIjKlMnOpQrStUvWxYz12345"',
            'VERTEX_KEY = "AQ.Ab8RN6Lxa2FNlalC1gl07rPYp8uce7BXj3nE243_OIibtLZ-6g"',
            (
                "OPENROUTER = "
                '"sk-or-v1-0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"'
            ),
            'OPENAI = "sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"',
            'AWS_KEY = "AKIAIOSFODNN7EXAMPLE"',
            'GH = "ghp_1234567890abcdefghijklmnopqrstuvwxyz"',
            'SLACK = "xoxb-1234567890-123456789012-abcdefghijklmnopqrstuvwx"',
            (
                'JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.'
                "eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIn0."
                'SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"'
            ),
            'AUTH = "Bearer eyJ99887766554433221100aabbccddeeff"',
            'DB_URL = "postgres://user:RealP@ss123@host/db"',
        ]
    )

    res = redact_secrets(sample)

    assert res.redaction_count == 10
    assert "AIzaSyD" not in res.text
    assert "AQ.Ab8RN6" not in res.text
    assert "sk-or-v1-" not in res.text
    assert "sk-proj-" not in res.text
    assert "AKIAIOSFODNN7EXAMPLE" not in res.text
    assert "ghp_1234567890" not in res.text
    assert "xoxb-1234567890" not in res.text
    assert "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c" not in res.text
    assert "eyJ99887766554433221100aabbccddeeff" not in res.text
    assert "RealP@ss123" not in res.text

    assert "<REDACTED_SECRET:google_api_key>" in res.text
    assert "<REDACTED_SECRET:google_vertex_key>" in res.text
    assert "<REDACTED_SECRET:openrouter_api_key>" in res.text
    assert "<REDACTED_SECRET:openai_api_key>" in res.text
    assert "<REDACTED_SECRET:aws_access_key>" in res.text
    assert "<REDACTED_SECRET:github_token>" in res.text
    assert "<REDACTED_SECRET:slack_token>" in res.text
    assert "<REDACTED_SECRET:jwt_token>" in res.text
    assert "Bearer <REDACTED_SECRET:bearer_token>" in res.text
    assert "postgres://user:<REDACTED_SECRET:uri_password>@host/db" in res.text


def test_redact_secrets_multiline_pem_preserves_line_numbers() -> None:
    content = "\n".join(
        [
            "line_1 = 'before'",
            "-----BEGIN RSA PRIVATE KEY-----",
            "MIIEowIBAAKCAQEA1234567890abcdef",
            "more_key_material_here",
            "-----END RSA PRIVATE KEY-----",
            "line_6 = 'after'",
        ]
    )

    res = redact_secrets(content)
    lines = res.text.splitlines()

    assert res.redaction_count == 1
    assert "private_key_block" in res.categories
    assert "MIIEowIBAAKCAQEA" not in res.text
    assert len(lines) == len(content.splitlines())
    assert lines[0] == "line_1 = 'before'"
    assert lines[1] == "<REDACTED_SECRET:private_key_block>"
    assert lines[5] == "line_6 = 'after'"


def test_redact_secrets_tier_b_json_yaml_and_python_literals() -> None:
    content = "\n".join(
        [
            '{"ERB_GEMINI_API_KEY": "AQ.Ab8RN6Lxa2FNlalC1gl07rPYp8uce7BXj3nE243_OIibtLZ-6g"}',
            'db_password: "ProdPassword!99"',
            'api_key = "real_random_secret_987654321"',
            "redis_password: BareProdPass!77",
        ]
    )

    res = redact_secrets(content)

    assert res.redaction_count == 4
    assert "AQ.Ab8RN6" not in res.text
    assert "ProdPassword!99" not in res.text
    assert "real_random_secret_987654321" not in res.text
    assert "BareProdPass!77" not in res.text
    assert '{"ERB_GEMINI_API_KEY": "<REDACTED_SECRET:google_vertex_key>"}' in res.text
    assert 'db_password: "<REDACTED_SECRET:password>"' in res.text
    assert 'api_key = "<REDACTED_SECRET:generic_secret>"' in res.text
    assert "redis_password: <REDACTED_SECRET:password>" in res.text


def test_redact_secrets_preserves_non_secrets_and_placeholders() -> None:
    safe_content = "\n".join(
        [
            'dict_key = "user_id"',
            'cache_key = "session:123"',
            'primary_key = "id"',
            'key_name = "ERB_GEMINI_API_KEY"',
            'api_key = os.getenv("ERB_GEMINI_API_KEY")',
            "token = process.env.AUTH_TOKEN",
            '{"ERB_GEMINI_API_KEY": "REPLACE_WITH_GEMINI_KEY_1"}',
            'api_key = "dummy-guardrail-key"',
            'masked = "AQ.…Z-6g"',
            'doc_hint = "AIza..."',
            'db_url = "postgres://user:password@localhost/app"',
            'api_key_env = "ERB_GEMINI_API_KEY"',
        ]
    )

    res = redact_secrets(safe_content)

    assert res.redaction_count == 0
    assert res.categories == ()
    assert res.text == safe_content
