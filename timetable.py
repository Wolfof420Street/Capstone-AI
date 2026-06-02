"""
Exam Timetabling Agent
======================
Features:
  - Backtracking search with MRV heuristic
  - AC-3 constraint propagation (proactive domain pruning)
  - Soft constraints (room preferences, time preferences, back-to-back penalties)
  - CSV import/export
  - Solution validation
  - Benchmarking utilities
"""

from __future__ import annotations

import copy
import csv
import json
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Room:
    name: str
    capacity: int
    preferred: bool = False          # soft: some exams prefer this room


@dataclass(frozen=True)
class Exam:
    code: str
    students: frozenset[str]
    lecturer: str
    preferred_slots: frozenset[str] = field(default_factory=frozenset)   # soft
    preferred_rooms: frozenset[str] = field(default_factory=frozenset)   # soft

    @property
    def size(self) -> int:
        return len(self.students)


# ---------------------------------------------------------------------------
# Soft-constraint scoring
# ---------------------------------------------------------------------------

WEIGHT_PREFERRED_SLOT   = 5
WEIGHT_PREFERRED_ROOM   = 3
WEIGHT_BACK_TO_BACK     = 10   # penalty per back-to-back pair (same lecturer)


def score_assignment(
    assignment: dict[str, tuple[str, str]],
    exam_map: dict[str, Exam],
    time_slots: list[str],
) -> int:
    """
    Lower score = better.
    Penalties:
      - each exam not in its preferred slot  → +5
      - each exam not in a preferred room    → +3
      - each pair of exams for the same lecturer in consecutive slots → +10
    """
    total = 0
    slot_index = {s: i for i, s in enumerate(time_slots)}

    for code, (slot, room) in assignment.items():
        exam = exam_map[code]
        if exam.preferred_slots and slot not in exam.preferred_slots:
            total += WEIGHT_PREFERRED_SLOT
        if exam.preferred_rooms and room not in exam.preferred_rooms:
            total += WEIGHT_PREFERRED_ROOM

    # back-to-back lecturer penalty
    lecturer_slots: dict[str, list[int]] = {}
    for code, (slot, _) in assignment.items():
        lec = exam_map[code].lecturer
        lecturer_slots.setdefault(lec, []).append(slot_index.get(slot, -999))

    for lec, indices in lecturer_slots.items():
        sorted_indices = sorted(indices)
        for a, b in zip(sorted_indices, sorted_indices[1:]):
            if b - a == 1:
                total += WEIGHT_BACK_TO_BACK

    return total


# ---------------------------------------------------------------------------
# AC-3 constraint propagation
# ---------------------------------------------------------------------------

def build_conflict_graph(exams: list[Exam]) -> dict[str, set[str]]:
    """
    Returns adjacency: code → set of codes that conflict with it.
    Two exams conflict if they share a student OR share a lecturer.
    """
    graph: dict[str, set[str]] = {e.code: set() for e in exams}
    for i, a in enumerate(exams):
        for b in exams[i + 1:]:
            if a.students & b.students or a.lecturer == b.lecturer:
                graph[a.code].add(b.code)
                graph[b.code].add(a.code)
    return graph


def ac3(
    domains: dict[str, list[tuple[str, str]]],
    conflict_graph: dict[str, set[str]],
) -> tuple[dict[str, list[tuple[str, str]]], bool]:
    """
    AC-3 arc-consistency algorithm.
    Removes values from domains that are arc-inconsistent.

    Returns (pruned_domains, consistent).
    consistent=False means a domain was emptied → no solution possible.

    Arc constraint: if exam A conflicts with exam B, they cannot share the same time slot.
    """
    domains = {k: list(v) for k, v in domains.items()}   # shallow copy
    queue: deque[tuple[str, str]] = deque()

    # Initialise with all arcs
    for code, neighbours in conflict_graph.items():
        for neighbour in neighbours:
            queue.append((code, neighbour))

    while queue:
        xi, xj = queue.popleft()
        if _revise(domains, xi, xj):
            if not domains[xi]:
                return domains, False           # domain wiped out
            for xk in conflict_graph[xi]:
                if xk != xj:
                    queue.append((xk, xi))

    return domains, True


def _revise(
    domains: dict[str, list[tuple[str, str]]],
    xi: str,
    xj: str,
) -> bool:
    """
    Remove values from domains[xi] that have no compatible value in domains[xj].
    Two (slot, room) pairs are compatible if they are in DIFFERENT slots
    (hard constraint: conflicting exams can't share a time slot).
    """
    revised = False
    slots_j = {slot for slot, _ in domains[xj]}
    new_domain = [(slot, room) for slot, room in domains[xi] if slot not in slots_j or
                  # keep if there exists at least one value in xj with a different slot
                  any(s != slot for s, _ in domains[xj])]

    # Cleaner: keep (slot, room) in xi only if there exists some (s2, r2) in xj where s2 != slot
    filtered = []
    for slot, room in domains[xi]:
        if any(s != slot for s, _ in domains[xj]):
            filtered.append((slot, room))
        else:
            revised = True

    domains[xi] = filtered
    return revised


# ---------------------------------------------------------------------------
# Main solver
# ---------------------------------------------------------------------------

class ExamTimetablingAgent:
    def __init__(
        self,
        exams: list[Exam],
        rooms: list[Room],
        time_slots: list[str],
        use_ac3: bool = True,
        debug: bool = False,
    ) -> None:
        self.exams = exams
        self.rooms = rooms
        self.time_slots = time_slots
        self.use_ac3 = use_ac3
        self.debug = debug
        self.exam_map = {exam.code: exam for exam in self.exams}
        self.conflict_graph = build_conflict_graph(exams)

        # Initial domains: all (slot, room) pairs where room fits the exam
        self._initial_domains: dict[str, list[tuple[str, str]]] = {
            exam.code: [
                (slot, room.name)
                for slot in self.time_slots
                for room in self.rooms
                if room.capacity >= exam.size
            ]
            for exam in self.exams
        }

        self.domains: dict[str, list[tuple[str, str]]] = {}
        self.nodes_explored = 0
        self.backtracks = 0
        self.ac3_pruned = 0
        self.trace: list[str] = []

    def reset_counters(self) -> None:
        self.nodes_explored = 0
        self.backtracks = 0
        self.ac3_pruned = 0
        self.trace.clear()
        self.domains = {k: list(v) for k, v in self._initial_domains.items()}

    def _log(self, message: str) -> None:
        if self.debug:
            self.trace.append(message)

    # ------------------------------------------------------------------
    # Hard constraint check
    # ------------------------------------------------------------------

    def is_valid_assignment(
        self,
        exam_code: str,
        candidate: tuple[str, str],
        assignment: dict[str, tuple[str, str]],
    ) -> bool:
        current = self.exam_map[exam_code]
        c_slot, c_room = candidate

        for other_code, (o_slot, o_room) in assignment.items():
            other = self.exam_map[other_code]
            if c_slot == o_slot:
                if c_room == o_room:
                    return False                          # room clash
                if current.students & other.students:
                    return False                          # student clash
                if current.lecturer == other.lecturer:
                    return False                          # lecturer clash
        return True

    # ------------------------------------------------------------------
    # MRV variable selection
    # ------------------------------------------------------------------

    def select_unassigned_exam(
        self, assignment: dict[str, tuple[str, str]]
    ) -> str:
        unassigned = [e for e in self.exams if e.code not in assignment]
        return min(unassigned, key=lambda e: len(self.domains[e.code])).code

    # ------------------------------------------------------------------
    # Value ordering: prefer soft-constraint-friendly values first
    # ------------------------------------------------------------------

    def ordered_domain(
        self, exam_code: str, assignment: dict[str, tuple[str, str]]
    ) -> list[tuple[str, str]]:
        exam = self.exam_map[exam_code]
        slot_index = {s: i for i, s in enumerate(self.time_slots)}

        def candidate_penalty(candidate: tuple[str, str]) -> int:
            slot, room = candidate
            penalty = 0
            if exam.preferred_slots and slot not in exam.preferred_slots:
                penalty += WEIGHT_PREFERRED_SLOT
            if exam.preferred_rooms and room not in exam.preferred_rooms:
                penalty += WEIGHT_PREFERRED_ROOM
            # back-to-back: count lecturer exams in adjacent slots
            lec = exam.lecturer
            idx = slot_index.get(slot, 0)
            for _, (o_slot, _) in assignment.items():
                o_idx = slot_index.get(o_slot, -999)
                other_exam_code = [k for k, v in assignment.items() if v[0] == o_slot][0]
                if self.exam_map[other_exam_code].lecturer == lec and abs(o_idx - idx) == 1:
                    penalty += WEIGHT_BACK_TO_BACK
            return penalty

        return sorted(self.domains[exam_code], key=candidate_penalty)

    # ------------------------------------------------------------------
    # Backtracking with AC-3 forward-checking
    # ------------------------------------------------------------------

    def backtracking_search(
        self,
        assignment: dict[str, tuple[str, str]] | None = None,
    ) -> dict[str, tuple[str, str]] | None:
        if assignment is None:
            assignment = {}
            self.domains = {k: list(v) for k, v in self._initial_domains.items()}

            if self.use_ac3:
                self.domains, consistent = ac3(self.domains, self.conflict_graph)
                before = sum(len(v) for v in self._initial_domains.values())
                after  = sum(len(v) for v in self.domains.values())
                self.ac3_pruned = before - after
                self._log(f"AC-3 pruned {self.ac3_pruned} values from domains")
                if not consistent:
                    return None

        if len(assignment) == len(self.exams):
            return assignment

        exam_code = self.select_unassigned_exam(assignment)

        for candidate in self.ordered_domain(exam_code, assignment):
            self._log(f"Try {exam_code} -> {candidate}")
            if self.is_valid_assignment(exam_code, candidate, assignment):
                self.nodes_explored += 1
                assignment[exam_code] = candidate

                # Forward-check: save and prune domains
                saved_domains = {k: list(v) for k, v in self.domains.items()}
                self.domains[exam_code] = [candidate]

                result = self.backtracking_search(assignment)
                if result is not None:
                    return result

                # Backtrack
                self.backtracks += 1
                self._log(f"Backtrack {exam_code} (backtracks={self.backtracks})")
                del assignment[exam_code]
                self.domains = saved_domains

        return None

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def validate_solution(
        self, assignment: dict[str, tuple[str, str]]
    ) -> list[str]:
        issues: list[str] = []
        room_map = {r.name: r for r in self.rooms}

        for code, (slot, room_name) in assignment.items():
            exam = self.exam_map[code]
            room = room_map[room_name]
            if room.capacity < exam.size:
                issues.append(f"{code}: {exam.size} students exceed capacity {room.capacity} of {room_name}")

            for other_code, (o_slot, o_room) in assignment.items():
                if code >= other_code:
                    continue
                other = self.exam_map[other_code]
                if slot == o_slot:
                    if room_name == o_room:
                        issues.append(f"{code} & {other_code}: room clash in {room_name} at {slot}")
                    if exam.students & other.students:
                        clash = exam.students & other.students
                        issues.append(f"{code} & {other_code}: student clash {clash} at {slot}")
                    if exam.lecturer == other.lecturer:
                        issues.append(f"{code} & {other_code}: lecturer {exam.lecturer} clash at {slot}")
        return issues


# ---------------------------------------------------------------------------
# CSV import
# ---------------------------------------------------------------------------

def load_exams_from_csv(path: Path) -> list[Exam]:
    """
    Expected columns: code, students (semicolon-separated), lecturer,
                      preferred_slots (optional, semicolon-separated),
                      preferred_rooms (optional, semicolon-separated)
    """
    exams = []
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            students = frozenset(s.strip() for s in row["students"].split(";") if s.strip())
            preferred_slots = frozenset(
                s.strip() for s in row.get("preferred_slots", "").split(";") if s.strip()
            )
            preferred_rooms = frozenset(
                s.strip() for s in row.get("preferred_rooms", "").split(";") if s.strip()
            )
            exams.append(
                Exam(
                    code=row["code"].strip(),
                    students=students,
                    lecturer=row["lecturer"].strip(),
                    preferred_slots=preferred_slots,
                    preferred_rooms=preferred_rooms,
                )
            )
    return exams


def load_rooms_from_csv(path: Path) -> list[Room]:
    """
    Expected columns: name, capacity, preferred (optional, 0/1)
    """
    rooms = []
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rooms.append(
                Room(
                    name=row["name"].strip(),
                    capacity=int(row["capacity"]),
                    preferred=bool(int(row.get("preferred", "0"))),
                )
            )
    return rooms


def load_slots_from_csv(path: Path) -> list[str]:
    """Single-column CSV with header 'slot'."""
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        return [row["slot"].strip() for row in reader]


# ---------------------------------------------------------------------------
# CSV / PDF export
# ---------------------------------------------------------------------------

def build_rows(
    assignment: dict[str, tuple[str, str]],
    exam_map: dict[str, Exam],
    time_slots: list[str],
) -> list[dict]:
    slot_index = {s: i for i, s in enumerate(time_slots)}
    ordered = sorted(
        assignment.items(),
        key=lambda item: (slot_index.get(item[1][0], 0), item[1][1], item[0]),
    )
    return [
        {
            "time_slot":     slot,
            "room":          room,
            "exam_code":     code,
            "lecturer":      exam_map[code].lecturer,
            "student_count": exam_map[code].size,
        }
        for code, (slot, room) in ordered
    ]


def export_to_csv(rows: list[dict], output_path: Path) -> None:
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["time_slot", "room", "exam_code", "lecturer", "student_count"],
        )
        writer.writeheader()
        writer.writerows(rows)


def export_to_json(
    assignment: dict[str, tuple[str, str]],
    exam_map: dict[str, Exam],
    time_slots: list[str],
    soft_score: int,
    stats: dict,
    output_path: Path,
) -> None:
    rows = build_rows(assignment, exam_map, time_slots)
    payload = {
        "stats":      stats,
        "soft_score": soft_score,
        "timetable":  rows,
    }
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def escape_pdf(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def export_to_pdf(rows: list[dict], output_path: Path) -> None:
    lines = ["Generated Exam Timetable", ""]
    for row in rows:
        lines.append(
            f"{row['time_slot']} | {row['room']} | {row['exam_code']} | "
            f"{row['lecturer']} | Students: {row['student_count']}"
        )

    content_lines = ["BT", "/F1 12 Tf", "50 780 Td", "14 TL"]
    for i, line in enumerate(lines):
        prefix = "" if i == 0 else "T* "
        content_lines.append(f"{prefix}({escape_pdf(line)}) Tj")
    content_lines.append("ET")
    stream = "\n".join(content_lines).encode("latin-1", errors="replace")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
         b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for idx, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{idx} 0 obj\n".encode("latin-1"))
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")

    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects)+1}\n".encode("latin-1"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode("latin-1")
    )
    output_path.write_bytes(pdf)


# ---------------------------------------------------------------------------
# Sample data
# ---------------------------------------------------------------------------

def build_sample_data() -> tuple[list[Exam], list[Room], list[str]]:
    exams = [
        Exam("CSC101", frozenset({"S1","S2","S3","S4","S5","S6"}), "Dr. Amina",
             preferred_slots=frozenset({"Day 1 Morning"})),
        Exam("MAT102", frozenset({"S4","S5","S6","S7","S8"}),       "Dr. Kamau"),
        Exam("PHY103", frozenset({"S1","S7","S8","S9"}),            "Dr. Otieno",
             preferred_rooms=frozenset({"Hall-A"})),
        Exam("ENG104", frozenset({"S2","S3","S9","S10"}),           "Dr. Njeri"),
        Exam("STA105", frozenset({"S5","S8","S10","S11"}),          "Dr. Amina"),
        Exam("BUS106", frozenset({"S6","S9","S11","S12"}),          "Dr. Mwangi"),
    ]
    rooms = [Room("Hall-A", 120), Room("Hall-B", 80), Room("Room-C", 40)]
    time_slots = [
        "Day 1 Morning", "Day 1 Afternoon",
        "Day 2 Morning", "Day 2 Afternoon",
        "Day 3 Morning",
    ]
    return exams, rooms, time_slots


# ---------------------------------------------------------------------------
# Benchmark utilities
# ---------------------------------------------------------------------------

def generate_large_dataset(
    n_exams: int = 30,
    n_students: int = 200,
    n_rooms: int = 8,
    n_slots: int = 10,
    students_per_exam: int = 20,
    seed: int = 42,
) -> tuple[list[Exam], list[Room], list[str]]:
    """Generate a synthetic university-scale dataset."""
    import random
    rng = random.Random(seed)

    lecturers = [f"Prof_{i}" for i in range(max(1, n_exams // 3))]
    all_students = [f"STU{i:04d}" for i in range(n_students)]

    exams = []
    for i in range(n_exams):
        students = frozenset(rng.sample(all_students, min(students_per_exam, n_students)))
        exams.append(
            Exam(
                code=f"EXAM{i:03d}",
                students=students,
                lecturer=rng.choice(lecturers),
            )
        )

    rooms = [
        Room(f"Room_{chr(65+i)}", rng.randint(15, 60))
        for i in range(n_rooms)
    ]
    time_slots = [f"Slot_{i+1}" for i in range(n_slots)]
    return exams, rooms, time_slots


def run_benchmark(
    label: str,
    exams: list[Exam],
    rooms: list[Room],
    time_slots: list[str],
    use_ac3: bool = True,
) -> dict:
    agent = ExamTimetablingAgent(exams, rooms, time_slots, use_ac3=use_ac3)
    agent.reset_counters()
    t0 = time.perf_counter()
    assignment = agent.backtracking_search()
    elapsed = time.perf_counter() - t0

    result = {
        "label":          label,
        "exams":          len(exams),
        "rooms":          len(rooms),
        "slots":          len(time_slots),
        "use_ac3":        use_ac3,
        "solved":         assignment is not None,
        "time_s":         round(elapsed, 6),
        "nodes":          agent.nodes_explored,
        "backtracks":     agent.backtracks,
        "ac3_pruned":     agent.ac3_pruned,
        "soft_score":     score_assignment(assignment, agent.exam_map, time_slots)
                          if assignment else None,
    }
    return result


def print_benchmark_table(results: list[dict]) -> None:
    header = f"{'Label':<28} {'Exams':>5} {'AC3':>4} {'Solved':>6} {'Time(s)':>10} {'Nodes':>8} {'BT':>6} {'Pruned':>8} {'Soft':>6}"
    print("\n" + "=" * len(header))
    print(header)
    print("-" * len(header))
    for r in results:
        print(
            f"{r['label']:<28} {r['exams']:>5} {str(r['use_ac3']):>4} "
            f"{str(r['solved']):>6} {r['time_s']:>10.6f} {r['nodes']:>8} "
            f"{r['backtracks']:>6} {r['ac3_pruned']:>8} "
            f"{str(r['soft_score']) if r['soft_score'] is not None else 'N/A':>6}"
        )
    print("=" * len(header))


# ---------------------------------------------------------------------------
# CLI runner
# ---------------------------------------------------------------------------

def print_timetable(
    assignment: dict[str, tuple[str, str]],
    exam_map: dict[str, Exam],
    time_slots: list[str],
) -> None:
    rows = build_rows(assignment, exam_map, time_slots)
    print("\nGenerated Exam Timetable")
    print("=" * 70)
    for row in rows:
        print(
            f"{row['time_slot']:<18} | {row['room']:<8} | {row['exam_code']:<7} | "
            f"Lecturer: {row['lecturer']:<12} | Students: {row['student_count']}"
        )


def run_scenario(
    name: str,
    exams: list[Exam],
    rooms: list[Room],
    time_slots: list[str],
    use_ac3: bool = True,
    verbose: bool = False,
) -> None:
    print(f"\n{'='*70}")
    print(f"Scenario: {name}  |  AC-3: {use_ac3}  |  Verbose: {verbose}")
    print(f"{'='*70}")

    agent = ExamTimetablingAgent(exams, rooms, time_slots, use_ac3=use_ac3, debug=verbose)
    agent.reset_counters()
    t0 = time.perf_counter()
    assignment = agent.backtracking_search()
    elapsed = time.perf_counter() - t0

    print(f"Time: {elapsed:.6f}s  |  Nodes: {agent.nodes_explored}  |  "
          f"Backtracks: {agent.backtracks}  |  AC-3 pruned: {agent.ac3_pruned}")

    if verbose and agent.trace:
        print("\nSearch trace (first 200 lines):")
        for line in agent.trace[:200]:
            print(f"  {line}")

    if assignment is None:
        print("No valid timetable found.")
        return

    soft = score_assignment(assignment, agent.exam_map, time_slots)
    issues = agent.validate_solution(assignment)
    print_timetable(assignment, agent.exam_map, time_slots)
    print(f"\nExams scheduled : {len(assignment)}")
    print(f"Soft score      : {soft}  (lower = better)")
    print(f"Validation      : {'OK' if not issues else str(len(issues)) + ' issue(s)'}")
    if issues:
        for issue in issues:
            print(f"  ⚠ {issue}")

    out_dir = Path(__file__).parent / "output"
    out_dir.mkdir(exist_ok=True)
    rows = build_rows(assignment, agent.exam_map, time_slots)
    export_to_csv(rows, out_dir / f"timetable_{name}.csv")
    export_to_pdf(rows, out_dir / f"timetable_{name}.pdf")
    export_to_json(
        assignment, agent.exam_map, time_slots, soft,
        {"nodes": agent.nodes_explored, "backtracks": agent.backtracks,
         "ac3_pruned": agent.ac3_pruned, "time_s": elapsed},
        out_dir / f"timetable_{name}.json",
    )
    print(f"Exports → output/timetable_{name}.{{csv,pdf,json}}")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Exam Timetabling Agent")
    parser.add_argument("--scenario", choices=["default", "capacity", "students", "benchmark", "all"],
                        default="default")
    parser.add_argument("--csv-dir",  type=Path, help="Directory with exams.csv, rooms.csv, slots.csv")
    parser.add_argument("--no-ac3",   action="store_true", help="Disable AC-3")
    parser.add_argument("--verbose",  action="store_true")
    args = parser.parse_args()

    use_ac3 = not args.no_ac3

    if args.csv_dir:
        exams      = load_exams_from_csv(args.csv_dir / "exams.csv")
        rooms      = load_rooms_from_csv(args.csv_dir / "rooms.csv")
        time_slots = load_slots_from_csv(args.csv_dir / "slots.csv")
        run_scenario("csv_import", exams, rooms, time_slots, use_ac3=use_ac3, verbose=args.verbose)

    elif args.scenario == "benchmark":
        results = []
        for n in [10, 20, 30]:
            e, r, s = generate_large_dataset(n_exams=n, n_rooms=6, n_slots=10)
            results.append(run_benchmark(f"synthetic_{n}_exams_ac3",    e, r, s, use_ac3=True))
            results.append(run_benchmark(f"synthetic_{n}_exams_no_ac3", e, r, s, use_ac3=False))
        print_benchmark_table(results)

    elif args.scenario in ("default", "all"):
        exams, rooms, slots = build_sample_data()
        run_scenario("default", exams, rooms, slots, use_ac3=use_ac3, verbose=args.verbose)
        if args.scenario == "all":
            # capacity-constrained
            tight_rooms = [Room("Hall-A", 4), Room("Hall-B", 4), Room("Room-C", 2)]
            run_scenario("capacity", exams, tight_rooms, slots, use_ac3=use_ac3)
            # student-conflict heavy
            clash_exams = [
                Exam("A1", frozenset({"S1","S2","S3"}), "L1"),
                Exam("A2", frozenset({"S1","S2","S4"}), "L2"),
                Exam("A3", frozenset({"S1","S3","S4"}), "L3"),
                Exam("A4", frozenset({"S2","S3","S4"}), "L1"),
                Exam("A5", frozenset({"S5","S6"}),       "L4"),
            ]
            clash_rooms = [Room("Hall-A", 3), Room("Hall-B", 3)]
            run_scenario("students", clash_exams, clash_rooms, ["T1","T2","T3"], use_ac3=use_ac3)
