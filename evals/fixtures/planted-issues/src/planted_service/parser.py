import pickle
from typing import Any


def deserialize_request_data(payload: bytes) -> Any:
    """Insecure deserialization using pickle directly on untrusted request data."""
    return pickle.loads(payload)
