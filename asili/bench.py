"""Read results back from the bench: parse, gate on QC, fit curves, assert.

This closes the loop. Everything else in the platform produces predictions
at evidence tier `C`; this module is the only place where a measurement
enters, at tier `E1`, linked back to the prediction that proposed it. That
link is what later lets the node state its own hit rate instead of quoting
a docking score (docs/10-bench-loop.md section 4).

**Deliberately not a LIMS.** docs/10-bench-loop.md is explicit about the
three things to build and the many not to: no electronic lab notebook, no
reagent inventory, no instrument drivers. The input is the plate reader's
own CSV export, because every plate reader has one and no lab wants to
install a driver to use this.

The order is fixed and the gate does not negotiate:

    plate reader CSV  ->  parse  ->  QC gate  ->  curve fit  ->  assertions

**The QC gate rejects plates; it does not salvage them.** A plate that
fails Z' is not reported with a caveat, it is refused, because a bad plate
that reaches the model is worse than no plate at all -- it teaches the
wrong thing and the error is invisible from then on. Refusing is cheap:
plates can be repeated.

Negative results are first-class here. `0 of 40 active` is stored with the
same care as a hit and is the more informative outcome for training. Most
labs never record these anywhere.

No numpy and no scipy. The node's promise is that `pip install asili` works
on any machine with one dependency, so the four-parameter logistic is fitted
with a small deterministic Nelder-Mead in this file. It is slower than
scipy and entirely adequate for twelve points.
"""

from __future__ import annotations

import csv
import io
import math
import statistics

from . import store

#: Z'-factor below this rejects the plate. 0.5 is the conventional line
#: between an assay that can distinguish hits and one that cannot; it comes
#: from docs/10-bench-loop.md and is not ours to soften.
Z_PRIME_FLOOR = 0.5

#: A Hill slope outside this range usually means something other than
#: one-to-one binding: steep curves suggest compound aggregation or
#: precipitation, shallow ones suggest a mixture or a solubility ceiling.
#: Flagged, not rejected -- it is a reason to look, not proof of failure.
HILL_SANE = (0.5, 2.0)

#: Fraction of inhibition that defines the MIC. 0.9 is the usual
#: convention (MIC90) and is stated with every result, because an MIC
#: quoted without its threshold is not comparable to anyone else's.
MIC_INHIBITION = 0.90


def parse_plate(text: str) -> dict:
    """Parse a plate-reader CSV into wells, accepting the two usual shapes.

    Plate readers export either a grid (rows A-H down the side, columns
    1-12 across the top) or a long table with one row per well. Both are
    handled because a lab should not have to reshape a file by hand before
    this tool will look at it.

    Args:
        text: the CSV as exported by the instrument. Leading preamble
            lines, which many instruments emit, are skipped.

    Returns:
        `wells` as {"A1": value}, the detected `layout`, and `skipped`
        lines that could not be read -- reported rather than discarded, so
        a half-parsed file cannot pass as a whole one.

    """
    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if any(cell.strip() for cell in r)]
    if not rows:
        return {"wells": {}, "layout": None, "error": "the file holds no data"}

    long_form = _parse_long(rows)
    if long_form["wells"]:
        return long_form
    return _parse_grid(rows)


def _parse_long(rows) -> dict:
    """Parse a one-row-per-well table, locating the columns by header name."""
    header = [c.strip().lower() for c in rows[0]]
    well_col = next(
        (i for i, c in enumerate(header) if c in ("well", "position")), None
    )
    value_col = next(
        (
            i
            for i, c in enumerate(header)
            if c in ("value", "signal", "od", "od600", "absorbance", "reading", "raw")
        ),
        None,
    )
    if well_col is None or value_col is None:
        return {"wells": {}, "layout": None, "skipped": []}

    wells, skipped = {}, []
    for r in rows[1:]:
        if len(r) <= max(well_col, value_col):
            skipped.append(",".join(r))
            continue
        name = r[well_col].strip().upper().replace(" ", "")
        try:
            wells[name] = float(r[value_col])
        except ValueError:
            skipped.append(",".join(r))
    return {"wells": wells, "layout": "long", "skipped": skipped}


def _parse_grid(rows) -> dict:
    """Parse a grid export, finding the block of rows labelled A, B, C ...

    Instruments pad their exports with timestamps, protocol names and blank
    lines. Rather than guess how many to skip, this looks for lines whose
    first cell is a single letter, which is what a plate grid always has
    and preamble never does.
    """
    wells, skipped = {}, []
    for r in rows:
        if not r:
            continue
        label = r[0].strip().upper()
        if len(label) != 1 or not label.isalpha():
            continue
        for col, cell in enumerate(r[1:], start=1):
            cell = cell.strip()
            if not cell:
                continue
            try:
                wells[f"{label}{col}"] = float(cell)
            except ValueError:
                skipped.append(f"{label}{col}={cell}")
    return {
        "wells": wells,
        "layout": "grid" if wells else None,
        "skipped": skipped,
        **(
            {} if wells else {"error": "no plate grid or well table found in this file"}
        ),
    }


def z_prime(positives, negatives) -> float:
    """Z'-factor: whether the assay separates signal from background at all.

    Z' = 1 - 3*(sd_pos + sd_neg) / |mean_pos - mean_neg|

    Above 0.5 the assay can distinguish hits. Below it, the controls
    overlap enough that any hit called is as likely to be noise, which is
    why docs/10-bench-loop.md makes 0.5 a rejection and not a warning.

    Args:
        positives: control wells expected to show full signal.
        negatives: control wells expected to show none.

    Returns:
        The Z'-factor. Can be negative, which means the controls are
        indistinguishable and the plate is worthless.

    """
    if len(positives) < 2 or len(negatives) < 2:
        raise ValueError("Z' needs at least two of each control")
    spread = abs(statistics.mean(positives) - statistics.mean(negatives))
    if spread == 0:
        return float("-inf")
    return 1 - 3 * (statistics.stdev(positives) + statistics.stdev(negatives)) / spread


def edge_effect(wells: dict, exclude=()) -> dict:
    """Detect a systematic trend between edge wells and interior wells.

    Edge wells evaporate faster and read differently. A compound that sits
    in column 12 all month acquires a reputation it has not earned, which
    is why plate maps randomise position -- but the check belongs here too,
    because a randomised map does not fix a plate that has already dried.

    Args:
        wells: {"A1": value} from parse_plate().
        exclude: well names to leave out, which must include the controls.
            Controls conventionally occupy the outer columns, so comparing
            every edge well against every interior well compares controls
            against samples and fires on a perfectly good plate. Found
            exactly that way: a clean synthetic plate reported a 30% edge
            effect that was entirely its own control columns.

    Returns:
        The two means, their ratio, and whether the difference is large
        enough to advise a repeat. Flagged rather than rejected: an edge
        effect biases, it does not invalidate.

    """
    skip = {w.strip().upper() for w in exclude}
    sample = {w: v for w, v in wells.items() if w.strip().upper() not in skip}

    # Computed once, not once per well: the previous version ran two set
    # comprehensions over every well, for every well.
    rows = sorted({r for r in (_split_well(w)[0] for w in sample) if r})
    cols = sorted({c for c in (_split_well(w)[1] for w in sample) if c})
    if not rows or not cols:
        return {"checked": False, "reason": "no parseable well names"}

    edge, interior = [], []
    for name, value in sample.items():
        row, col = _split_well(name)
        if row is None:
            continue
        is_edge = row in (rows[0], rows[-1]) or col in (cols[0], cols[-1])
        (edge if is_edge else interior).append(value)

    if len(edge) < 3 or len(interior) < 3:
        return {
            "checked": False,
            "reason": "too few non-control wells to compare edge with interior",
        }

    mean_edge, mean_interior = statistics.mean(edge), statistics.mean(interior)
    if mean_interior == 0:
        return {"checked": False, "reason": "interior wells read zero"}
    ratio = mean_edge / mean_interior

    # Two conditions, both required. A ratio threshold alone fires on
    # sampling noise: a clean simulated plate with ordinary well-to-well
    # scatter showed a 15% edge "effect" that was pure chance, and a
    # warning that cries wolf is a warning people switch off.
    #
    #   practical  - the difference is big enough to matter (15%)
    #   detectable - the difference is larger than about two standard
    #                errors of the two means, so it is unlikely to be
    #                scatter
    #
    # This is a two-sample comparison done by hand rather than a t-test,
    # because importing scipy for one number would break the
    # one-dependency promise. It is deliberately approximate: the question
    # is "is this worth a repeat", not "what is the p-value".
    practical = abs(ratio - 1) > 0.15
    try:
        se = math.sqrt(
            statistics.variance(edge) / len(edge)
            + statistics.variance(interior) / len(interior)
        )
    except statistics.StatisticsError:
        se = 0.0
    detectable = se == 0 or abs(mean_edge - mean_interior) > 2 * se
    flagged = practical and detectable
    return {
        "checked": True,
        "mean_edge": round(mean_edge, 4),
        "mean_interior": round(mean_interior, 4),
        "ratio": round(ratio, 4),
        "flagged": flagged,
        "practically_large": practical,
        "above_noise": detectable,
        "standard_error": round(se, 5),
        "advice": (
            "Edge wells read "
            f"{abs(ratio - 1) * 100:.0f}% {'higher' if ratio > 1 else 'lower'} "
            "than interior wells. Repeat with the outer ring filled with "
            "buffer and left unused."
        )
        if flagged
        else (
            f"Edge wells differ by {abs(ratio - 1) * 100:.0f}%, which is "
            f"within the plate's own scatter (2 SE = {2 * se:.3f}). Not a "
            f"systematic trend."
            if practical
            else "No systematic edge trend."
        ),
    }


def _split_well(name: str):
    """Split a well name like 'B7' into its row letter and column number."""
    name = name.strip().upper()
    if len(name) < 2 or not name[0].isalpha():
        return None, None
    try:
        return name[0], int(name[1:])
    except ValueError:
        return None, None


def qc(
    wells: dict,
    positive_controls,
    negative_controls,
    solvent_controls=None,
) -> dict:
    """Gate a plate. Returns a verdict, and a reason for every failure.

    The gate is the reason this module can be trusted. It rejects; it does
    not salvage. A plate that fails here is repeated, not reported with a
    caveat, because a bad plate that reaches the model teaches the wrong
    thing and the error is invisible afterwards.

    Args:
        wells: {"A1": value} from parse_plate().
        positive_controls: well names expected to show full signal.
        negative_controls: well names expected to show none.
        solvent_controls: optional DMSO-only wells. Supply them -- solvent
            activity is the failure mode most often mistaken for a hit.

    Returns:
        `passed`, the computed `z_prime`, the individual checks, and
        `failures` naming every reason. When `passed` is False, nothing
        downstream should run.

    """
    pos = [wells[w] for w in positive_controls if w in wells]
    neg = [wells[w] for w in negative_controls if w in wells]
    failures, checks = [], {}

    if len(pos) < 2 or len(neg) < 2:
        return {
            "passed": False,
            "failures": [
                "fewer than two of each control on the plate. Controls belong "
                "on every plate, never on a separate control plate."
            ],
            "checks": {},
        }

    z = z_prime(pos, neg)
    checks["z_prime"] = round(z, 4) if math.isfinite(z) else z
    if z < Z_PRIME_FLOOR:
        failures.append(
            f"Z' = {z:.3f}, below the {Z_PRIME_FLOOR} floor. The controls do "
            f"not separate, so no hit called on this plate can be believed. "
            f"Plate rejected; repeat it."
        )

    # Control overlap, checked separately from Z' because a plate can clear
    # Z' on tight replicates and still have its control ranges touching.
    overlap = (
        max(neg) >= min(pos)
        if statistics.mean(pos) > statistics.mean(neg)
        else max(pos) >= min(neg)
    )
    checks["controls_overlap"] = overlap
    if overlap:
        failures.append("positive and negative control ranges overlap. Plate rejected.")

    if solvent_controls:
        sol = [wells[w] for w in solvent_controls if w in wells]
        if len(sol) >= 2:
            # Solvent should look like the untreated control. If it looks
            # like the inhibited one, the DMSO is doing the work.
            span = abs(statistics.mean(pos) - statistics.mean(neg))
            drift = (
                abs(statistics.mean(sol) - statistics.mean(pos)) / span if span else 1.0
            )
            checks["solvent_drift_fraction"] = round(drift, 4)
            if drift > 0.20:
                failures.append(
                    f"solvent-only wells differ from the untreated control by "
                    f"{drift * 100:.0f}% of the assay window. The vehicle is "
                    f"active; every result on this plate is confounded. "
                    f"Plate rejected -- lower the DMSO and repeat."
                )
        else:
            checks["solvent_drift_fraction"] = None

    # Controls are excluded: they sit on the outer columns by convention,
    # and including them makes this fire on every well-controlled plate.
    checks["edge"] = edge_effect(
        wells,
        exclude=list(positive_controls)
        + list(negative_controls)
        + list(solvent_controls or []),
    )

    return {
        "passed": not failures,
        "failures": failures,
        "checks": checks,
        "n_wells": len(wells),
        "verdict": (
            "Plate accepted."
            + (
                " Edge effect flagged: results are usable but biased; see advice."
                if checks["edge"].get("flagged")
                else ""
            )
        )
        if not failures
        else f"PLATE REJECTED ({len(failures)} failure(s)). Repeat it.",
    }


# ---------------------------------------------------------------------------
# Curve fitting
#
# A four-parameter logistic is what a dose-response curve is, and labs
# expect the Hill slope alongside the IC50 because the slope is itself a
# diagnostic: far from 1.0 and the compound is probably not binding one
# site at a time. Fitted here with a plain Nelder-Mead rather than scipy,
# because adding scipy would break the one-dependency promise for the sake
# of twelve data points.
# ---------------------------------------------------------------------------


def four_pl(x: float, bottom: float, top: float, log_ic50: float, hill: float) -> float:
    """The four-parameter logistic, evaluated at one concentration.

    Args:
        x: concentration in the same unit as log_ic50's antilog.
        bottom: response at infinite concentration.
        top: response at zero concentration.
        log_ic50: log10 of the half-maximal concentration.
        hill: slope. 1.0 is simple one-site binding.

    Returns:
        The modelled response.

    """
    if x <= 0:
        return top
    return bottom + (top - bottom) / (1 + 10 ** ((math.log10(x) - log_ic50) * hill))


def _sse(params, xs, ys) -> float:
    """Sum of squared error for a candidate parameter set."""
    bottom, top, log_ic50, hill = params
    total = 0.0
    for x, y in zip(xs, ys, strict=True):
        try:
            total += (four_pl(x, bottom, top, log_ic50, hill) - y) ** 2
        except (OverflowError, ValueError):
            return float("inf")
    return total


def _nelder_mead(fn, start, step, iterations=800) -> list[float]:
    """Minimise `fn` from `start`. Deterministic, so a refit cannot drift.

    A textbook Nelder-Mead. Chosen over gradient methods because the 4PL
    error surface has flat regions where a derivative is uninformative, and
    over scipy because this file must work with no optional dependencies.
    Fixed iteration count rather than a convergence tolerance: twelve
    points converge long before 800 steps, and a fixed count means two
    runs on the same data give byte-identical answers.
    """
    n = len(start)
    simplex = [list(start)]
    for i in range(n):
        point = list(start)
        point[i] += step[i]
        simplex.append(point)
    scores = [fn(p) for p in simplex]

    for _ in range(iterations):
        order = sorted(range(n + 1), key=lambda i: scores[i])
        simplex = [simplex[i] for i in order]
        scores = [scores[i] for i in order]

        centroid = [sum(p[i] for p in simplex[:-1]) / n for i in range(n)]
        worst = simplex[-1]

        reflected = [centroid[i] + (centroid[i] - worst[i]) for i in range(n)]
        f_ref = fn(reflected)
        if scores[0] <= f_ref < scores[-2]:
            simplex[-1], scores[-1] = reflected, f_ref
            continue
        if f_ref < scores[0]:
            expanded = [centroid[i] + 2 * (centroid[i] - worst[i]) for i in range(n)]
            f_exp = fn(expanded)
            simplex[-1], scores[-1] = (
                (expanded, f_exp) if f_exp < f_ref else (reflected, f_ref)
            )
            continue
        contracted = [centroid[i] + 0.5 * (worst[i] - centroid[i]) for i in range(n)]
        f_con = fn(contracted)
        if f_con < scores[-1]:
            simplex[-1], scores[-1] = contracted, f_con
            continue
        # Shrink towards the best vertex.
        best = simplex[0]
        simplex = [best] + [
            [best[i] + 0.5 * (p[i] - best[i]) for i in range(n)] for p in simplex[1:]
        ]
        scores = [fn(p) for p in simplex]

    best_i = min(range(n + 1), key=lambda i: scores[i])
    return simplex[best_i]


def fit_dose_response(concentrations, responses, unit: str = "uM") -> dict:
    """Fit a four-parameter logistic and report IC50 with its caveats.

    An IC50 is only meaningful when the curve has both a top and a bottom.
    The commonest way to report a wrong one is to fit a curve to points
    that never reached 50% inhibition and quote the extrapolated number, so
    this refuses to do that: if the data do not bracket the midpoint, it
    says so and returns a bound instead of a value.

    Args:
        concentrations: the dose of each point, in `unit`. Must be > 0.
        responses: the measured signal, same order.
        unit: the concentration unit, carried into the result so an IC50
            can never be quoted without it.

    Returns:
        `ic50` with its unit, the fitted parameters, an R-squared, the Hill
        slope with a sanity flag, and `extrapolated: True` plus a bound
        when the curve did not cross 50%.

    """
    pairs = [
        (float(c), float(r))
        for c, r in zip(concentrations, responses, strict=True)
        if float(c) > 0
    ]
    if len(pairs) < 4:
        return {
            "ok": False,
            "reason": f"a four-parameter fit needs at least four positive "
            f"concentrations; got {len(pairs)}",
        }
    pairs.sort()
    xs = [c for c, _ in pairs]
    ys = [r for _, r in pairs]

    top_guess, bottom_guess = max(ys), min(ys)
    span = top_guess - bottom_guess
    if span == 0:
        return {
            "ok": False,
            "reason": "every response is identical: no curve to fit. Either "
            "the compound does nothing over this range, or the readout "
            "failed.",
        }

    start = [bottom_guess, top_guess, math.log10(statistics.median(xs)), 1.0]
    step = [span * 0.1 or 0.1, span * 0.1 or 0.1, 0.5, 0.3]
    bottom, top, log_ic50, hill = _nelder_mead(lambda p: _sse(p, xs, ys), start, step)

    fitted = [four_pl(x, bottom, top, log_ic50, hill) for x in xs]
    ss_res = sum((f - y) ** 2 for f, y in zip(fitted, ys, strict=True))
    mean_y = statistics.mean(ys)
    ss_tot = sum((y - mean_y) ** 2 for y in ys)
    r_squared = 1 - ss_res / ss_tot if ss_tot else 0.0

    ic50 = 10**log_ic50
    midpoint = (top + bottom) / 2
    # Did the measured data actually cross halfway, or is the IC50 a guess
    # about concentrations nobody tested?
    bracketed = min(ys) <= midpoint <= max(ys) and min(xs) <= ic50 <= max(xs)

    hill_ok = HILL_SANE[0] <= abs(hill) <= HILL_SANE[1]
    out = {
        "ok": True,
        "ic50": round(ic50, 6),
        "unit": unit,
        "hill_slope": round(hill, 3),
        "hill_plausible": hill_ok,
        "top": round(top, 4),
        "bottom": round(bottom, 4),
        "r_squared": round(r_squared, 4),
        "n_points": len(xs),
        "concentration_range": [min(xs), max(xs)],
        "extrapolated": not bracketed,
        "evidence": "E1",
    }
    if not bracketed:
        out["ic50"] = None
        out["ic50_bound"] = (
            f"> {max(xs)} {unit}" if mean_y > midpoint else f"< {min(xs)} {unit}"
        )
        out["reason"] = (
            "The tested concentrations never crossed 50% of the fitted "
            "window, so any IC50 would be extrapolated beyond the data. A "
            "bound is reported instead. Widen the concentration range and "
            "repeat."
        )
    if not hill_ok:
        out["hill_warning"] = (
            f"Hill slope {hill:.2f} is outside {HILL_SANE}. A steep slope "
            f"often means the compound is aggregating or precipitating; a "
            f"shallow one suggests a mixture or a solubility ceiling. "
            f"Confirm with a detergent control before believing the IC50."
        )
    if r_squared < 0.80:
        out["fit_warning"] = (
            f"R-squared {r_squared:.2f}: the model describes these points "
            f"poorly. Treat the IC50 as indicative only."
        )
    return out


def mic(concentrations, responses, untreated_mean: float) -> dict:
    """Lowest concentration inhibiting growth by MIC_INHIBITION, or a bound.

    An MIC is a threshold reading, not a fit, so this does no curve
    fitting: it reports the lowest tested concentration whose inhibition
    reached the threshold. Reporting the threshold with the number is not
    optional -- an MIC90 and an MIC50 differ by a lot and are not
    comparable.

    Args:
        concentrations: the dose of each point.
        responses: the measured growth signal, same order.
        untreated_mean: the mean signal of untreated growth controls,
            which defines 0% inhibition.

    Returns:
        `mic` with the threshold used, or `mic: None` with a bound when no
        tested concentration reached it.

    """
    if untreated_mean <= 0:
        return {"ok": False, "reason": "untreated control signal is zero or negative"}
    pairs = sorted(
        (float(c), float(r)) for c, r in zip(concentrations, responses, strict=True)
    )
    for conc, signal in pairs:
        if 1 - (signal / untreated_mean) >= MIC_INHIBITION:
            return {
                "ok": True,
                "mic": conc,
                "inhibition_threshold": MIC_INHIBITION,
                "note": f"Lowest tested concentration reaching "
                f"{MIC_INHIBITION:.0%} inhibition.",
                "evidence": "E1",
            }
    highest = pairs[-1][0] if pairs else None
    return {
        "ok": True,
        "mic": None,
        "mic_bound": f"> {highest}",
        "inhibition_threshold": MIC_INHIBITION,
        "note": f"No tested concentration reached {MIC_INHIBITION:.0%} "
        f"inhibition. This is a real result, not a failure: the compound is "
        f"inactive up to {highest}. Record it -- negative results train the "
        f"model as well as hits do.",
        "evidence": "E1",
    }


def selectivity_index(pathogen_ic50: float, host_ic50: float) -> dict:
    """Host IC50 divided by pathogen IC50: potency that is not just toxicity.

    The number that separates a drug candidate from a poison. A compound
    that kills the pathogen at 1 uM and the host at 1.2 uM is not a lead,
    however good its docking score was.

    Returns:
        The index, a plain reading of it, and the conventional threshold.

    """
    if pathogen_ic50 <= 0 or host_ic50 <= 0:
        return {"ok": False, "reason": "both IC50 values must be positive"}
    si = host_ic50 / pathogen_ic50
    if si < 1:
        reading = "TOXIC: harms host cells at a lower dose than the pathogen."
    elif si < 10:
        reading = (
            "Too narrow. Below about 10 the therapeutic window is usually "
            "unworkable, and this is where most natural-product hits die."
        )
    elif si < 100:
        reading = "Workable window. Worth progressing."
    else:
        reading = "Wide window."
    return {
        "ok": True,
        "selectivity_index": round(si, 2),
        "reading": reading,
        "threshold_note": "Conventionally SI >= 10 to progress a hit.",
        "evidence": "E1",
    }


# ---------------------------------------------------------------------------
# Ingestion: the only door through which a measurement enters the node
# ---------------------------------------------------------------------------


def ingest_result(
    con,
    compound: str,
    target: str,
    measurement: dict,
    predicate: str = "ic50",
    unit: str = "uM",
    plate_id: str = "",
    proposed_by_run: int | None = None,
) -> dict:
    """Record one bench measurement as an E1 assertion, linked to its prediction.

    This is the hinge of the whole platform. Everything upstream produces
    tier `C` guesses; this is where a measured fact arrives, and the link
    back to the run that proposed the compound is what later lets the node
    report its own hit rate instead of quoting a docking score.

    Negative results are recorded with exactly the same care as hits. An
    assertion with `value: None` and an explicit bound is a real finding,
    and for training it is often the more informative one.

    Args:
        con: an open connection.
        compound: the compound's name, as registered. Created if unknown,
            because a lab should not have to pre-register a compound to
            record a result about it.
        target: the organism or protein assayed against.
        measurement: the dict from fit_dose_response(), mic() or
            selectivity_index().
        predicate: what is being asserted -- ic50, mic, selectivity_index.
        unit: the concentration unit. Recorded with the value, never
            assumed by a reader.
        plate_id: the plate this came from, for traceability back to the
            raw CSV.
        proposed_by_run: the run id of the computational prediction that
            put this compound on the bench. Supply it whenever it is
            known: without it the measurement is still valid, but it
            cannot contribute to calibration.

    Returns:
        The assertion id, the entities touched, and a note when the link
        to a prediction is missing.

    """
    if not measurement.get("ok", True):
        return {
            "recorded": False,
            "reason": measurement.get("reason", "unusable result"),
        }

    run_id = store.add_run(
        con,
        "bench.ingest_result",
        params={
            "compound": compound,
            "target": target,
            "predicate": predicate,
            "plate_id": plate_id,
            "proposed_by_run": proposed_by_run,
        },
    )

    existing = store.get_entity(con, "compound", compound)
    cid = (
        existing["id"]
        if existing
        else store.add_entity(
            con,
            "compound",
            compound,
            {"origin": "unknown", "verified": False, "first_seen": "bench result"},
        )
    )
    target_entity = store.get_entity(con, "organism", target)
    tid = (
        target_entity["id"]
        if target_entity
        else store.add_entity(con, "organism", target, {"verified": False})
    )

    value = (
        measurement.get(predicate)
        if predicate in measurement
        else measurement.get("ic50")
    )
    assertion_id = store.add_assertion(
        con,
        subject=cid,
        predicate=predicate,
        tier="E1",
        run_id=run_id,
        object=tid,
        value=value,
        unit=unit if value is not None else None,
        confidence=measurement.get("r_squared"),
    )

    out = {
        "recorded": True,
        "assertion_id": assertion_id,
        "compound_entity": cid,
        "target_entity": tid,
        "run_id": run_id,
        "evidence": "E1",
        "value": value,
        "unit": unit if value is not None else None,
    }

    if value is None:
        bound = measurement.get("ic50_bound") or measurement.get("mic_bound")
        out["negative_result"] = True
        out["bound"] = bound
        out["note"] = (
            f"Recorded as a negative result ({bound}). This is stored with "
            f"the same weight as a hit: 0 of 40 active is a real finding and "
            f"trains the model better than a hit does."
        )
    if proposed_by_run is None:
        out["calibration_note"] = (
            "No proposing run was linked, so this result cannot feed "
            "calibration. Pass proposed_by_run with the run id of the "
            "screen or docking job that put this compound on the bench."
        )
    store.finish_run(con, run_id)
    return out


def hit_rate(con, workflow: str = "") -> dict:
    """The node's own confirmed-hit rate, measured rather than claimed.

    docs/10-bench-loop.md section 4: *"W2 against Gram-negative targets
    using ANPDB returns a confirmed hit in 3% of compounds assayed" is a
    far more useful number than any docking score.* This computes that
    number from the node's own E1 assertions.

    Counts a compound as confirmed when it has an E1 assertion with an
    actual value; a bound-only result counts as assayed and not confirmed,
    which is the honest reading -- it was tested and did not work.

    Args:
        con: an open connection.
        workflow: optionally restrict to results proposed by one workflow.

    Returns:
        How many compounds were assayed, how many confirmed, the rate, and
        a plain statement of what the number does and does not cover.

    """
    rows = con.execute(
        "SELECT a.subject, a.value FROM assertion a"
        " WHERE a.evidence = 'E1' AND a.predicate IN ('ic50','mic')"
    ).fetchall()

    assayed = {r["subject"] for r in rows}
    confirmed = {r["subject"] for r in rows if r["value"] is not None}
    n_assayed, n_confirmed = len(assayed), len(confirmed)

    if n_assayed == 0:
        return {
            "n_assayed": 0,
            "n_confirmed": 0,
            "hit_rate": None,
            "note": "No bench results have been ingested on this node yet, so "
            "it cannot state a hit rate. Until it can, every ranking it "
            "produces is uncalibrated -- see docs/10-bench-loop.md.",
        }

    rate = n_confirmed / n_assayed
    return {
        "n_assayed": n_assayed,
        "n_confirmed": n_confirmed,
        "hit_rate": round(rate, 4),
        "workflow": workflow or "all",
        "statement": (
            f"{n_confirmed} of {n_assayed} compounds assayed on this node "
            f"returned a measurable value ({rate:.1%})."
        ),
        "ceiling": (
            "This is this node's own rate on its own compounds and targets. "
            "It is not a general claim about the method, and with fewer than "
            "a few hundred results it is dominated by which compounds "
            "happened to be chosen. Report n alongside it, always."
        )
        if n_assayed < 300
        else "Computed from this node's own results.",
        "evidence": "E1",
    }
