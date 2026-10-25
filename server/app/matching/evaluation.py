"""Metrics to check the matching score against human judgement. Pure functions, no I/O.

The idea (see `python -m app.evaluate`): the user rates some saved jobs 0-3 by hand; these functions
tell whether the score ranks them the same way, where it saturates, whether penalties fire when
they should, whether the three components say the same thing twice, and what cosine bounds and
component weights the ratings would justify. Nothing here changes a threshold by itself.
"""

import math
from itertools import product

RELEVANCE_SCALE = "0 = not relevant, 1 = weak, 2 = good, 3 = excellent"
# Below this many rated jobs, correlations and any recommendation are only indicative.
MIN_RATED = 20
MIN_FOR_TUNING = 30


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def ranks(values: list[float]) -> list[float]:
    """Ranks starting at 1, ties sharing the average rank."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    out = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            out[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return out


def pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3 or len(xs) != len(ys):
        return None
    mx, my = _mean(xs), _mean(ys)
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if sx == 0 or sy == 0:
        return None  # a constant series has no correlation (e.g. every score saturated at 100)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / (sx * sy)


def spearman(xs: list[float], ys: list[float]) -> float | None:
    return pearson(ranks(xs), ranks(ys))


def pairwise_accuracy(scores: list[float], ratings: list[float]) -> tuple[float | None, int]:
    """Among pairs the human rated differently, how often does the higher-rated one score higher?
    A tie in score counts half. Returns (accuracy, number of pairs)."""
    right = pairs = 0.0
    n = len(scores)
    for i in range(n):
        for j in range(i + 1, n):
            if ratings[i] == ratings[j]:
                continue
            pairs += 1
            hi, lo = (i, j) if ratings[i] > ratings[j] else (j, i)
            if scores[hi] > scores[lo]:
                right += 1
            elif scores[hi] == scores[lo]:
                right += 0.5
    return (right / pairs if pairs else None), int(pairs)


def saturation_rate(values: list[float], low: float = 5, high: float = 95) -> dict[str, float]:
    """Share of values stuck at either end of the scale, where differences disappear."""
    if not values:
        return {"low": 0.0, "high": 0.0}
    return {
        "low": sum(v <= low for v in values) / len(values),
        "high": sum(v >= high for v in values) / len(values),
    }


def mean_by_rating(scores: list[float], ratings: list[int]) -> dict[int, float]:
    return {
        r: _mean([s for s, x in zip(scores, ratings, strict=True) if x == r])
        for r in sorted(set(ratings))
    }


def error_lists(
    scores: list[float], ratings: list[int], fp_at: float = 60, fn_below: float = 40
) -> tuple[list[int], list[int]]:
    """Indexes of false positives (rated 0-1, scored high) and false negatives (rated 3, low)."""
    fp = [i for i, (s, r) in enumerate(zip(scores, ratings, strict=True)) if r <= 1 and s >= fp_at]
    fn = [
        i for i, (s, r) in enumerate(zip(scores, ratings, strict=True)) if r >= 3 and s < fn_below
    ]
    return fp, fn


def penalty_accuracy(
    predicted: list[set[str]], expected: list[set[str]]
) -> dict[str, float | int | None]:
    """Precision/recall of the preference keys the score penalised, against the human's list."""
    tp = sum(len(p & e) for p, e in zip(predicted, expected, strict=True))
    fp = sum(len(p - e) for p, e in zip(predicted, expected, strict=True))
    fn = sum(len(e - p) for p, e in zip(predicted, expected, strict=True))
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
    }


def recommend_bounds(
    cosines: list[float],
    ratings: list[int],
    irrelevant_max: int = 1,
    relevant_min: int = 3,
    target_irrelevant: float = 10,
    target_relevant: float = 85,
    min_group: int = 3,
) -> dict[str, float] | None:
    """Cosine bounds that put the typical irrelevant job near `target_irrelevant` and the typical
    excellent one near `target_relevant`, leaving headroom at both ends so scores do not saturate.

    Linear map through (median cosine of irrelevant, 10) and (median cosine of excellent, 85).
    None when the ratings do not separate the cosines (excellent jobs are not closer than
    irrelevant ones: the semantic part carries no signal for this user) or groups are too small.
    """
    irrelevant = sorted(c for c, r in zip(cosines, ratings, strict=True) if r <= irrelevant_max)
    relevant = sorted(c for c, r in zip(cosines, ratings, strict=True) if r >= relevant_min)
    if len(irrelevant) < min_group or len(relevant) < min_group:
        return None
    m0, m1 = _median(irrelevant), _median(relevant)
    if m1 <= m0:
        return None
    per_point = (m1 - m0) / (target_relevant - target_irrelevant)  # cosine per score point
    low = m0 - target_irrelevant * per_point
    return {
        "cosine_low": round(low, 3),
        "cosine_high": round(low + 100 * per_point, 3),
        "median_irrelevant": round(m0, 3),
        "median_excellent": round(m1, 3),
    }


def _median(sorted_values: list[float]) -> float:
    n = len(sorted_values)
    mid = n // 2
    return sorted_values[mid] if n % 2 else (sorted_values[mid - 1] + sorted_values[mid]) / 2


def base_score(parts: dict[str, float | None], weights: dict[str, float]) -> float | None:
    """Weighted mean over the available parts: the same rule as scoring.combine."""
    avail = {k: v for k, v in parts.items() if v is not None}
    total = sum(weights[k] for k in avail)
    return sum(v * weights[k] for k, v in avail.items()) / total if total else None


def weight_search(
    parts: list[dict[str, float | None]],
    ratings: list[int],
    current: dict[str, float],
    step: float = 0.05,
    min_weight: float = 0.10,
    top: int = 3,
) -> dict:
    """Spearman of the base score with the ratings for the current weights and for a coarse grid.

    The grid keeps every weight at least `min_weight`, so no component is silently dropped. With
    a handful of rated jobs the best grid point is mostly noise: the report only recommends a change
    when there are MIN_FOR_TUNING ratings and the gain is meaningful.
    """

    def rho(weights: dict[str, float]) -> float | None:
        base = [base_score(p, weights) for p in parts]
        pairs = [(b, r) for b, r in zip(base, ratings, strict=True) if b is not None]
        return spearman([b for b, _ in pairs], [r for _, r in pairs]) if pairs else None

    keys = list(current)
    n = round(1 / step)
    floor = round(min_weight / step)
    results = []
    for combo in product(range(floor, n + 1), repeat=len(keys) - 1):
        last = n - sum(combo)
        if last < floor:
            continue
        weights = {k: c * step for k, c in zip(keys, (*combo, last), strict=True)}
        value = rho(weights)
        if value is not None:
            results.append((value, weights))
    results.sort(key=lambda r: r[0], reverse=True)
    return {
        "current": rho(current),
        "best": [(round(v, 3), {k: round(x, 2) for k, x in w.items()}) for v, w in results[:top]],
    }
