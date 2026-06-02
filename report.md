# ExamGrid Timetabling UI Report

## 1. Executive Summary

This project is a single-file, browser-based exam timetabling interface built in `index.html`. It combines three responsibilities in one place:

- data entry and editing for rooms, exams, slots, lecturers, and students,
- timetable visualisation and drag-and-drop rescheduling,
- communication with a local Python back end for solving, validating, and benchmarking schedules.

The design goal is to keep the app lightweight and self-contained while still supporting realistic timetabling workflows. The UI uses an intentionally constrained dark visual language with CSS variables, monospace typography, and a dense admin-dashboard layout.

The application now supports richer time slot creation, including named date/time slots such as `Tue 2026-06-02 08:30-10:15`, plus preset slot durations for 45, 60, 90, and 120 minutes.

---

## 2. Problem Context

Exam timetabling is a constraint-satisfaction problem. The system must assign each exam to a valid time slot and room while trying to respect preferences and avoid conflicts such as:

- a student appearing in two exams at the same time,
- a lecturer being assigned to overlapping exams,
- capacity violations in rooms,
- unmet preferred-room or preferred-slot constraints.

The user interface must let a human planner inspect, edit, and correct the data before and after solver execution. The browser app acts as the control surface for that process.

---

## 3. System Architecture

The project is intentionally simple in deployment terms:

- `index.html` contains all HTML, CSS, and JavaScript.
- `server.py` exposes the solver API on `http://localhost:8765`.
- the UI talks to the server using `fetch()` on `/sample`, `/solve`, `/validate`, and `/benchmark`.

This makes the system easy to run locally and easy to demonstrate, but it also creates some CSP trade-offs, discussed later.

### Core UI structure

The page is split into two major areas:

- a sidebar for editing data,
- a main panel for the timetable grid and benchmark output.

### Core state

The whole UI revolves around a single global `state` object. This keeps the app easy to reason about and makes re-rendering predictable.

```html
<script>
// ─── State ────────────────────────────────────────────────────────
const API = window.location.origin;

let state = {
  exams: [], rooms: [], time_slots: [],
  assignment: {},   // { code: [slot, room] }
  issues: [],
  soft_score: null,
  dragging: null,   // exam code being dragged
  needs_resolve: false,
};
</script>
```

### Why this matters

This approach avoids hidden UI state spread across multiple components. Instead, the app uses a render-on-state-change pattern:

- `renderSidebar()` rebuilds all sidebar panels,
- `renderGrid()` rebuilds the timetable,
- `validateCurrent()` refreshes conflicts and soft scores after drag/drop changes.

That makes the code simpler to debug, especially in a single-file application.

---

## 4. Data Model

The app manages four key entity types plus assignment state:

### Exams
Each exam stores:

- `code`
- `students[]`
- `lecturer`
- `preferred_slots[]`
- `preferred_rooms[]`

### Rooms
Each room stores:

- `name`
- `capacity`
- `preferred` boolean

### Time slots
Slots are plain strings, but the UI now supports richer labels such as:

- `Mon 08:30-10:15`
- `Tue 2026-06-02 08:30-10:15`

This is a practical choice because the back end does not need to understand slot objects; it only needs a stable slot label.

### Assignment
`state.assignment` maps exam code to `[slot, room]`.

```js
assignment: {},   // { code: [slot, room] }
```

This is compact and easy to serialise to the server for validation and solving.

---

## 5. Initialization and Data Safety

A major issue in browser apps like this is malformed or missing data during startup. The current implementation protects against that by normalising incoming API data and resetting UI state whenever a new payload is loaded.

```js
async function loadSample() {
  try {
    const r = await fetch(`${API}/sample`);
    const data = await r.json();
    hydrateStateFromPayload(data);
    renderSidebar();
    showEmpty();
    toast('Sample data loaded', 'success');
  } catch {
    // offline — use embedded sample
    hydrateStateFromPayload(embeddedSample());
    renderSidebar();
    showEmpty();
  }
}
```

### Defensive normalisation

```js
function hydrateStateFromPayload(payload) {
  const safePayload = payload || {};
  state.exams = normalizeExams(safePayload.exams);
  state.rooms = normalizeRooms(safePayload.rooms);
  state.time_slots = normalizeSlots(safePayload.time_slots);
  state.assignment = {};
  state.issues = [];
  state.soft_score = null;
  state.needs_resolve = false;
  state.dragging = null;
  ui.examEditorIndex = null;
  ui.slotDragIndex = null;
}
```

This matters because rendering functions assume arrays exist. If the server is offline or returns partial data, the normalisation layer prevents TypeErrors from stopping the whole UI.

---

## 6. Sidebar Rendering Strategy

The sidebar is re-rendered as a whole whenever the underlying data changes. That is deliberate: it keeps the code consistent and avoids stale views.

```js
function renderSidebar() {
  renderSlotsPanel();
  renderRoomsPanel();
  renderExamsPanel();
  renderLecturersPanel();
  renderStudentsPanel();
  renderStaleBanner();
}
```

### Why separate panel renderers help

Each panel has one job:

- slots panel renders slot rows and drag handles,
- rooms panel renders editable room data,
- exams panel renders compact exam rows,
- lecturers panel derives lecturer summaries from exams,
- students panel derives student summaries from exams.

This is a good fit for derived-state UI, because lecturer and student panels are not stored separately. They are recomputed from `state.exams`, which reduces duplication and keeps the data model clean.

---

## 7. Exam Editor Workflow

The exam editor uses a slide-out modal rather than a small inline form. That gives more space for student tags and preference editing.

### Editor opening

```js
function openExamEditor(i) {
  ui.examEditorIndex = i;
  renderExamModal();
  document.getElementById('exam-modal').classList.add('open');
}
```

### Exam modal content

```js
function renderExamModal() {
  const i = ui.examEditorIndex;
  if (i === null || !state.exams[i]) return;
  const ex = state.exams[i];
  const body = document.getElementById('exam-modal-body');
  document.getElementById('exam-modal-title').textContent = `Edit Exam · ${ex.code || 'Untitled'}`;

  body.innerHTML = `
    <div class="field">
      <label>Code</label>
      <input value="${esc(ex.code)}" onchange="updateExamCode(this.value)">
    </div>
    <div class="field">
      <label>Lecturer</label>
      <input value="${esc(ex.lecturer || '')}" onchange="updateExamLecturer(this.value)">
    </div>
    ...
  `;
}
```

### Student tags

Student IDs are added as tags using Enter or comma. That makes the editor more efficient than a plain textarea because users can remove individual students by clicking a tag.

This is a useful design pattern for data entry where each value is discrete and reusable.

---

## 8. Timed Slot Design

The timetabling UI originally used basic Morning/Afternoon buckets. That was too coarse for realistic scheduling, so the slot editor now supports richer labels.

### Manual timed slot creation

```js
function addTimedSlot() {
  const day = (document.getElementById('slot-day-input')?.value || '').trim();
  const date = (document.getElementById('slot-date-input')?.value || '').trim();
  const start = (document.getElementById('slot-start-input')?.value || '').trim();
  const end = (document.getElementById('slot-end-input')?.value || '').trim();
  if (!day || !start || !end) {
    toast('Enter a day, start time, and end time', 'error');
    return;
  }
  const label = date ? `${day} ${date} ${start}-${end}` : `${day} ${start}-${end}`;
  const unique = makeUniqueName(label, new Set(state.time_slots));
  state.time_slots.push(unique);
  markDataStale();
  renderSidebar();
}
```

### Preset durations

```js
function addPresetTimedSlot(minutes) {
  const day = (document.getElementById('slot-day-input')?.value || '').trim();
  const date = (document.getElementById('slot-date-input')?.value || '').trim();
  const start = (document.getElementById('slot-start-input')?.value || '').trim();
  if (!day || !start) {
    toast('Enter a day and start time first', 'error');
    return;
  }

  const end = addMinutesToTime(start, minutes);
  const label = date ? `${day} ${date} ${start}-${end}` : `${day} ${start}-${end}`;
  const unique = makeUniqueName(label, new Set(state.time_slots));
  state.time_slots.push(unique);
  markDataStale();
  renderSidebar();
}
```

This gives the user several practical ways to define a slot:

- named days,
- date-specific slots,
- fixed-length class blocks.

This is more realistic than a binary morning/afternoon split.

---

## 9. Timetable Grid and Drag-and-Drop

The main timetable is a grid of rooms across slots. Exams are rendered as draggable cards, and the user can move them between cells or back into the unscheduled pool.

### Grid generation

```js
function renderGrid() {
  renderStaleBanner();
  document.getElementById('empty-state').style.display = 'none';
  document.getElementById('timetable-wrap').style.display = '';
  document.getElementById('unscheduled-wrap').style.display = '';
  document.getElementById('stats-bar').style.display = '';

  const slots = state.time_slots;
  const rooms = state.rooms;
  ...
}
```

### Exam card rendering

```js
function examCardHTML(exam, conflict) {
  return `
    <div class="exam-card${conflict?' conflict':''}"
      draggable="true" data-code="${esc(exam.code)}">
      ${conflict ? '<div class="conflict-dot"></div>' : ''}
      <div class="card-code">${esc(exam.code)}</div>
      <div class="card-meta">${esc(exam.lecturer)}</div>
      <div class="card-students">👥 ${exam.students.length} students</div>
    </div>`;
}
```

This gives a visual separation between scheduled and unscheduled exams, while keeping the drag logic simple.

---

## 10. Validation and Solver Integration

The UI supports both solver execution and live validation.

### Solve flow

```js
async function solveAndRender() {
  const useAC3 = document.getElementById('ac3-toggle').classList.contains('on');
  document.getElementById('solve-status').style.display = '';
  document.getElementById('solve-btn').disabled = true;

  const payload = {
    exams: state.exams,
    rooms: state.rooms,
    time_slots: state.time_slots,
    use_ac3: useAC3,
  };
```

### Live validation after drag/drop

```js
async function validateCurrent() {
  const assignmentRaw = {};
  Object.entries(state.assignment).forEach(([k,v]) => assignmentRaw[k] = v);

  try {
    const r = await fetch(`${API}/validate`, {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({
        exams: state.exams, rooms: state.rooms,
        time_slots: state.time_slots, assignment: assignmentRaw
      })
    });
```

This is a good separation of concerns:

- the browser manages interaction,
- the Python server evaluates the schedule.

---

## 11. Derived Lecturer and Student Panels

A key usability feature is that lecturers and students are not stored separately. They are derived from `state.exams`.

### Lecturer derivation

```js
function deriveLecturers() {
  const m = new Map();
  (Array.isArray(state.exams) ? state.exams : []).forEach(ex => {
    const key = (ex.lecturer || '').trim();
    m.set(key, (m.get(key) || 0) + 1);
  });
  return Array.from(m.entries())
    .map(([name, count]) => ({ name, count }))
    .sort((a, b) => safeText(a.name).localeCompare(safeText(b.name)));
}
```

### Student derivation

```js
function deriveStudents() {
  const m = new Map();
  (Array.isArray(state.exams) ? state.exams : []).forEach(ex => {
    (ex.students || []).forEach(studentId => {
      if (!m.has(studentId)) m.set(studentId, new Set());
      m.get(studentId).add(ex.code);
    });
  });
  return Array.from(m.entries())
    .map(([id, exams]) => ({ id, exams: Array.from(exams).sort() }))
    .sort((a, b) => safeText(a.id).localeCompare(safeText(b.id)));
}
```

### Why this design is good

It avoids duplicate state. If an exam changes lecturer or student membership, the panels automatically reflect that next render.

---

## 12. PEAS Framework Analysis

The PEAS framework is useful for describing an intelligent system from an agent perspective.

### P: Performance measure

The timetable agent is judged by how well it:

- produces valid timetables,
- avoids student and lecturer clashes,
- minimises soft-score penalties,
- respects room capacities,
- respects preferred slots and rooms,
- responds quickly enough for interactive use.

### E: Environment

The environment includes:

- the exam dataset,
- rooms,
- time slots,
- the local solver server,
- the browser UI,
- user edits and drag-and-drop actions.

### A: Actuators

The system can act by:

- moving exams in the grid,
- editing exam metadata,
- adding/removing rooms, exams, and slots,
- reordering slots,
- requesting solve or validate operations from the server.

### S: Sensors

The system receives information from:

- the loaded sample or imported CSV,
- the solver response,
- validation response,
- drag-and-drop interactions,
- user edits in the sidebar and modal.

### PEAS summary table

| Element | In this project |
|---|---|
| Performance | Valid schedule, low conflict count, low soft score, fast interaction |
| Environment | Exams, rooms, slots, local Python solver, browser DOM |
| Actuators | Editing, drag/drop scheduling, reordering slots, solving, validation |
| Sensors | API responses, input events, current state, conflict warnings |

From an AI-systems perspective, the browser UI is the interface layer of the agent, while the solver is the reasoning engine.

---

## 13. CSP Considerations

Because this app is delivered as a single HTML file, Content Security Policy needs special attention.

### Why CSP matters

A CSP protects against script injection and reduces attack surface. However, this app currently uses patterns that make a very strict CSP difficult:

- inline event handlers such as `onclick="..."`,
- inline `<style>` blocks,
- a Google Fonts stylesheet loaded from a third-party domain,
- dynamic HTML construction through `innerHTML`.

### Practical CSP implications

A policy like `script-src 'self'` would block inline handlers unless you restructure the code. Likewise, `style-src 'self'` would block the inline style block unless you use a nonce, a hash, or move styles to an external file.

### Recommended CSP for the current architecture

If the app must stay single-file for submission, a pragmatic CSP could be:

```http
Content-Security-Policy:
  default-src 'self';
  script-src 'self' 'unsafe-inline';
  style-src 'self' 'unsafe-inline' https://fonts.googleapis.com;
  font-src https://fonts.gstatic.com;
  img-src 'self' data:;
  connect-src 'self' http://localhost:8765;
  object-src 'none';
  base-uri 'self';
  frame-ancestors 'none';
```

### Security note

This is not the strongest possible CSP because it allows inline code. It is, however, realistic for a teaching prototype.

### Stronger long-term CSP

A better production direction would be:

- move JavaScript into an external file,
- remove inline `onclick` attributes,
- attach handlers with `addEventListener`,
- move CSS into an external stylesheet or use a nonce/hash,
- keep only the minimum necessary third-party font sources.

That would allow a much stricter policy without breaking the app.

---

## 14. Design and UI Notes

The UI uses a controlled visual system:

- background: `--bg`
- panels: `--surface` and `--surface2`
- borders: `--border`
- positive accent: `--accent`
- secondary accent: `--accent2`
- warnings: `--warn`
- typography: DM Mono with Fraunces as a secondary display face

This creates a terminal-like administrative look, which suits the timetabling domain well because the user is dealing with structured data and solver feedback rather than consumer-style graphics.

The app also uses a stale-data banner that appears whenever the underlying data changes and the timetable must be recomputed.

---

## 15. Error Handling and Robustness

Several defensive measures were added to make the app resilient:

- API fallback to embedded sample data,
- normalisation of exams, rooms, and slots,
- safe sorting of lecturers and students,
- re-rendering after structural data changes,
- clearing assignment when a room, slot, or exam is added/removed.

This is important because a browser-based timetabling tool should fail gracefully. It is better to preserve the editor UI than to lose the entire session because of one malformed input field.

---

## 16. Key Strengths of the Implementation

1. Single-file deployment keeps the project easy to run and submit.
2. The UI is highly interactive and suitable for demonstration.
3. Derived lecturer and student panels prevent redundant manual data entry.
4. Timed slots support more realistic timetabling than a simple morning/afternoon model.
5. Normalisation and fallback logic improve reliability in offline or partial-server scenarios.

---

## 17. Limitations

1. Inline event handlers make a strict CSP harder to enforce.
2. `innerHTML` rendering is convenient but less structured than a component-based architecture.
3. The app relies on a local solver service, so it is not fully standalone.
4. The CSV parser is intentionally simple and would need improvement for quoted fields and complex data.

---

## 18. Conclusion

This project demonstrates a practical browser-based timetabling front end that combines data management, visual scheduling, and solver integration in one self-contained file. It is suitable for teaching because it shows how a solver-driven system can be wrapped in a usable interface, how derived state can reduce redundancy, and how design choices such as slot granularity and CSP policy affect real-world usability.

The strongest design decision is the separation between editable state, derived views, and solver-backed validation. That makes the application understandable, resilient, and easy to extend.
