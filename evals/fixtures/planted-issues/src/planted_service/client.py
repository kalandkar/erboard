import requests


def fetch_external_records(endpoint_url: str) -> dict:
    """Fetch external records without specifying any HTTP timeout."""
    response = requests.get(endpoint_url)
    return response.json()
