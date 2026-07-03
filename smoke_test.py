"""Quick smoke test hitting every endpoint via the FastAPI test client."""
from fastapi.testclient import TestClient
from main import app

c = TestClient(app)

def show(name, r):
    print(f"\n=== {name} -> {r.status_code} ===")
    print(r.json())
    assert r.status_code == 200, f"{name} failed"

show("GET /health", c.get("/health"))
show("GET /formulas", c.get("/formulas"))
show("GET /1rm", c.get("/1rm", params={"weight": 100, "reps": 5}))
show("GET /plates", c.get("/plates", params={"target": 102.5}))
show("GET /warmup", c.get("/warmup", params={"working_weight": 100}))
show("GET /wilks", c.get("/wilks", params={"total": 100, "bodyweight": 70}))
show("POST /program", c.post("/program", json={"current_1rm": 100, "goal_1rm": 135, "weeks": 10}))

# error path
r = c.get("/1rm", params={"weight": 100, "reps": 5, "formula": "bogus"})
print(f"\n=== bad formula -> {r.status_code} (expect 400) ===")
assert r.status_code == 400

print("\nALL GOOD")
