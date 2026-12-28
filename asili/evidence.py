"""The evidence ladder. See docs/01-scope.md.

The single rule that keeps a prediction from being read as a fact.
"""

TIERS = {
    "E0": "Traditional or ethnobotanical use reported only",
    "E1": "In-vitro or biochemical activity published",
    "E2": "Animal data published",
    "E3": "Human clinical trial data published",
    "E4": "Approved or marketed medicine derived",
    "C": "Computational prediction, no experimental evidence",
}

#: Tiers backed by an experiment, in increasing strength.
EXPERIMENTAL = ("E0", "E1", "E2", "E3", "E4")


def validate(tier: str) -> str:
    if tier not in TIERS:
        raise ValueError(
            f"unknown evidence tier {tier!r}; expected one of {', '.join(TIERS)}"
        )
    return tier


def describe(tier: str) -> str:
    return TIERS[validate(tier)]


def is_prediction(tier: str) -> bool:
    """`C` is not a low grade on the E-scale. It is a different kind of claim."""
    return validate(tier) == "C"


def label(tier: str) -> str:
    """How a tier must be rendered in prose, by agents included."""
    return "predicted" if is_prediction(tier) else f"evidence {tier}"
