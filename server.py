"""
Web server for the Exam Timetabling Agent UI.
Endpoints:
  GET  /              → serve index.html
  POST /solve         → run solver, return JSON timetable
  POST /validate      → validate a user-edited assignment
  POST /benchmark     → run benchmark comparisons
  GET  /sample        → return sample data as JSON for UI population
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
import urllib.parse

# Import from our solver
import sys
sys.path.insert(0, str(Path(__file__).parent))
from timetable import (
    Exam, Room, ExamTimetablingAgent,
    build_sample_data, generate_large_dataset,
    score_assignment, run_benchmark, build_rows,
)


def solve_request(body: dict) -> dict:
    """Parse request body, run solver, return result."""
    # Build exams
    exams = []
    for e in body.get("exams", []):
        exams.append(Exam(
            code=e["code"],
            students=frozenset(e.get("students", [])),
            lecturer=e["lecturer"],
            preferred_slots=frozenset(e.get("preferred_slots", [])),
            preferred_rooms=frozenset(e.get("preferred_rooms", [])),
        ))

    rooms = [Room(r["name"], int(r["capacity"])) for r in body.get("rooms", [])]
    time_slots = body.get("time_slots", [])
    use_ac3 = body.get("use_ac3", True)

    if not exams or not rooms or not time_slots:
        return {"error": "Missing exams, rooms, or time_slots"}

    agent = ExamTimetablingAgent(exams, rooms, time_slots, use_ac3=use_ac3)
    agent.reset_counters()
    t0 = time.perf_counter()
    assignment = agent.backtracking_search()
    elapsed = time.perf_counter() - t0

    if assignment is None:
        return {
            "solved": False,
            "stats": {
                "time_s": round(elapsed, 6),
                "nodes": agent.nodes_explored,
                "backtracks": agent.backtracks,
                "ac3_pruned": agent.ac3_pruned,
            }
        }

    rows = build_rows(assignment, agent.exam_map, time_slots)
    soft = score_assignment(assignment, agent.exam_map, time_slots)
    issues = agent.validate_solution(assignment)

    return {
        "solved": True,
        "timetable": rows,
        "assignment": {k: list(v) for k, v in assignment.items()},
        "soft_score": soft,
        "issues": issues,
        "stats": {
            "time_s": round(elapsed, 6),
            "nodes": agent.nodes_explored,
            "backtracks": agent.backtracks,
            "ac3_pruned": agent.ac3_pruned,
        }
    }


def validate_request(body: dict) -> dict:
    """Validate a user-edited assignment."""
    exams_raw = body.get("exams", [])
    rooms_raw = body.get("rooms", [])
    time_slots = body.get("time_slots", [])
    assignment_raw = body.get("assignment", {})  # {code: [slot, room]}

    exams = [Exam(e["code"], frozenset(e.get("students", [])), e["lecturer"]) for e in exams_raw]
    rooms = [Room(r["name"], int(r["capacity"])) for r in rooms_raw]
    assignment = {k: tuple(v) for k, v in assignment_raw.items()}

    agent = ExamTimetablingAgent(exams, rooms, time_slots)
    issues = agent.validate_solution(assignment)
    soft = score_assignment(assignment, agent.exam_map, time_slots)
    return {"issues": issues, "soft_score": soft, "valid": len(issues) == 0}


def benchmark_request(body: dict) -> dict:
    sizes = body.get("sizes", [6, 10])
    results = []
    for n in sizes:
        e, r, s = generate_large_dataset(n_exams=n, n_rooms=5, n_slots=8, seed=42)
        r_ac3    = run_benchmark(f"{n}_exams_AC3",    e, r, s, use_ac3=True)
        r_no_ac3 = run_benchmark(f"{n}_exams_noAC3",  e, r, s, use_ac3=False)
        results.extend([r_ac3, r_no_ac3])
    return {"results": results}


def sample_data_response() -> dict:
    exams, rooms, time_slots = build_sample_data()
    return {
        "exams": [
            {
                "code": e.code,
                "students": sorted(e.students),
                "lecturer": e.lecturer,
                "preferred_slots": sorted(e.preferred_slots),
                "preferred_rooms": sorted(e.preferred_rooms),
            }
            for e in exams
        ],
        "rooms": [{"name": r.name, "capacity": r.capacity} for r in rooms],
        "time_slots": time_slots,
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # suppress default logging

    def _send_json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, content_type: str) -> None:
        content = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length)) if length else {}

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        base = Path(__file__).parent

        if path in ("/", "/index.html"):
            self._send_file(base / "index.html", "text/html; charset=utf-8")
        elif path == "/sample":
            self._send_json(sample_data_response())
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        body = self._read_body()

        if path == "/solve":
            self._send_json(solve_request(body))
        elif path == "/validate":
            self._send_json(validate_request(body))
        elif path == "/benchmark":
            self._send_json(benchmark_request(body))
        else:
            self._send_json({"error": "Not found"}, 404)


def run(port: int = 8765) -> None:
    server = HTTPServer(("0.0.0.0", port), Handler)
    print(f"Timetabling server running at http://localhost:{port}")
    server.serve_forever()


if __name__ == "__main__":
    run()
