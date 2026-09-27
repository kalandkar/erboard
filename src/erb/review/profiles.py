from enum import StrEnum


class ReviewProfile(StrEnum):
    FULL = "full"
    ARCHITECTURE = "architecture"
    SECURITY = "security"
    PERFORMANCE = "performance"
    RELIABILITY = "reliability"
    QUALITY = "quality"
