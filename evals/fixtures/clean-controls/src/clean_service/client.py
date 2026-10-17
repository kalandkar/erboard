import requests

from clean_service.logger import logger


def fetch_external_records(endpoint_url: str, timeout: float = 10.0) -> dict:
    """Fetch external records with an explicit timeout configured."""
    logger.info("Fetching records from endpoint: %s with timeout: %s", endpoint_url, timeout)
    response = requests.get(endpoint_url, timeout=timeout)
    response.raise_for_status()
    return response.json()
