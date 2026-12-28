"""Enrichment metrics: whether the ranking beats chance, and by how much.

This module is the credential. docs/07-roadmap.md Phase 3 is blunt about
why it exists: *a screening pipeline whose enrichment you have never
measured is a random number generator with a progress bar.* Everything here
answers one question -- if you had used this ranking to pick what to test,
would you have found the actives faster than picking at random?

Deliberately pure. No RDKit, no docking, no I/O, no optional dependencies:
just numbers in, numbers out. That means the metrics are testable offline in
the fast suite, on any machine, which matters because these are the numbers
the project will be judged on and they must never be the untested part.

The convention throughout: a **more negative score is better**, because that
is what docking returns (kcal/mol). Functions take `scores` and `labels` in
matching order, where a label of 1 means a known active and 0 a known
inactive or decoy.

What these numbers do and do not mean
-------------------------------------
A good ROC-AUC on a benchmark says the pipeline is wired correctly and the
scoring function carries *some* signal for that target class. It does not
say the method will work on your target, and it certainly does not promote
a docking score above evidence tier C -- see docs/01-scope.md. Benchmarks
are also easy to flatter: DUD-E decoys are known to be separable from
actives by physicochemical properties alone, so a model can score well by
learning "actives are heavier" and nothing about binding. `decoy_bias()`
exists in this module to measure that, because reporting ROC-AUC without it
is how published screening results stop meaning anything.
"""

from __future__ import annotations

import math

#: Fractions of the ranked list at which enrichment is conventionally
#: reported. 1% is the headline number in the literature; the others show
#: whether a good EF1% is a real effect or three lucky compounds.
DEFAULT_FRACTIONS = (0.01, 0.05, 0.10)


def _validate(scores, labels):
    """Check the inputs line up, and return them as plain lists.

    Raises rather than degrading: unlike a missing optional dependency, a
    mismatched label vector is a programming error, and silently returning
    `available: False` would let a meaningless number reach a report.
    """
    scores, labels = list(scores), list(labels)
    if len(scores) != len(labels):
        raise ValueError(f"{len(scores)} scores but {len(labels)} labels")
    if not scores:
        raise ValueError("no data: cannot measure enrichment on an empty set")
    bad = {lab for lab in labels} - {0, 1}
    if bad:
        raise ValueError(f"labels must be 0 or 1; found {sorted(bad)}")
    if not any(labels):
        raise ValueError("no actives in the label vector: nothing to enrich for")
    if all(labels):
        raise ValueError("no inactives in the label vector: nothing to rank against")
    return scores, labels


def roc_auc(scores, labels) -> float:
    """Area under the ROC curve, by the rank-sum identity.

    Equal to the probability that a randomly chosen active scores better
    than a randomly chosen inactive. 0.5 is chance; 1.0 is perfect; below
    0.5 means the ranking is actively misleading and worth investigating
    rather than discarding -- an inverted signal is still a signal.

    Computed from ranks (the Mann-Whitney U identity) rather than by
    integrating the curve, because the rank form handles ties exactly.
    Ties get their average rank, which is what makes a scoring function
    that returns the same value for every ligand come out at exactly 0.5
    instead of a number that depends on list order.

    Args:
        scores: lower is better, as docking returns.
        labels: 1 for a known active, 0 for a known inactive.

    Returns:
        AUC in [0, 1].

    """
    scores, labels = _validate(scores, labels)
    # Negate so that "lower is better" becomes "higher rank is better",
    # which is the convention the rank-sum identity is stated in.
    ranked = _average_ranks([-s for s in scores])
    n_act = sum(labels)
    n_inact = len(labels) - n_act
    rank_sum = sum(r for r, lab in zip(ranked, labels, strict=True) if lab == 1)
    return (rank_sum - n_act * (n_act + 1) / 2) / (n_act * n_inact)


def _average_ranks(values) -> list[float]:
    """Ranks from 1, with tied values sharing their average rank.

    Without tie handling, a scoring function that cannot separate anything
    would score far from 0.5 purely because of the order the list happened
    to arrive in -- which looks like signal and is not.
    """
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        shared = (i + j) / 2 + 1  # mean of ranks i+1 .. j+1
        for k in range(i, j + 1):
            ranks[order[k]] = shared
        i = j + 1
    return ranks


def enrichment_factor(scores, labels, fraction: float = 0.01) -> dict:
    """How many times more actives the top `fraction` holds than chance.

    EF1% = 10 means that screening the best-scoring 1% of the library would
    have found ten times as many actives as testing a random 1%. This is
    the number that translates directly into saved bench work, which is why
    it is the one the README quotes.

    The ceiling matters and is reported alongside: if a library is 5%
    actives, the best possible EF1% is 20, so an EF1% of 12 is 60% of
    perfect rather than "12, unbounded". Quoting EF without its ceiling is
    how a mediocre result is made to sound good.

    Args:
        scores: lower is better.
        labels: 1 for a known active, 0 otherwise.
        fraction: the top slice to examine, e.g. 0.01 for 1%.

    Returns:
        The EF, the ceiling, how many compounds and actives were in the
        slice, the number of compounds tied at the cut-off, and the fraction
        actually used -- which can differ from the one requested, because a
        slice must contain at least one compound.

        When scores tie across the cut-off, the actives in the tied group
        are counted as their expected share rather than by list order, so
        an all-tied ranking reports EF = 1.0 (chance) instead of whatever
        the input order would have implied. `n_actives_found` is therefore
        fractional in that case, and `tied_at_cutoff` says how many
        compounds shared the boundary score.

    """
    if not 0 < fraction <= 1:
        raise ValueError(f"fraction must be in (0, 1]; got {fraction}")
    scores, labels = _validate(scores, labels)

    n = len(scores)
    # At least one compound, or EF1% of a 50-compound library is undefined
    # rather than simply coarse.
    k = max(1, int(round(n * fraction)))
    order = sorted(range(n), key=lambda i: scores[i])

    # Ties are not a detail here. Taking the first k of the sorted order
    # would let input order decide the result: a docking run that failed and
    # returned one identical score for everything reported EF1% = 10.0, a
    # perfect score, purely because an active happened to be listed first.
    # That is the confidently-wrong answer this project exists to prevent.
    #
    # So when the cut-off falls inside a group of equal scores, count the
    # actives that are strictly better, then add the *expected* share of the
    # tied group rather than whichever members sorted first. All-tied scores
    # then give EF = 1.0 (chance), which is the honest answer.
    cutoff = scores[order[k - 1]]
    strictly_better = [i for i in order if scores[i] < cutoff]
    tied = [i for i in order if scores[i] == cutoff]
    slots_left = k - len(strictly_better)
    top_actives = sum(labels[i] for i in strictly_better)
    if tied and slots_left > 0:
        top_actives += sum(labels[i] for i in tied) * slots_left / len(tied)

    n_act = sum(labels)
    active_rate = n_act / n
    ef = (top_actives / k) / active_rate
    ceiling = min(1.0, n_act / k) / active_rate

    return {
        "fraction": k / n,
        "fraction_requested": fraction,
        "n_screened": k,
        "n_actives_found": round(top_actives, 3),
        "tied_at_cutoff": len(tied),
        "n_actives_total": n_act,
        "enrichment_factor": round(ef, 3),
        "ceiling": round(ceiling, 3),
        "fraction_of_ceiling": round(ef / ceiling, 3) if ceiling else None,
    }


def bedroc(scores, labels, alpha: float = 20.0) -> float:
    """Boltzmann-enhanced discrimination of ROC: early recognition, bounded.

    ROC-AUC weights a hit at rank 9,000 as much as one at rank 3, but a
    screening campaign only ever tests the top of the list. BEDROC applies
    an exponential weight so that early hits dominate. alpha=20 is the
    convention and concentrates roughly 80% of the weight in the top 8%.

    Reported next to AUC rather than instead of it, because BEDROC is
    sensitive to the active/decoy ratio in a way AUC is not, and a single
    summary number is exactly how screening results get oversold.

    Returns:
        BEDROC in [0, 1], where the value expected by chance is *not* 0.5
        -- it depends on alpha and the active rate, so compare against
        `bedroc` of a shuffled ranking rather than against a fixed value.

    """
    scores, labels = _validate(scores, labels)
    n = len(scores)
    n_act = sum(labels)
    ratio = n_act / n

    order = sorted(range(n), key=lambda i: scores[i])
    # Sum of exp(-alpha * relative rank) over the actives.
    s = sum(
        math.exp(-alpha * (rank + 1) / n)
        for rank, i in enumerate(order)
        if labels[i] == 1
    )

    # Closed form from Truchon & Bayly (2007). The terms are factored out
    # rather than inlined so each is checkable against the paper.
    ra = ratio
    exp_a = math.exp(-alpha)
    random_sum = ra * (1 - exp_a) / (math.exp(alpha / n) - 1)
    if random_sum == 0:
        return 0.0
    factor = (
        ra
        * math.sinh(alpha / 2)
        / (math.cosh(alpha / 2) - math.cosh(alpha / 2 - alpha * ra))
    )
    constant = 1 / (1 - math.exp(alpha * (1 - ra)))
    return s / random_sum * factor + constant


def decoy_bias(properties, labels) -> dict:
    """Measure whether one physicochemical property alone separates actives.

    The check that stops a benchmark result from being a lie. DUD-E and
    similar sets are known to be separable by molecular weight or logP
    alone, so a pipeline can post a strong ROC-AUC while having learned
    "actives are heavier here" and nothing whatsoever about binding.

    Pass the same labels used for the real metrics and a single property
    per compound (molecular weight, logP, whatever). The AUC returned is
    the AUC *of that property used as the score*. If it is close to the
    pipeline's own AUC, the pipeline may have no credit to claim.

    Args:
        properties: one numeric property per compound.
        labels: the same label vector used for the other metrics.

    Returns:
        The property's own AUC, the same measured in the inverted
        direction, and a verdict in plain words.

    """
    props, labels = _validate(properties, labels)
    # A property has no inherent direction, so measure both and keep the
    # informative one: "heavier actives" and "lighter actives" are equally
    # damaging to a benchmark claim.
    low = roc_auc(props, labels)
    auc = max(low, 1 - low)
    direction = "lower in actives" if low > 0.5 else "higher in actives"

    if auc >= 0.70:
        verdict = (
            f"SEPARABLE: this property alone ranks actives at AUC {auc:.2f} "
            f"({direction}). Any model score on this set is suspect -- it may "
            f"have learned the property, not the binding. Report this number "
            f"beside the model's."
        )
    elif auc >= 0.60:
        verdict = (
            f"PARTLY SEPARABLE: AUC {auc:.2f} from this property alone "
            f"({direction}). Some of the model's apparent skill may be this."
        )
    else:
        verdict = f"Not separable by this property alone (AUC {auc:.2f})."

    return {
        "property_auc": round(auc, 4),
        "direction": direction,
        "verdict": verdict,
        "confounded": auc >= 0.60,
    }


def report(scores, labels, fractions=DEFAULT_FRACTIONS, properties=None) -> dict:
    """Every metric at once, with the caveats attached rather than implied.

    The single entry point a workflow should call. Returns the numbers
    together with a plain-language reading and the ceiling on what they can
    mean, so a result cannot be quoted without the qualification that
    belongs to it.

    Args:
        scores: lower is better.
        labels: 1 for a known active, 0 otherwise.
        fractions: EF cut-offs to report.
        properties: optional single property per compound, to run the
            decoy-bias check. Strongly recommended -- a benchmark number
            without it is not trustworthy.

    Returns:
        AUC, BEDROC, an EF at each fraction, the decoy-bias check when
        properties were supplied, and `ceiling`.

    """
    scores, labels = _validate(scores, labels)
    auc = roc_auc(scores, labels)
    out = {
        "n": len(scores),
        "n_actives": sum(labels),
        "active_rate": round(sum(labels) / len(labels), 5),
        "roc_auc": round(auc, 4),
        "bedroc_alpha20": round(bedroc(scores, labels), 4),
        "enrichment": {
            f"EF{int(f * 100)}%": enrichment_factor(scores, labels, f)
            for f in fractions
        },
        "evidence": "C",
    }

    if auc < 0.55:
        reading = "indistinguishable from chance. Do not screen with this."
    elif auc < 0.65:
        reading = "weak signal. Useful only if the alternative is random picking."
    elif auc < 0.80:
        reading = "usable signal for triage."
    else:
        reading = "strong on this benchmark -- check decoy bias before believing it."
    out["reading"] = f"ROC-AUC {auc:.3f}: {reading}"

    if properties is not None:
        out["decoy_bias"] = decoy_bias(properties, labels)

    out["ceiling"] = (
        "Benchmark enrichment is not a prediction about your target. It says "
        "the pipeline is wired correctly and carries signal for this target "
        "class on this decoy set. A docking score stays at evidence tier C "
        "(docs/01-scope.md) however good these numbers are, and a benchmark "
        "with separable decoys can produce all of them while learning nothing "
        "about binding."
    )
    return out
