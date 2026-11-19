"""Review synthesis layer for consolidating and deduplicating specialist findings."""

from erboard.synthesis.agent import ReviewSynthesisAgent
from erboard.synthesis.deduplication import (
    deduplicate_findings,
    finding_key,
    normalize_title,
    synthesize_deterministically,
)
from erboard.synthesis.models import (
    ReviewSynthesis,
    ReviewTheme,
    SourceFinding,
    SynthesizedFinding,
)
from erboard.synthesis.prompt import SYNTHESIS_PROMPT
from erboard.synthesis.validator import (
    SynthesisValidationError,
    SynthesisValidator,
)

__all__ = [
    "ReviewSynthesis",
    "ReviewSynthesisAgent",
    "ReviewTheme",
    "SourceFinding",
    "SynthesizedFinding",
    "SynthesisValidationError",
    "SynthesisValidator",
    "SYNTHESIS_PROMPT",
    "deduplicate_findings",
    "finding_key",
    "normalize_title",
    "synthesize_deterministically",
]
