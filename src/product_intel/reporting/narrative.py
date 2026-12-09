"""Rule-based narrative (spec 08 §4 fallback): used when the LLM summary is unavailable."""

from __future__ import annotations

from product_intel.reporting.models import ComparisonNarrative
from product_intel.tools.product_comparison import ProductComparison

NAME_BY_KEY = {"product_1": "Product 1", "product_2": "Product 2"}
FALLBACK_WARNING = "AI summary unavailable; generated from rules."
# Attributes worth a bullet, in order of importance.
BULLET_ATTRIBUTES = (
    "value_score",
    "price",
    "bayesian_rating",
    "reviews_count",
    "discount_pct",
    "is_best_seller",
    "bought_in_last_month",
)


def _short_title(title: str, limit: int = 60) -> str:
    return title if len(title) <= limit else title[: limit - 1].rstrip() + "…"


def _bullet(label: str, text: str) -> str:
    line = f"{label}: {text}"
    return line if len(line) <= 120 else line[:119] + "…"


def fallback_narrative(c: ProductComparison) -> ComparisonNarrative:
    attrs = {a.attribute: a for a in c.attributes}
    advantages: dict[str, list[str]] = {"product_1": [], "product_2": []}
    for key in BULLET_ATTRIBUTES:
        a = attrs.get(key)
        if a is None or a.winner not in advantages:
            continue
        mine, theirs = (
            (a.display_1, a.display_2) if a.winner == "product_1" else (a.display_2, a.display_1)
        )
        text = "Amazon best seller" if key == "is_best_seller" else f"{mine} vs {theirs}"
        if len(advantages[a.winner]) < 5:
            label_text = text if key == "is_best_seller" else _bullet(a.label, text)
            advantages[a.winner].append(label_text[:120])

    s1, s2 = c.value_scores
    t1, t2 = _short_title(c.product_1.title), _short_title(c.product_2.title)
    parts = [f"This report compares {t1} (Product 1) with {t2} (Product 2)."]
    price = attrs["price"]
    if price.difference:
        parts.append(price.difference + ".")
    rating = attrs["rating"]
    if rating.winner in NAME_BY_KEY and rating.difference:
        parts.append(rating.difference + ".")
    parts.append(f"Value scores are {s1:.1f} and {s2:.1f} out of 100.")
    summary = " ".join(parts)

    winner = c.overall_winner
    if winner == "tie":
        recommendation = (
            "Both products offer similar overall value. Choose by brand, design or the "
            "features that matter most to you."
        )
    else:
        best = c.product_1 if winner == "product_1" else c.product_2
        other = "product_2" if winner == "product_1" else "product_1"
        recommendation = (
            f"{NAME_BY_KEY[winner]} ({_short_title(best.title)}) offers the better overall "
            f"value (score {max(s1, s2):.1f} vs {min(s1, s2):.1f})."
        )
        if advantages[other]:
            recommendation += (
                f" {NAME_BY_KEY[other]} still suits buyers who care most about "
                f"{advantages[other][0].split(':')[0].lower()}."
            )
    return ComparisonNarrative(
        summary=summary[:1200],
        advantages_1=advantages["product_1"],
        advantages_2=advantages["product_2"],
        recommendation=recommendation[:600],
        recommended=winner,
    )
