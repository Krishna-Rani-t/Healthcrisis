# MedSupply AI: Preventing Essential Medicine Stockouts Before They Happen

> A context-aware supply assistant for healthcare networks. It predicts which medicines will run out and
> when, finds stock that will expire unused elsewhere, proposes safe transfers between facilities, plans
> purchases, and tells each user **what they personally should do next**.

**Live demo (Google Cloud Run):** `https://<your-service>.run.app` *(replace after running `bash deploy.sh`)*

[![Open in Cloud Shell](https://gstatic.com/cloudssh/images/open-btn.svg)](https://shell.cloud.google.com/cloudshell/editor?cloudshell_git_repo=https://github.com/Krishna-Rani-t/The-Last-Mile-Healthcare-Crisis)

---

## 1. Chosen vertical

**Healthcare supply chain: "The Last-Mile Healthcare Crisis: Preventing Essential Medicine Stockouts
Before They Happen."**

Patients go without essential medicines even when the medicine exists in the network: it sits unused, or
expires, at a facility a few hours away. MedSupply AI makes that stock visible, predicts shortages early and
turns the data into concrete, authorised actions.

### Personas the assistant is designed around

| Persona | What they need from the assistant |
|---|---|
| **Facility pharmacist** (e.g. Facility A) | "Will *my* shelves run out? What is coming in, what must I send out, which batch do I dispense first?" |
| **Network supply coordinator** (district level) | "Which transfers should I approve now? Which shortages can no facility cover?" |
| **Procurement officer** | "What must be ordered today, what can wait, and what can a transfer cover instead of a purchase?" |

The user picks their role and facility in the **Supply assistant** panel. The assistant briefs them
immediately and scopes every answer to that context.

---

## 2. Approach and logic

The system is a **deterministic decision pipeline** with a **context-aware assistant** on top. The numbers are
reproducible and unit-tested; the assistant turns them into prioritised, person-specific actions and
plain-language explanations (optionally via Google Gemini).

```
consumption history ─► 1 Forecast demand ─► 2 Simulate expiry (FEFO) ─► 3 Match surplus → shortage
                                                                               │
              6 Context-aware assistant ◄── 5 KPIs + explanations ◄── 4 Net-aware procurement
```

### Decision logic, stage by stage

| # | Stage (challenge feature) | Logic |
|---|---|---|
| 1 | **Predictive stockout intelligence** | **Holt damped-trend exponential smoothing** per facility × medicine. α and β are chosen by grid search to minimise one-step-ahead error; the backtest **MAPE** lowers the confidence score. `days of stock = on hand ÷ forecast/day`. Safety stock = max(forecast × safety days, 1.65 × σ × √lead time). **Risk bands:** *critical* if cover ≤ 65 % of lead time; *high* if below lead time; *watch* if inside the safety buffer; *surplus* if ≥ 1.25 × planning horizon |
| 2 | **Medicine expiry intelligence** | **First-expired-first-out (FEFO)** simulation, batch by batch: each batch is consumed only between the day earlier batches run out and its own expiry. Whatever remains is *unconsumable surplus* (avoidable waste, valued in $) |
| 3 | **Smart redistribution** | Shortages are handled most urgent first, weighted by medicine criticality. A transfer is proposed only if **all** checks pass: an open road corridor; cold chain at donor, route and recipient for refrigerated medicines; the donor keeps its own lead time + safety cover (units that would expire anyway may always leave); arrival before the recipient runs out; usable shelf life on arrival. Candidates are scored on rescued expiring units, urgency, criticality, distance and transit time |
| 4 | **Procurement planning** | An (s, S) reorder policy on the *net* position: on hand + inbound − outbound − doomed stock. If that is below the reorder point, order up to lead time + safety + a 7-day review cycle, rounded up to pack size. Urgency: *emergency* if net cover < lead time, *scheduled* if inside the safety buffer, otherwise *monitor* |
| 5 | **AI decision intelligence** | Every forecast, transfer and purchase order carries a headline, why, causal factors, recommended action, expected impact and a confidence score |
| 6 | **Context-aware assistant** | `next_best_actions(role, facility)` ranks concrete, ID-referenced actions (rules below). Free-text questions are routed by intent (stockout, expiry, transfer, procurement, summary, next actions) and scoped to the user's facility unless the question names another. With Gemini enabled, the model receives the same context and ranked actions as grounding |

### How user context changes the decision

| Role | Ranked actions (most urgent first) |
|---|---|
| Facility pharmacist | For each shortage at *their* facility: **confirm** an approved inbound transfer, **request approval** for a pending one, **escalate** a purchase order if no facility can help, or **ration and monitor** if nothing covers it. Then **prepare outbound dispatches**, then **dispense expiring batches first** (FEFO) |
| Network coordinator | **Approve** pending transfers by priority score (with cover gain and rescued units). **Escalate** shortages that no surplus can reach in time |
| Procurement officer | **Place** purchase orders by urgency and deadline. **Hold purchasing** where a transfer already closes the gap. **Budget check** across pending orders |

The same scenario therefore produces different, correct advice for each person. Facility A's pharmacist is told
to get approval for the Medicine X transfer arriving from Facility B. Facility B's pharmacist is told to pack
that same dispatch. The procurement officer is told not to buy Medicine X for A.

---

## 3. How the solution works

### Architecture

```mermaid
flowchart LR
  subgraph Browser["React 18 + TypeScript"]
    UI[Dashboard: KPIs · map · matrix · boards]
    AS[Supply assistant: role + facility]
  end
  subgraph CloudRun["Google Cloud Run: one container"]
    API[FastAPI + security middleware]
    subgraph Engine["Decision engine"]
      F[Forecast] --> E[FEFO expiry] --> R[Redistribution] --> P[Procurement]
    end
    CX[Context engine: next best actions]
    CP[Assistant service]
  end
  G[(Gemini on Vertex AI)]
  UI -- /api --> API --> Engine
  AS -- /api/copilot + context --> CP --> CX
  CP -- grounded prompt --> G
  CP -. offline fallback .-> RB[Rule-based answers]
```

FastAPI serves both the API and the built React app from one origin, so it deploys as a single Cloud Run
service with no CORS needed.

### User journey

1. **Choose a scenario.** *Classic 3-Facility Scenario* is the challenge's own example table (A/B/C × X/Y/Z);
   *Regional Health Network* has 6 facilities and 8 WHO essential medicines with cold-chain constraints.
2. **Get briefed.** The Supply assistant immediately lists the network coordinator's next best actions. Switch
   *I am a → Facility pharmacist* and *My facility → Facility A*, and it re-briefs for that person.
3. **Inspect.** Select any matrix cell (the red Medicine X / Facility A cell) to open the explanation: forecast,
   14-day depletion curve, model error, causal factors and the recommended action.
4. **Decide.** The **Smart redistribution** tab lists constraint-checked transfers. Choose **Why?**, edit the
   quantity (bounded by what is feasible), **Approve**, **Reject** or **Execute** (simulated dispatch that moves
   stock between batches). Every decision is audit-logged and kept stable across re-analysis.
5. **Stress-test.** The **What-if simulator** adds demand surges, supplier delays, safety buffers, expiry
   windows and road closures; the whole plan updates live.
6. **Act.** **Export plan (CSV)** gives authorised staff the transfer and purchase list.

### Matching the challenge example (section 4)

| Statement in the brief | MedSupply AI output (`example_3x3`) |
|---|---|
| Inventory A/B/C × X/Y/Z | Reproduced exactly (5/100/20, 80/10/15, 20/15/120) |
| Facility A may run out of Medicine X in four days | **Critical**: 3.6 days of stock vs a 7-day supplier lead time |
| Facility B has sufficient Medicine X | **Surplus**: 50 days of cover |
| Some of B's stock may expire before use | Batch BX-B01: **24 units** cannot be used before expiry in 18 days |
| Recommend redistribution, check constraints, generate a proposal | Transfer **B → A** of expiring units passes all 5 checks and waits for authorised approval |

### API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness, version, assistant backend |
| GET | `/api/presets` | Scenario catalogue |
| GET / POST | `/api/analysis` | Current analysis / re-run with what-if parameters |
| POST | `/api/reset?preset_id=` | Restore a scenario |
| POST | `/api/transfers/{TRF-id}/action` | `approve` · `reject` · `update_qty` · `execute` |
| POST | `/api/procurement/{PO-id}/action` | `approve` · `reject` |
| POST | `/api/copilot` | Ask the assistant: `{question, context: {role, facility_id}}` |
| GET | `/api/export/plan.csv` | Download the action plan |

---

## 4. Assumptions

* **Simulated data**, as the brief allows: 14 days of daily consumption history per facility × medicine,
  batch quantities and expiry dates, road distances and transit times, supplier lead times and unit costs.
* **No physical intervention.** *Execute* simulates dispatch by moving units between batches; a real deployment
  would call the logistics or ERP system.
* Medicines are dispensed **FEFO**. Shelf life on arrival = days to expiry − transit time, and the recipient must
  be able to use the transferred units at least one day before they expire.
* Cold-chain medicines can only be stored at, or routed through, cold-chain-capable facilities and corridors.
* Donor facilities never drop below their own lead time + safety cover, except for units that would expire anyway.
* A 95 % service level (z = 1.65), a 7-day review cycle and packs of 5 units are the procurement defaults; the
  safety buffer, delays and horizon can be changed in the simulator.
* **Single shared simulation state**, kept in memory: the Cloud Run service is capped at one instance so every
  user sees the same scenario. Production would persist state (e.g. Firestore) and use real identity in place
  of the shared approver key.
* Gemini is **optional**. Without it, the assistant answers from the same data with its deterministic rule engine.

---

## 5. Evaluation focus areas

| Area | What we did |
|---|---|
| **Problem statement alignment** | All five core features plus the exact section 4 example, verified by tests (`TestProblemStatementScenario`). Human-in-the-loop approvals for authorised personnel. Context-aware assistant for the personas who run medicine supply |
| **Code quality** | Layered backend (`core` / `engine` / `services` / `api`) with small single-purpose modules (each ≤ 330 lines) and pure, typed functions. Scenario data lives in validated JSON, not code. No lint suppressions, no coverage exclusions, no private-member access in tests. Strict typing on both sides (mypy `--strict`, TypeScript `strict` + `noUncheckedIndexedAccess`). Ruff with a complexity limit, ESLint strict and Prettier. Docstrings explain *why*. Named constants, no magic numbers |
| **Security** | Strict Pydantic validation (`extra="forbid"`, regex IDs, bounded ranges and list sizes); CSP, HSTS, X-Frame-Options, nosniff, Referrer- and Permissions-Policy; a per-client rate limiter (tighter for the AI endpoint); a 64 KB body cap; trusted hosts; an allow-listed CORS; an optional approver API key compared in constant time; prompt-injection-resistant grounded prompts; CSV formula-injection protection; generic 500s; a non-root container; keyless Vertex AI; `pip-audit` and `npm audit` clean; Dependabot |
| **Efficiency** | Full analysis in **~2 ms** (3 × 3) and **~6 ms** (6 × 8) using O(1) indexes. GZip, immutable asset caching, a **58 KB gzipped** main bundle, lazy-loaded views, debounced simulation, superseded requests aborted, memoised components, a reused Gemini client, a bounded prompt context and bounded in-memory logs |
| **Testing** | **176 backend tests (99 % branch coverage, CI gate ≥ 90 %)**: every forecasting, FEFO, constraint, procurement, persona and API path, plus security controls and concurrency. **31 frontend tests (≈ 96 % statements, 98 % lines)** with Testing Library, including keyboard flows and **axe-core** accessibility scans. GitHub Actions runs lint, types, tests, audits and a Docker smoke test |
| **Accessibility** | Targets WCAG 2.2 AA: skip link, landmarks, live-region announcements, a full keyboard path (WAI-ARIA tabs, focusable map nodes, matrix cell buttons), a modal dialog with focus trap and restore, labelled controls, text alternatives for charts, table captions and scopes, AA-contrast tokens, visible focus, and reduced-motion and forced-colours support. Enforced by `jsx-a11y` strict and axe-core |

---

## 6. Run it

### Locally

```bash
# Backend  → http://localhost:8000   (API docs at /docs)
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000

# Frontend → http://localhost:5173   (proxies /api to :8000)
cd frontend
npm ci && npm run dev
```

### Deploy to Google Cloud Run (free tier)

1. Click **Open in Cloud Shell** above (or `git clone` this repository in [Cloud Shell](https://shell.cloud.google.com)).
2. Select or create a project that has billing enabled (the free trial is enough): `gcloud config set project YOUR_PROJECT_ID`
3. Run:
   ```bash
   bash deploy.sh
   ```
   The script enables the needed APIs, grants the build role, builds the `Dockerfile` with Cloud Build,
   deploys to Cloud Run, runs a health check and prints the **Cloud Run URL**. Use `ENABLE_GEMINI=0 bash deploy.sh`
   to skip Vertex AI.

The `cloudbuild.yaml` file offers the same deployment as a Cloud Build pipeline.

### Quality checks

`make check` runs everything CI runs (or individually):

```bash
cd backend  && ruff check . && ruff format --check . && mypy app tests && pytest --cov=app
cd frontend && npm run lint && npm run typecheck && npm run format:check && npm run coverage && npm run build
```

---

## 7. Project structure

```
backend/app/
  core/          config · asgi helpers · middleware (headers, body limit, access log) · rate_limit · auth
  engine/
    forecasting.py     Holt damped-trend demand model + risk bands
    expiry.py          FEFO batch simulation
    redistribution.py  constrained surplus → shortage matching
    procurement.py     net-aware (s, S) purchase planning
    explanations.py    human-readable decision explanations
    reporting.py       KPIs, facility roll-ups, executive brief
    decisions.py       human-in-the-loop decision store + audit log
    inventory.py       simulated dispatch of executed transfers
    pipeline.py        thread-safe orchestrator
  services/      assistant (context → next best actions) · rule_engine · prompting · copilot (Gemini) · export
  api/           REST routes
  data/          scenario JSON files (validated on load)
  models.py      validated domain and request models
backend/tests/   176 pytest tests
frontend/src/
  components/    AppHeader · DashboardTabs · KPI strip · network map · matrix · proposal card · drawer · assistant · simulator
  hooks/         server state (abort + debounce) · focus trap
  lib/           formatting · drawer content · ids · assistant constants
  styles/        tokens/base · layout · dashboard · data display · panels · a11y
  __tests__/     Vitest + Testing Library + axe-core (31 tests)
Dockerfile · deploy.sh · cloudbuild.yaml · Makefile · .pre-commit-config.yaml · .github/workflows/ci.yml
```
