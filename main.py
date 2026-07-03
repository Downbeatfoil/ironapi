"""
IronAPI - a strength training API.

Give it a lift (weight x reps) and it tells you your estimated 1-rep max,
how to load the bar, how to warm up, your Wilks score, and it can generate a
full multi-week program to get you from where you are to a goal.

Built for Hack Club's RaspAPI (raspapi.hackclub.com). Docs live at /docs.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

import strength

app = FastAPI(
    title="IronAPI",
    description=(
        "A strength-training API: 1-rep-max estimation, plate loading, warmup "
        "ramps, Wilks scores, and full program generation. "
        "Interactive docs are right here at /docs."
    ),
    version="1.0.0",
)


@app.get("/", include_in_schema=False)
def root():
    # Send humans straight to the interactive docs.
    return RedirectResponse(url="/docs")


@app.get("/health", tags=["meta"])
def health():
    """Liveness check. Returns ok if the service is up."""
    return {"status": "ok", "service": "IronAPI", "version": app.version}


@app.get("/formulas", tags=["meta"])
def list_formulas():
    """List the 1-rep-max formulas this API supports."""
    return {
        "formulas": list(strength.FORMULAS.keys()),
        "note": "Pass any of these as the ?formula= parameter on /1rm.",
    }


@app.get("/1rm", tags=["calculations"])
def one_rep_max(
    weight: float = Query(..., gt=0, description="Weight lifted, in kg"),
    reps: int = Query(..., ge=1, le=20, description="Reps completed (1-20)"),
    formula: str = Query("epley", description="epley | brzycki | lombardi | oconner"),
):
    """
    Estimate your 1-rep max from a set. Also returns every formula's estimate
    plus the average so you can see how much they disagree.
    """
    try:
        best = strength.estimate_1rm(weight, reps, formula)
        allf = strength.estimate_all(weight, reps)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {
        "input": {"weight": weight, "reps": reps, "formula": formula},
        "estimated_1rm": best,
        "all_formulas": allf,
    }


@app.get("/plates", tags=["calculations"])
def plates(
    target: float = Query(..., gt=0, description="Total target weight, in kg"),
    bar: float = Query(20.0, ge=0, description="Barbell weight, in kg (default 20)"),
    available: str | None = Query(
        None,
        description="Comma-separated plate sizes you own, e.g. '25,20,10,5'. "
        "Omit to use standard gym plates.",
    ),
):
    """Tell me a target weight and I'll tell you which plates to put on each side."""
    plate_list = None
    if available:
        try:
            plate_list = [float(x) for x in available.split(",") if x.strip()]
        except ValueError:
            raise HTTPException(status_code=400, detail="available must be comma-separated numbers")
    try:
        return strength.plate_breakdown(target, bar=bar, available=plate_list)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/warmup", tags=["calculations"])
def warmup(
    working_weight: float = Query(..., gt=0, description="Your top working weight, in kg"),
    sets: int = Query(4, ge=1, le=8, description="How many warmup sets (1-8)"),
    bar: float = Query(20.0, ge=0, description="Barbell weight, in kg"),
):
    """Generate a warmup ramp from the empty bar up to your working weight."""
    try:
        return {"working_weight": working_weight, "warmup": strength.warmup_scheme(working_weight, sets, bar)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/wilks", tags=["calculations"])
def wilks(
    total: float = Query(..., gt=0, description="Your lift or total, in kg"),
    bodyweight: float = Query(..., gt=0, description="Bodyweight, in kg"),
    sex: str = Query("male", description="male | female"),
):
    """Return a Wilks score so you can compare strength across bodyweights."""
    try:
        score = strength.wilks_score(total, bodyweight, sex)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"total": total, "bodyweight": bodyweight, "sex": sex, "wilks": score}


# ---- POST: program generator -------------------------------------------------

class ProgramRequest(BaseModel):
    current_1rm: float = Field(..., gt=0, description="Your current 1-rep max, in kg", examples=[100])
    goal_1rm: float = Field(..., gt=0, description="Your target 1-rep max, in kg", examples=[135])
    weeks: int = Field(..., ge=2, le=52, description="Program length in weeks", examples=[10])
    formula: str = Field("epley", description="Which 1RM formula to plan against")
    bar: float = Field(20.0, ge=0, description="Barbell weight, in kg")


@app.post("/program", tags=["calculations"])
def program(req: ProgramRequest):
    """
    Generate a full weekly progression program from your current 1RM to a goal.

    Reps wave down (5 -> 3 -> 2 -> 1) as the weights climb, and each week comes
    with the exact plates to load. Peaks with a goal single in the final week.
    """
    try:
        return strength.build_program(
            req.current_1rm, req.goal_1rm, req.weeks, req.formula, req.bar
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
