from clean_service.client import fetch_external_records
from clean_service.logger import logger


def process_external_feed(endpoint_url: str) -> dict:
    """Orchestrate data ingestion with full structured logging."""
    logger.info("Processing external feed: %s", endpoint_url)
    data = fetch_external_records(endpoint_url, timeout=5.0)
    logger.info("Retrieved %d records from feed", len(data.get("items", [])))
    return {"status": "success", "count": len(data.get("items", []))}
