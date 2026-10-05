"""Review synthesis layer for consolidating and deduplicating specialist findings."""

from erb.synthesis.agent import ReviewSynthesisAgent
from erb.synthesis.deduplication import (
    deduplicate_findings,
    finding_key,
    normalize_title,
    synthesize_deterministically,
)
from erb.synthesis.models import (
    ReviewSynthesis,
    ReviewTheme,
    SourceFinding,
    SynthesizedFinding,
)
from erb.synthesis.prompt import SYNTHESIS_PROMPT
from erb.synthesis.validator import (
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
