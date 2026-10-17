from clean_service.client import fetch_external_records


def test_fetch_external_records_callable() -> None:
    assert callable(fetch_external_records)
