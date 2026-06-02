# ExamGrid Timetabling — AI Capstone Project

**Files:** `index.html`, `server.py`, `timetable.py`

---

## Summary

This is my capstone project for an AI class: a single-file exam timetabling tool that combines a local constraint solver with an interactive browser UI. The interface (in `index.html`) lets me create and edit exams, rooms and time slots, run a local Python solver to get an assignment, and make manual adjustments using drag-and-drop. I built it to explore how constraint-solving techniques can be used in a human-in-the-loop workflow.

Key features I added: richer timed slots (date + start/end), preset durations (45/60/90/120 minutes), derived lecturer and student views, a modal exam editor with student tags, and a stale-data banner that reminds me to re-run the solver after structural edits.

---

## 1. Motivation

I wanted a compact, shareable tool to experiment with exam timetabling as part of my AI capstone. Keeping the UI in a single file meant I could focus on modelling and interaction without a build step. My goal was to make it easy to prepare problem instances for the solver, inspect the results, and correct problems manually.

---

## 2. Goals

- Fast data entry and editing for exams, rooms and slots.
- Integrate a Python CSP solver for automated scheduling and validation.
- Improve usability: derived lecturer/student lists, drag-and-drop rescheduling, and visible stale-data signalling when the instance changes.
- Keep the project portable and easy to run locally.

---

## 3. Implementation notes

### Architecture

The UI and client logic are in `index.html`. A small Python service (`server.py`) exposes endpoints used by the UI: `/sample`, `/solve`, `/validate`, and `/benchmark`. The UI sends the current state as JSON to the solver and consumes the assignment and diagnostics it returns.

### State model

I kept a single global `state` object for simplicity. It contains arrays for `exams`, `rooms`, and `time_slots`, plus `assignment`, `issues`, and UI fields used by the editor. This made it straightforward to re-render the sidebar and grid after edits.

```js
let state = {
  exams: [], rooms: [], time_slots: [],
  assignment: {}, issues: [], soft_score: null,
  dragging: null, needs_resolve: false,
};
```

### Data safety

To avoid errors when the server is offline or returns unexpected payloads, the UI normalises incoming data using functions like `hydrateStateFromPayload`, `normalizeExams`, `normalizeRooms`, and `normalizeSlots`. That made the UI resilient and allowed me to work with sample data while developing.

### Rendering and interaction

The sidebar is built from small panel renderers for slots, rooms, exams, lecturers and students. Lecturers and students are derived from the exam list rather than stored separately. I added a modal editor for exams (student tags, lecturer, preferences) and HTML5 drag-and-drop for reordering slots and moving exams into cells.

### Timed slots

Slots are flexible labels that can include a date and start/end times. The UI supports manual labels and preset buttons that compute an end time from a chosen start time.

---

## 4. What I implemented

- Full create/edit/delete for exams and rooms, with capacity and preferred-room flags.
- Modal exam editor supporting student tag input and preferred slots/rooms.
- Derived lecturer and student panels, computed from exams.
- Drag-to-reorder slots and drag-and-drop exam placement.
- Timed-slot creation with date and preset durations (45/60/90/120 minutes).
- Stale-data banner after structural changes; solver/validate/benchmark support maintained.

---

## 5. CSP (Constraint Satisfaction Problem) notes

The scheduling engine solves a Constraint Satisfaction Problem: assign each exam to a time slot and a room while satisfying hard constraints (no student overlaps, room capacity) and optimising soft constraints (preferred rooms/slots). The UI prepares the CSP instance (exams, rooms, slots, preferences) and displays the solver's assignment and soft-score so I can decide where manual edits are needed.

Key modelling choices I explored:

- Treating time slots as labeled objects with ordering preserved.
- Clearing the current assignment when structural data changes so the solver always works on a valid instance.
- Representing student conflicts explicitly so validation can highlight them in the grid.

---


## 6. Conclusion

This project was my hands-on exploration of applying CSP techniques to a real-world scheduling task in an interactive setting. The UI and solver complement each other: the solver proposes assignments and I use the interface to refine and validate results. The features I added (timed slots, student/lecturer views, modal editing) made the workflow practical for small-to-medium timetabling experiments.

