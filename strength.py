"""
Core strength-training math for IronAPI.

Everything here is pure functions with no framework imports, so it's easy to
test and reason about. The API layer in main.py just wraps these.
"""

from __future__ import annotations

from dataclasses import dataclass


# ---------------------------------------------------------------------------
# One-rep-max (1RM) estimation
# ---------------------------------------------------------------------------
# A bunch of well-known formulas. They disagree a little, especially at high
# rep counts, which is exactly why exposing several of them is useful.

def epley(weight: float, reps: int) -> float:
    return weight * (1 + reps / 30)


def brzycki(weight: float, reps: int) -> float:
    # Blows up near 37 reps; fine for normal training ranges.
    return weight * 36 / (37 - reps)


def lombardi(weight: float, reps: int) -> float:
    return weight * reps ** 0.10


def oconner(weight: float, reps: int) -> float:
    return weight * (1 + reps / 40)


FORMULAS = {
    "epley": epley,
    "brzycki": brzycki,
    "lombardi": lombardi,
    "oconner": oconner,
}


def estimate_1rm(weight: float, reps: int, formula: str = "epley") -> float:
    if reps < 1:
        raise ValueError("reps must be at least 1")
    if reps == 1:
        # Every formula should agree that a 1-rep set is already your 1RM.
        return float(weight)
    fn = FORMULAS.get(formula.lower())
    if fn is None:
        raise ValueError(f"unknown formula '{formula}'")
    return round(fn(weight, reps), 2)


def estimate_all(weight: float, reps: int) -> dict[str, float]:
    """Run every formula and also return the average, which smooths outliers."""
    results = {name: estimate_1rm(weight, reps, name) for name in FORMULAS}
    results["average"] = round(sum(results.values()) / len(results), 2)
    return results


def weight_for_reps(one_rm: float, reps: int, formula: str = "epley") -> float:
    """Inverse of estimate_1rm: what weight can you do for `reps` reps?"""
    if reps < 1:
        raise ValueError("reps must be at least 1")
    if reps == 1:
        return round(one_rm, 2)
    # Invert each formula algebraically.
    if formula == "epley":
        w = one_rm / (1 + reps / 30)
    elif formula == "brzycki":
        w = one_rm * (37 - reps) / 36
    elif formula == "lombardi":
        w = one_rm / reps ** 0.10
    elif formula == "oconner":
        w = one_rm / (1 + reps / 40)
    else:
        raise ValueError(f"unknown formula '{formula}'")
    return round(w, 2)


# ---------------------------------------------------------------------------
# Plate loading
# ---------------------------------------------------------------------------

# Standard kg plates found in most gyms.
DEFAULT_PLATES_KG = [25, 20, 15, 10, 5, 2.5, 1.25]


def plate_breakdown(
    target: float,
    bar: float = 20.0,
    available: list[float] | None = None,
) -> dict:
    """
    Work out which plates to load PER SIDE to hit `target` total weight.

    Returns the achievable weight (which may be a touch under target if the
    plates don't divide evenly) and the per-side plate list.
    """
    if available is None:
        available = DEFAULT_PLATES_KG
    plates = sorted(available, reverse=True)

    if target < bar:
        raise ValueError(f"target {target} is lighter than the bar ({bar})")

    per_side = (target - bar) / 2
    remaining = per_side
    loaded: list[float] = []
    for p in plates:
        while remaining >= p - 1e-9:
            loaded.append(p)
            remaining = round(remaining - p, 4)

    achieved = round(bar + 2 * sum(loaded), 2)
    return {
        "target": target,
        "bar": bar,
        "achieved": achieved,
        "leftover_per_side": round(remaining, 2),
        "per_side": loaded,
    }


# ---------------------------------------------------------------------------
# Warmup ramp
# ---------------------------------------------------------------------------

def warmup_scheme(working_weight: float, sets: int = 4, bar: float = 20.0) -> list[dict]:
    """
    Build a ramp of warmup sets from the empty bar up to your working weight.
    Percentages are the classic 40/55/70/85 feel, scaled to the set count.
    """
    if sets < 1:
        raise ValueError("sets must be at least 1")
    scheme = []
    for i in range(sets):
        pct = 0.4 + (0.85 - 0.4) * (i / max(sets - 1, 1))
        raw = working_weight * pct
        # Round to nearest 2.5 kg so it's actually loadable, floored at the bar.
        rounded = max(bar, round(raw / 2.5) * 2.5)
        reps = [5, 5, 3, 2, 1][min(i, 4)]
        scheme.append({"set": i + 1, "weight": rounded, "reps": reps, "percent": round(pct * 100)})
    return scheme


# ---------------------------------------------------------------------------
# Wilks-style relative strength score
# ---------------------------------------------------------------------------
# Wilks lets you compare lifters across bodyweights. Coefficients are the
# original published Wilks coefficients.


def wilks_score(total: float, bodyweight: float, sex: str = "male") -> float:
    """
    Return a Wilks coefficient * total. Uses the original Wilks polynomial.
    Higher = stronger relative to bodyweight.
    """
    sex = sex.lower()
    if sex in ("m", "male"):
        a, b, c, d, e, f = (
            -216.0475144, 16.2606339, -0.002388645,
            -0.00113732, 7.01863e-06, -1.291e-08,
        )
    elif sex in ("f", "female"):
        a, b, c, d, e, f = (
            594.31747775582, -27.23842536447, 0.82112226871,
            -0.00930733913, 0.00004731582, -0.00000009054,
        )
    else:
        raise ValueError("sex must be 'male' or 'female'")
    bw = bodyweight
    coeff = 500 / (a + b * bw + c * bw**2 + d * bw**3 + e * bw**4 + f * bw**5)
    return round(coeff * total, 2)


# ---------------------------------------------------------------------------
# Progression program generator (the POST endpoint's brains)
# ---------------------------------------------------------------------------

@dataclass
class ProgramWeek:
    week: int
    top_set_weight: float
    top_set_reps: int
    estimated_1rm: float


def build_program(
    current_1rm: float,
    goal_1rm: float,
    weeks: int,
    formula: str = "epley",
    bar: float = 20.0,
) -> dict:
    """
    Linear-ish periodized ramp from current 1RM to goal 1RM over `weeks`.

    Reps step down as intensity climbs (classic 5 -> 3 -> 1 wave), and the
    final week is a peak single at (or near) the goal.
    """
    if weeks < 2:
        raise ValueError("weeks must be at least 2")
    if goal_1rm <= current_1rm:
        raise ValueError("goal_1rm should be higher than current_1rm")

    plan: list[dict] = []
    for i in range(weeks):
        frac = i / (weeks - 1)
        target_1rm = current_1rm + (goal_1rm - current_1rm) * frac
        # Wave reps: earlier weeks higher reps, taper to a single.
        if frac < 0.34:
            reps = 5
        elif frac < 0.67:
            reps = 3
        elif frac < 1.0:
            reps = 2
        else:
            reps = 1
        top_weight = weight_for_reps(target_1rm, reps, formula)
        # Snap to nearest loadable 2.5 kg.
        top_weight = round(top_weight / 2.5) * 2.5
        loading = plate_breakdown(max(top_weight, bar), bar=bar)
        plan.append({
            "week": i + 1,
            "top_set": f"{top_weight} kg x {reps}",
            "top_set_weight": top_weight,
            "top_set_reps": reps,
            "estimated_1rm_at_this_load": estimate_1rm(top_weight, reps, formula),
            "plates_per_side": loading["per_side"],
        })

    return {
        "current_1rm": current_1rm,
        "goal_1rm": goal_1rm,
        "weeks": weeks,
        "formula": formula,
        "weekly_gain": round((goal_1rm - current_1rm) / (weeks - 1), 2),
        "plan": plan,
    }
