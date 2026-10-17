from unittest.mock import patch

from clean_service.service import process_external_feed


@patch("clean_service.client.requests.get")
def test_process_external_feed_integration(mock_get) -> None:
    mock_get.return_value.json.return_value = {"items": [{"id": 1}, {"id": 2}]}
    result = process_external_feed("https://api.example.com/feed")
    assert result["status"] == "success"
    assert result["count"] == 2
