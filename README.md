# ExamGrid — Exam Timetabling Agent

> Constraint-satisfaction scheduling with AC-3 propagation, soft preferences, a drag-and-drop web editor, and benchmark tooling. Pure Python + one HTML file. Zero external dependencies.

---

## What it does

Generating a valid exam timetable means satisfying three hard constraints simultaneously across every exam:

| Constraint | Rule |
|---|---|
| 🏛 Room conflict | No two exams share a room at the same time |
| 👩‍🎓 Student conflict | No student sits two exams in the same slot |
| 👨‍🏫 Lecturer conflict | No lecturer supervises two exams simultaneously |

ExamGrid solves this automatically using **backtracking search** accelerated by two techniques:

- **MRV heuristic** (Minimum Remaining Values) — schedules the hardest-to-place exam first, surfacing dead ends early
- **AC-3 constraint propagation** — prunes impossible domain values *before* search begins, so the backtracker never wastes time on provably invalid placements

On top of hard constraints, the solver scores and optimises **soft preferences**: preferred time slots, preferred rooms, and back-to-back lecturer penalties. Value ordering during search naturally favours lower-penalty assignments.

---

## Architecture

```
examgrid/
├── timetable.py      # Core solver, data models, CSV I/O, benchmarking
├── server.py         # Stdlib HTTP server — no framework required
├── index.html        # Drag-and-drop web UI — single self-contained file
└── data/
    ├── exams.csv     # Sample exam data
    ├── rooms.csv     # Sample room data
    └── slots.csv     # Sample time slots
```

### timetable.py

The entire solver lives here.

| Component | Purpose |
|---|---|
| `Room`, `Exam` | Frozen dataclasses — immutable, hashable |
| `build_conflict_graph()` | Pre-computes which exam pairs conflict (shared students or lecturer) |
| `ac3()` / `_revise()` | Arc-consistency propagation — prunes domains before search |
| `ExamTimetablingAgent` | Backtracking search with MRV + forward-checking |
| `score_assignment()` | Soft-constraint penalty scorer (lower = better) |
| `load_*_from_csv()` | CSV importers for exams, rooms, and slots |
| `generate_large_dataset()` | Synthetic university-scale problem generator for benchmarks |
| `run_benchmark()` | Timed run returning stats dict; pairs well with `print_benchmark_table()` |

### server.py

A zero-dependency HTTP server (`http.server` stdlib only). Serves `index.html` and exposes three JSON endpoints:

| Endpoint | Method | Purpose |
|---|---|---|
| `/sample` | GET | Returns built-in sample data |
| `/solve` | POST | Runs the solver, returns timetable + stats |
| `/validate` | POST | Validates a user-edited assignment live |
| `/benchmark` | POST | Runs AC-3 vs no-AC-3 comparison across dataset sizes |

### index.html (UI highlights)

The UI is a single self-contained file with no build step. Notable features now implemented in the front end:

- **Drag-and-drop grid** — drop exam cards between slots/rooms; swapping two cards is supported.
- **Timed slots** — slots can include dates and start/end times; preset duration buttons (45, 60, 90, 120 minutes) compute end times from a start time.
- **Drag-to-reorder slots** — reorder the ordered slot list; slot order affects the grid and soft scoring.
- **Modal exam editor** — a slide-out modal for editing exam code, lecturer, student tags, preferred slots and rooms, duplicate/delete.
- **Derived views** — lecturer and student panels are computed from exams for quick inspection.
- **Stale-data banner** — when structural data (exams/rooms/slots) changes, the UI clears the current assignment and shows a banner reminding you to re-run the solver.
- **Live conflict detection & validation** — `/validate` runs after edits or drag events and highlights issues in the grid.
- **Soft score display** — colour-coded penalty updates appear after solving or validation.
- **CSV import** — drag a CSV onto the drop zone or use the file picker; simple parsing for quick entry.
- **Benchmark tab** — charts and stats comparing AC-3 vs plain backtracking across scenarios.

The UI also normalises incoming server payloads (`hydrateStateFromPayload`, `normalize*` helpers) to tolerate missing or malformed fields and keep the sidebar stable when the server is offline.

---

## Quick start

```bash
# 1. Clone
git clone <your-repo-url>
cd examgrid

# 2. Start the server (Python 3.10+ required, no pip install needed)
python server.py
# → Timetabling server running at http://localhost:8765

# 3. Open the UI
open http://localhost:8765
```

That's it. Hit **Load Sample** then **⚡ Solve**.

---

## CLI usage

```bash
# Default scenario
python timetable.py

# Run all three built-in scenarios
python timetable.py --scenario all

# Load from CSV
python timetable.py --csv-dir data/

# Disable AC-3 (useful for benchmarking)
python timetable.py --scenario default --no-ac3

# Verbose search trace (first 200 steps)
python timetable.py --scenario default --verbose

# Benchmark AC-3 vs plain backtracking across synthetic datasets
python timetable.py --scenario benchmark
```

### Built-in scenarios

| Scenario | Description |
|---|---|
| `default` | 6 exams, 3 rooms, 5 slots — standard scheduling |
| `capacity` | Same exams, rooms too small — AC-3 detects infeasibility instantly |
| `students` | Heavy student overlaps — forces real backtracking |
| `benchmark` | Synthetic datasets at 10 / 20 / 30 exams, AC-3 vs no-AC-3 |

---

## CSV format

### exams.csv

```
code,students,lecturer,preferred_slots,preferred_rooms
CSC101,S1;S2;S3;S4;S5;S6,Dr. Amina,Day 1 Morning,
MAT102,S4;S5;S6;S7;S8,Dr. Kamau,,
PHY103,S1;S7;S8;S9,Dr. Otieno,,Hall-A
```

Students are semicolon-separated within the cell. `preferred_slots` and `preferred_rooms` are optional — leave blank to express no preference.

### rooms.csv

```
name,capacity,preferred
Hall-A,120,1
Hall-B,80,0
Room-C,40,0
```

### slots.csv

```
slot
Day 1 Morning
Day 1 Afternoon
Day 2 Morning
```

---

## Outputs

Every solve run writes three files to `output/`:

| File | Contents |
|---|---|
| `timetable_<scenario>.csv` | Flat table — slot, room, exam, lecturer, student count |
| `timetable_<scenario>.pdf` | Plain-text PDF (no external library required) |
| `timetable_<scenario>.json` | Full result including stats, soft score, and assignment map |

---

## Algorithm notes

### Why AC-3?

Backtracking alone has exponential worst-case complexity. AC-3 runs in **O(ed³)** time (where *e* = arcs, *d* = max domain size) and eliminates values that cannot participate in any solution. For capacity-constrained or heavily conflicted problems, it can detect infeasibility in milliseconds — before the backtracker is even called.

The tradeoff: AC-3 adds overhead on easy problems where no pruning occurs. The toggle in the UI and `--no-ac3` flag let you compare both modes on your specific data.

### Soft constraint scoring

After a valid assignment is found, `score_assignment()` computes:

```
penalty = Σ (unmet slot preference × 5)
    + Σ (unmet room preference × 3)
    + Σ (back-to-back lecturer pairs × 10)
```

Value ordering during search tries low-penalty candidates first, so the first valid solution found is typically close to optimal on soft constraints.

### Scaling up

For 50+ exams, consider:

- **AC-3 with forward checking** — prune domains dynamically after each assignment (the forward-checking skeleton is already in `backtracking_search` via `saved_domains`)
- **Min-conflicts local search** — fast for large problems but incomplete (may miss solutions)
- **Integer programming** — use PuLP or OR-Tools for guaranteed optimal solutions on university scale

---

## Extending the solver

### Add a new hard constraint

```python
# In ExamTimetablingAgent.is_valid_assignment()
# Example: no exams on the same day in the same building
if same_day(candidate_slot, assigned_slot) and same_building(candidate_room, assigned_room):
    return False
```

### Add a new soft penalty

```python
# In score_assignment()
# Example: penalise Friday afternoon slots
if 'Friday Afternoon' in slot:
    total += 8
```

### Plug in real student data

Replace `build_sample_data()` with a function that reads from your SIS (Student Information System) and returns `(list[Exam], list[Room], list[str])`. The solver is agnostic to data source.

---

## Background

This solver implements Backtracking Search for CSPs as described in:

> Russell, S. & Norvig, P. (2020). *Artificial Intelligence: A Modern Approach* (4th ed.), Chapter 6 — Constraint Satisfaction Problems.

The MRV heuristic (also called *fail-first*) and AC-3 arc-consistency are among the most effective general techniques for reducing search in discrete CSPs.

---

## License

MIT