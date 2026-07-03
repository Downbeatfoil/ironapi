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


# ---------------------------------------------------------------------------
# Unit conversion
# ---------------------------------------------------------------------------

_LB_PER_KG = 2.2046226218


def convert_weight(value: float, frm: str, to: str) -> float:
    """Convert between kg and lb."""
    frm, to = frm.lower(), to.lower()
    units = {"kg", "lb", "lbs", "pound", "pounds", "kilogram", "kilograms"}
    if frm not in units or to not in units:
        raise ValueError("units must be 'kg' or 'lb'")
    is_kg = lambda u: u.startswith("k")
    if is_kg(frm) == is_kg(to):
        return round(value, 2)
    if is_kg(frm):
        return round(value * _LB_PER_KG, 2)
    return round(value / _LB_PER_KG, 2)


# ---------------------------------------------------------------------------
# RPE (Rate of Perceived Exertion) <-> intensity
# ---------------------------------------------------------------------------
# Model: RPE 10 means 0 reps in reserve (RIR), RPE 9 = 1 RIR, and so on. So the
# reps you *could* have done to failure is reps + (10 - rpe). Feed that through
# Epley to get the %1RM the set represents. Simple, principled, and matches
# published RPE charts closely in normal ranges.

def rpe_to_percentage(reps: int, rpe: float) -> float:
    if reps < 1:
        raise ValueError("reps must be at least 1")
    if not 5.0 <= rpe <= 10.0:
        raise ValueError("rpe must be between 5 and 10")
    reps_to_failure = reps + (10 - rpe)
    pct = 100 / (1 + reps_to_failure / 30)
    return round(pct, 2)


def e1rm_from_rpe(weight: float, reps: int, rpe: float) -> float:
    """Estimated 1RM from a set logged with an RPE."""
    pct = rpe_to_percentage(reps, rpe)
    return round(weight / (pct / 100), 2)


# ---------------------------------------------------------------------------
# Percentage table
# ---------------------------------------------------------------------------

def percentage_table(one_rm: float, formula: str = "epley", max_reps: int = 12) -> list[dict]:
    """
    Classic "what should I lift for N reps" table derived from a 1RM.
    Returns weight (snapped to 2.5 kg) and the % of 1RM for reps 1..max_reps.
    """
    if one_rm <= 0:
        raise ValueError("one_rm must be positive")
    rows = []
    for reps in range(1, max_reps + 1):
        w = weight_for_reps(one_rm, reps, formula)
        rows.append({
            "reps": reps,
            "weight": round(w / 2.5) * 2.5,
            "percent_of_1rm": round(w / one_rm * 100, 1),
        })
    return rows


# ---------------------------------------------------------------------------
# Session analysis (POST /session)
# ---------------------------------------------------------------------------

def analyze_session(sets: list[dict]) -> dict:
    """
    Take a logged workout (a list of sets) and summarize it: best estimated
    1RM per exercise, total tonnage (sum of weight x reps), and set counts.

    Each set: {"exercise": str, "weight": float, "reps": int, "rpe": float?}
    """
    if not sets:
        raise ValueError("provide at least one set")

    by_exercise: dict[str, dict] = {}
    total_tonnage = 0.0
    for i, s in enumerate(sets):
        name = str(s.get("exercise", "unknown")).strip().lower()
        weight = float(s["weight"])
        reps = int(s["reps"])
        rpe = s.get("rpe")
        if weight <= 0 or reps < 1:
            raise ValueError(f"set {i}: weight must be > 0 and reps >= 1")

        if rpe is not None:
            e1rm = e1rm_from_rpe(weight, reps, float(rpe))
        else:
            e1rm = estimate_1rm(weight, reps)

        tonnage = weight * reps
        total_tonnage += tonnage

        bucket = by_exercise.setdefault(
            name, {"exercise": name, "sets": 0, "reps": 0, "tonnage": 0.0, "best_e1rm": 0.0}
        )
        bucket["sets"] += 1
        bucket["reps"] += reps
        bucket["tonnage"] = round(bucket["tonnage"] + tonnage, 2)
        bucket["best_e1rm"] = max(bucket["best_e1rm"], e1rm)

    return {
        "total_sets": len(sets),
        "total_tonnage": round(total_tonnage, 2),
        "exercises": list(by_exercise.values()),
    }
