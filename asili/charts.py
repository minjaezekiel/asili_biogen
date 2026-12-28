"""Charts as inline SVG, so a report prints to PDF as vector graphics.

ponytail: no matplotlib, no plotly, no Chart.js, no canvas. Those are a
large dependency or a JavaScript runtime for pictures that are, at bottom,
a few hundred line segments. SVG is already in every browser, prints as
vector rather than as a blurry raster, needs no network, and survives
being saved as a single HTML file -- which is the whole point of
asili/report.py.

Everything here returns an SVG string with no external references, no
script, and no CSS custom properties. The last of those matters more than
it looks: a print stylesheet that redefines a variable can silently
recolour a chart, and a chart whose series all turn black in print is
worse than no chart. Colours are therefore literal, and every series is
distinguishable by shape or label as well as by colour, so the figure
still reads when printed on a monochrome laser printer -- which is what a
university department actually owns.

Axes are drawn, labelled and given units. A chart without units is
decoration.
"""

from __future__ import annotations

import html
import math

#: Literal colours, chosen to stay distinguishable in greyscale: the ink
#: is near-black, the accent is dark enough to print as a mid grey, and
#: the muted tone is light enough to read as a light grey.
INK = "#1a1a1a"
ACCENT = "#8a1f11"
MUTE = "#9a968e"
GRID = "#e0ded9"


def _esc(text) -> str:
    """Escape text for inclusion in SVG, which is XML and unforgiving."""
    return html.escape(str(text), quote=True)


def _nice_ticks(low: float, high: float, count: int = 5) -> list[float]:
    """Round tick values spanning low..high, so axes read 0, 5, 10 not 0, 4.7.

    A chart whose axis is labelled 3.7142 tells the reader the author did
    not look at it.
    """
    if high <= low:
        return [low]
    raw = (high - low) / max(1, count)
    magnitude = 10 ** math.floor(math.log10(raw))
    for step in (1, 2, 2.5, 5, 10):
        if raw <= step * magnitude:
            nice = step * magnitude
            break
    else:
        nice = 10 * magnitude
    start = math.floor(low / nice) * nice
    ticks, value = [], start
    while value <= high + nice * 0.5:
        ticks.append(round(value, 10))
        value += nice
    return ticks


def _frame(width, height, pad, title, x_label, y_label) -> tuple[list, dict]:
    """Open an SVG, draw its title and axis labels, and return the plot box.

    Shared by every chart so they all have the same margins and type, and
    a report of several figures looks like one document rather than four.
    """
    box = {
        "left": pad["left"],
        "right": width - pad["right"],
        "top": pad["top"],
        "bottom": height - pad["bottom"],
    }
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="100%" role="img" aria-label="{_esc(title)}" '
        f'style="max-width:{width}px;display:block;margin:1.2rem auto;'
        f'font-family:Georgia,serif">',
        f"<title>{_esc(title)}</title>",
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#fff"/>',
    ]
    if title:
        parts.append(
            f'<text x="{width / 2}" y="{pad["top"] - 18}" text-anchor="middle" '
            f'font-size="14" font-weight="600" fill="{INK}">{_esc(title)}</text>'
        )
    if x_label:
        parts.append(
            f'<text x="{(box["left"] + box["right"]) / 2}" y="{height - 8}" '
            f'text-anchor="middle" font-size="11" fill="{INK}">{_esc(x_label)}</text>'
        )
    if y_label:
        cy = (box["top"] + box["bottom"]) / 2
        parts.append(
            f'<text x="14" y="{cy}" text-anchor="middle" font-size="11" '
            f'fill="{INK}" transform="rotate(-90 14 {cy})">{_esc(y_label)}</text>'
        )
    return parts, box


def dose_response(fit: dict, concentrations, responses, title="Dose–response") -> str:
    """Plot measured points and the fitted curve on a log concentration axis.

    The figure a bench scientist actually wants on paper. The fitted curve
    is drawn through the measured points rather than instead of them, so a
    reader can see for themselves whether the model describes the data --
    an R-squared in a table does not show a systematic miss, and a picture
    does.

    When the fit was extrapolated, no IC50 marker is drawn and the caption
    says why. Drawing a dashed line at a concentration nobody tested is how
    a figure tells a lie its own caption denies.

    Args:
        fit: the dict from bench.fit_dose_response().
        concentrations: the doses tested, all greater than zero.
        responses: the measured signal, same order.
        title: figure heading.

    Returns:
        A self-contained SVG string, or an empty string when there is
        nothing plottable -- a caller should not have to check first.

    """
    pairs = sorted(
        (float(c), float(r))
        for c, r in zip(concentrations, responses, strict=True)
        if float(c) > 0
    )
    if len(pairs) < 2:
        return ""

    xs = [c for c, _ in pairs]
    ys = [r for _, r in pairs]
    width, height = 560, 340
    pad = {"left": 62, "right": 24, "top": 44, "bottom": 52}
    parts, box = _frame(
        width,
        height,
        pad,
        title,
        f"concentration ({fit.get('unit', 'uM')}, log scale)",
        "response",
    )

    lx0, lx1 = math.log10(min(xs)), math.log10(max(xs))
    if lx1 == lx0:
        lx1 = lx0 + 1
    y0, y1 = min(ys), max(ys)
    span = (y1 - y0) or 1.0
    y0, y1 = y0 - span * 0.12, y1 + span * 0.12

    def px(c):
        return box["left"] + (math.log10(c) - lx0) / (lx1 - lx0) * (
            box["right"] - box["left"]
        )

    def py(v):
        return box["bottom"] - (v - y0) / (y1 - y0) * (box["bottom"] - box["top"])

    # Grid: one line per power of ten, which is what a log axis should show.
    for decade in range(math.floor(lx0), math.ceil(lx1) + 1):
        value = 10**decade
        if not (min(xs) * 0.99 <= value <= max(xs) * 1.01):
            continue
        x = px(value)
        parts.append(
            f'<line x1="{x:.1f}" y1="{box["top"]}" x2="{x:.1f}" '
            f'y2="{box["bottom"]}" stroke="{GRID}" stroke-width="1"/>'
        )
        label = f"{value:g}"
        parts.append(
            f'<text x="{x:.1f}" y="{box["bottom"] + 16}" text-anchor="middle" '
            f'font-size="10" fill="{MUTE}">{label}</text>'
        )

    for tick in _nice_ticks(y0, y1, 4):
        y = py(tick)
        if not (box["top"] - 1 <= y <= box["bottom"] + 1):
            continue
        parts.append(
            f'<line x1="{box["left"]}" y1="{y:.1f}" x2="{box["right"]}" '
            f'y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{box["left"] - 8}" y="{y + 3:.1f}" text-anchor="end" '
            f'font-size="10" fill="{MUTE}">{tick:g}</text>'
        )

    # The fitted curve, sampled finely enough to look smooth in print.
    if fit.get("ok") and fit.get("top") is not None:
        from .bench import four_pl

        points = []
        for i in range(121):
            c = 10 ** (lx0 + (lx1 - lx0) * i / 120)
            v = four_pl(
                c,
                fit["bottom"],
                fit["top"],
                math.log10(fit["ic50"]) if fit.get("ic50") else 0.0,
                fit["hill_slope"],
            )
            points.append(f"{px(c):.1f},{py(v):.1f}")
        parts.append(
            f'<polyline fill="none" stroke="{ACCENT}" stroke-width="2" '
            f'points="{" ".join(points)}"/>'
        )

    # Measured points last, so the data sits on top of the model.
    for c, v in pairs:
        parts.append(
            f'<circle cx="{px(c):.1f}" cy="{py(v):.1f}" r="4" fill="#fff" '
            f'stroke="{INK}" stroke-width="1.6"/>'
        )

    # The IC50 marker, only when the data bracket it.
    if fit.get("ic50") and not fit.get("extrapolated"):
        x = px(fit["ic50"])
        if box["left"] <= x <= box["right"]:
            parts.append(
                f'<line x1="{x:.1f}" y1="{box["top"]}" x2="{x:.1f}" '
                f'y2="{box["bottom"]}" stroke="{ACCENT}" stroke-width="1" '
                f'stroke-dasharray="4 3"/>'
            )
            parts.append(
                f'<text x="{x + 5:.1f}" y="{box["top"] + 12}" font-size="10" '
                f'fill="{ACCENT}">IC50 {fit["ic50"]:g} '
                f"{_esc(fit.get('unit', ''))}</text>"
            )

    parts.append(
        f'<line x1="{box["left"]}" y1="{box["bottom"]}" x2="{box["right"]}" '
        f'y2="{box["bottom"]}" stroke="{INK}" stroke-width="1.2"/>'
    )
    parts.append(
        f'<line x1="{box["left"]}" y1="{box["top"]}" x2="{box["left"]}" '
        f'y2="{box["bottom"]}" stroke="{INK}" stroke-width="1.2"/>'
    )
    parts.append("</svg>")
    return "".join(parts)


def ranking(
    results,
    highlight=(),
    title="Screening ranking",
    unit="kcal/mol",
    max_bars: int = 40,
) -> str:
    """Horizontal bars for a screen, best at the top, highlights marked.

    Bars rather than a scatter because the reader's question is "which of
    these, and by how much", and a bar chart answers it at a glance.

    Honest about truncation. A screen may hold thousands of compounds and
    a page holds forty bars; when the list is cut the caption says how many
    were left out, because silently showing the top of a ranking as if it
    were the whole thing is the failure docs/01-scope.md names. The full
    list is always in the table beneath and in the CSV.

    Args:
        results: dicts with `name` and `affinity_kcal_mol`, already ranked.
        highlight: names to mark, typically the known actives.
        title: figure heading.
        unit: the score's unit, printed on the axis.
        max_bars: how many bars fit on a page.

    Returns:
        A self-contained SVG string, empty when there is nothing to plot.

    """
    rows = [r for r in results if r.get("affinity_kcal_mol") is not None]
    if not rows:
        return ""
    shown = rows[:max_bars]
    omitted = len(rows) - len(shown)
    marked = {str(h) for h in highlight}

    row_h = 16
    width = 560
    height = 56 + row_h * len(shown) + (26 if omitted else 12)
    pad = {"left": 150, "right": 48, "top": 44, "bottom": 12 + (20 if omitted else 0)}
    parts, box = _frame(width, height, pad, title, "", "")

    # Scores are negative and more negative is better, so plot magnitude
    # and label the axis so nobody has to work that out.
    worst = min(abs(r["affinity_kcal_mol"]) for r in shown)
    best = max(abs(r["affinity_kcal_mol"]) for r in shown)
    scale_max = best * 1.08 or 1.0

    def bar_w(value):
        return (abs(value) / scale_max) * (box["right"] - box["left"])

    for i, r in enumerate(shown):
        y = box["top"] + i * row_h
        name = str(r.get("name", "?"))
        is_marked = name in marked
        label = (name[:22] + "…") if len(name) > 23 else name
        # Built as plain strings, not nested in the f-string: reusing the
        # outer quote inside an f-string is a 3.12 feature and this package
        # supports 3.10. ruff caught it; a Windows 3.10 user would have.
        weight = " font-weight='600'" if is_marked else ""
        marker = "\u25b8 " if is_marked else ""
        parts.append(
            f'<text x="{box["left"] - 8}" y="{y + row_h - 5}" text-anchor="end" '
            f'font-size="10" fill="{INK}"{weight}>{marker}{_esc(label)}</text>'
        )
        parts.append(
            f'<rect x="{box["left"]}" y="{y + 3}" '
            f'width="{bar_w(r["affinity_kcal_mol"]):.1f}" height="{row_h - 6}" '
            f'fill="{ACCENT if is_marked else MUTE}"/>'
        )
        parts.append(
            f'<text x="{box["left"] + bar_w(r["affinity_kcal_mol"]) + 5:.1f}" '
            f'y="{y + row_h - 5}" font-size="9" fill="{MUTE}">'
            f"{r['affinity_kcal_mol']:g}</text>"
        )

    caption = f"best {-best:g} to {-worst:g} {unit}; more negative is better"
    if omitted:
        caption += f". {omitted} further compound(s) not drawn — see the table"
    parts.append(
        f'<text x="{width / 2}" y="{height - 6}" text-anchor="middle" '
        f'font-size="10" fill="{MUTE}">{_esc(caption)}</text>'
    )
    if marked:
        parts.append(
            f'<text x="{box["left"]}" y="{box["top"] - 8}" font-size="10" '
            f'fill="{ACCENT}">\u25b8 marked: known actives</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def roc(scores, labels, title="ROC curve") -> str:
    """Draw the ROC curve with the chance diagonal for comparison.

    The diagonal is drawn always, because an AUC of 0.62 looks respectable
    as a number and looks like very little as a curve hugging the
    diagonal. The picture is harder to oversell than the statistic.

    Args:
        scores: lower is better, as docking returns.
        labels: 1 for a known active, 0 otherwise.
        title: figure heading.

    Returns:
        A self-contained SVG string, empty when there is nothing to plot.

    """
    pairs = sorted(zip(scores, labels, strict=True))
    n_act = sum(1 for _, lab in pairs if lab == 1)
    n_inact = len(pairs) - n_act
    if not n_act or not n_inact:
        return ""

    size = 300
    pad = {"left": 52, "right": 20, "top": 44, "bottom": 48}
    width = size + pad["left"] + pad["right"]
    height = size + pad["top"] + pad["bottom"]
    parts, box = _frame(
        width, height, pad, title, "false positive rate", "true positive rate"
    )

    parts.append(
        f'<line x1="{box["left"]}" y1="{box["bottom"]}" x2="{box["right"]}" '
        f'y2="{box["top"]}" stroke="{MUTE}" stroke-width="1" '
        f'stroke-dasharray="4 3"/>'
    )
    parts.append(
        f'<text x="{box["right"] - 4}" y="{box["top"] + 14}" text-anchor="end" '
        f'font-size="9" fill="{MUTE}">chance</text>'
    )

    origin = f"{box['left']:.1f},{box['bottom']:.1f}"
    points, tp, fp = [origin], 0, 0
    for _, lab in pairs:
        if lab == 1:
            tp += 1
        else:
            fp += 1
        x = box["left"] + (fp / n_inact) * size
        y = box["bottom"] - (tp / n_act) * size
        points.append(f"{x:.1f},{y:.1f}")
    parts.append(
        f'<polyline fill="none" stroke="{ACCENT}" stroke-width="2" '
        f'points="{" ".join(points)}"/>'
    )

    from .enrichment import roc_auc

    auc = roc_auc(list(scores), list(labels))
    parts.append(
        f'<text x="{box["left"] + 8}" y="{box["top"] + 16}" font-size="11" '
        f'font-weight="600" fill="{INK}">AUC {auc:.3f}</text>'
    )
    for frac in (0, 0.5, 1.0):
        x = box["left"] + frac * size
        y = box["bottom"] - frac * size
        parts.append(
            f'<text x="{x:.1f}" y="{box["bottom"] + 15}" text-anchor="middle" '
            f'font-size="9" fill="{MUTE}">{frac:g}</text>'
        )
        parts.append(
            f'<text x="{box["left"] - 7}" y="{y + 3:.1f}" text-anchor="end" '
            f'font-size="9" fill="{MUTE}">{frac:g}</text>'
        )
    parts.append(
        f'<rect x="{box["left"]}" y="{box["top"]}" width="{size}" height="{size}" '
        f'fill="none" stroke="{INK}" stroke-width="1.2"/>'
    )
    parts.append("</svg>")
    return "".join(parts)


def plate_heatmap(wells: dict, title="Plate readings") -> str:
    """Draw the plate as it sits on the bench, shaded by reading.

    The fastest way to see a problem a number cannot show: a dried edge, a
    row the dispenser missed, a gradient across the plate. Laid out in the
    physical orientation, rows lettered down and columns numbered across,
    so what the figure shows maps onto what the operator saw.

    Args:
        wells: {"A1": value} from bench.parse_plate().
        title: figure heading.

    Returns:
        A self-contained SVG string, empty when no wells parse.

    """
    from .bench import _split_well

    parsed = {}
    for name, value in wells.items():
        row, col = _split_well(name)
        if row:
            parsed[(row, col)] = value
    if not parsed:
        return ""

    rows = sorted({r for r, _ in parsed})
    cols = sorted({c for _, c in parsed})
    cell = 26
    pad = {"left": 40, "right": 90, "top": 46, "bottom": 20}
    width = pad["left"] + cell * len(cols) + pad["right"]
    height = pad["top"] + cell * len(rows) + pad["bottom"]
    parts, box = _frame(width, height, pad, title, "", "")

    values = list(parsed.values())
    low, high = min(values), max(values)
    span = (high - low) or 1.0

    for ci, c in enumerate(cols):
        parts.append(
            f'<text x="{pad["left"] + ci * cell + cell / 2}" y="{pad["top"] - 6}" '
            f'text-anchor="middle" font-size="9" fill="{MUTE}">{c}</text>'
        )
    for ri, r in enumerate(rows):
        parts.append(
            f'<text x="{pad["left"] - 7}" y="{pad["top"] + ri * cell + cell / 2 + 3}" '
            f'text-anchor="end" font-size="9" fill="{MUTE}">{_esc(r)}</text>'
        )
        for ci, c in enumerate(cols):
            value = parsed.get((r, c))
            x = pad["left"] + ci * cell
            y = pad["top"] + ri * cell
            if value is None:
                parts.append(
                    f'<rect x="{x}" y="{y}" width="{cell - 2}" height="{cell - 2}" '
                    f'fill="none" stroke="{GRID}"/>'
                )
                continue
            # Greyscale, not a colour ramp: this must survive a monochrome
            # printer, which is what most departments own. Dark means high.
            shade = (value - low) / span
            level = int(255 - shade * 200)
            parts.append(
                f'<rect x="{x}" y="{y}" width="{cell - 2}" height="{cell - 2}" '
                f'fill="rgb({level},{level},{level})" stroke="{GRID}" '
                f'stroke-width="0.5"><title>{_esc(r)}{c}: {value:g}</title></rect>'
            )

    legend_x = pad["left"] + cell * len(cols) + 18
    parts.append(
        f'<text x="{legend_x}" y="{pad["top"] + 10}" font-size="9" '
        f'fill="{MUTE}">high {high:g}</text>'
    )
    for i in range(20):
        level = int(255 - (1 - i / 19) * 200)
        parts.append(
            f'<rect x="{legend_x}" y="{pad["top"] + 16 + i * 6}" width="14" '
            f'height="6" fill="rgb({level},{level},{level})"/>'
        )
    parts.append(
        f'<text x="{legend_x}" y="{pad["top"] + 16 + 20 * 6 + 10}" font-size="9" '
        f'fill="{MUTE}">low {low:g}</text>'
    )
    parts.append("</svg>")
    return "".join(parts)
