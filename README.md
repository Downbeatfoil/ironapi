# IronAPI 🏋️

A strength-training API. Feed it a lift and it does the barbell math for you:
estimate your 1-rep max, figure out which plates to load, build a warmup ramp,
score your lift with Wilks, and generate a full multi-week program to hit a
strength goal.

I built this because I'm chasing a 135 kg bench and got tired of doing the
"okay if I did 100 for 5, what's my max, and what should I be lifting in 6
weeks" math in my head. So I turned it into an API.

Live docs (Swagger UI): **`/docs`** — every endpoint is there and you can try
each one right in the browser.

## Endpoints

| Method | Path | What it does |
|--------|------|--------------|
| GET | `/health` | Is the service up? |
| GET | `/formulas` | List supported 1RM formulas |
| GET | `/1rm?weight=100&reps=5` | Estimate 1-rep max (all formulas + average) |
| GET | `/plates?target=102.5&bar=20` | Which plates go on each side |
| GET | `/warmup?working_weight=100&sets=4` | A warmup ramp up to your top set |
| GET | `/wilks?total=100&bodyweight=70&sex=male` | Bodyweight-adjusted strength score |
| GET | `/convert?value=100&from=kg&to=lb` | Convert weight between kg and lb |
| GET | `/rpe?weight=100&reps=5&rpe=9` | %1RM and e1RM from an RPE-logged set |
| GET | `/percentages?one_rm=116` | Rep-by-rep "what to lift" table off a 1RM |
| POST | `/program` | Generate a week-by-week progression program |
| POST | `/session` | Summarize a whole workout (tonnage, best e1RM per lift) |

### Example: estimate a 1-rep max

```bash
curl "http://localhost:8000/1rm?weight=100&reps=5"
```

```json
{
  "input": {"weight": 100.0, "reps": 5, "formula": "epley"},
  "estimated_1rm": 116.67,
  "all_formulas": {"epley": 116.67, "brzycki": 112.5, "lombardi": 117.46, "oconner": 112.5, "average": 114.78}
}
```

### Example: build a program (POST)

```bash
curl -X POST "http://localhost:8000/program" \
  -H "Content-Type: application/json" \
  -d '{"current_1rm": 100, "goal_1rm": 135, "weeks": 10}'
```

Returns a 10-week plan where reps wave down (5 → 3 → 2 → 1) as the weight
climbs, each week annotated with the exact plates to load, peaking at a goal
single in the final week.

## Run it locally

```bash
pip install -r requirements.txt
uvicorn main:app --reload
```

Then open http://localhost:8000/docs.

Run the smoke test to check every endpoint:

```bash
python smoke_test.py
```

## How it's built

- **`main.py`** — the FastAPI app. Thin layer: parse/validate input, call the
  math, return JSON. FastAPI auto-generates the OpenAPI docs at `/docs`.
- **`strength.py`** — all the actual math as pure functions (1RM formulas,
  plate loading, warmup ramps, Wilks, the program generator). No framework
  imports, so it's easy to test.

## Notes / things I learned

- The four 1RM formulas disagree more the higher the rep count, which is why
  `/1rm` returns all of them plus an average instead of picking one.
- Brzycki's formula divides by `(37 - reps)`, so it blows up near 37 reps —
  fine for real training ranges but worth knowing.
- Plate loading is a greedy largest-first fill per side; if the target doesn't
  divide evenly into available plates it returns the closest achievable weight
  and the leftover.

## License

MIT — do whatever you want with it.
