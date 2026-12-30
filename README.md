# AI List Assist — marketplace listing workflow

AI List Assist is Jennifer McKinley's applied AI engineering project for product intake, valuation, listing drafts, and marketplace integration. It is an active build; the repository contains routes that can publish listings, but a live end-to-end publishing flow is not established here.

AI List Assist is under active development. This GitHub repository was created in January 2026.

> **Current state:** The checked-in entry point is `app_enhanced.py`, a Flask application with Jinja templates and SQLite persistence. FastAPI, Pydantic/SQLModel, PostgreSQL, and React/Next.js are migration goals, not the current runnable stack.

## Current local verification

From a fresh, disposable clone with Python 3.12+, install the checked-in dependencies and run the offline smoke tests:

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pytest tests/test_smoke.py -q
```

The smoke tests set sentinel environment values, initialize local SQLite files, and remove `listings.db`, `valuations.db`, and `consignment.db` in their teardown. Run them only in a disposable checkout without valuable files under those names or a local `.env`. They cover application import, `/health`, and API authentication checks (unauthenticated and invalid-key requests return HTTP 401); they do not verify image analysis, external APIs, OAuth, or publishing. See [SETUP_GUIDE.md](SETUP_GUIDE.md) for the current entry point and its limits.

## Core workflow

```
Product intake → Vision/Gemini analysis → structured item data
→ valuation/profitability → category/aspect mapping
→ listing synthesis → human review → eBay workflow
```

## Product design: AI List Assist user flow (v2.4)

The design spec for AI List Assist's target experience covers three personas — Bulk Reseller, Consumer, and Admin — across 24 steps, with AI touch-points mapped per persona and a human-in-the-loop review queue before anything publishes.

<a href="https://www.figma.com/design/mUfNF7KApp6SRXZBcPpSka/AI-List-Assist-Android-Med?node-id=1-3"><img src="docs/images/ai-list-assist-user-flow.svg" width="100%" alt="AI List Assist user flow v2.4: Bulk Reseller, Consumer, and Admin personas; Human Review Gate routing confidence below 0.85 to the human review queue; steps labeled Implemented or Designed"></a>

*Click the image to open and zoom the full design in Figma — small card text is legible there.*

*AI List Assist user flow (v2.4), linked to the Figma design. Steps are labeled **Implemented** or **Designed** in the diagram and the table below. The 0.85 gate means confidence below 0.85 routes to the Human Review Queue and blocks listing action; confidence at or above 0.85 continues drafting for review — passing the gate does not grant approval, and publishing is off by default.*

[View the design spec in Figma](https://www.figma.com/design/mUfNF7KApp6SRXZBcPpSka/AI-List-Assist-Android-Med?node-id=1-3)

> This is a design specification, not a description of shipped functionality. The table below separates what is implemented today from what is designed.

> **Update (PR #259, merged):** vision confidence is now evidence-calibrated (`calibrate_detection_confidence` — API score, brand/model, text, bounding-box and category evidence; floor 0.35, cap 0.95) instead of hardcoded values. The live human-review gate still keys off valuation confidence (eBay comparable count), so below-0.85 routing is unchanged; calibrated vision confidence supports ranking/logging and a future combined gate.

### Implemented vs designed

| Capability | Status |
|---|---|
| Still-image intake and structured item extraction | Implemented |
| Evidence-based confidence scoring with a 0.85 review gate | Implemented |
| Human-in-the-loop review queue for low-confidence items | Implemented (in-process; no persistence/UI yet) |
| Eval traces and confidence logging | Implemented |
| Image prompt-injection guardrail | Implemented (pattern-based) |
| Publishing disabled by default; persisted approval required | Implemented |
| Bulk import (CSV manifest / ZIP photos, 50–500+ items/session) | Designed |
| AI batch processing at ~40 items/min | Designed |
| Category mapping suggestions | Designed (taxonomy mapping exists; suggestion UX designed) |
| Pricing from 90-day sold comparables with margin floor | Designed |
| Schedule & publish | Designed |
| Performance dashboard | Designed |
| Admin persona (model config, listing moderation) | Designed |
| Consumer persona flow | Designed |

### Why the review queue is the centerpiece

Model output is treated as a candidate, not a decision. Items below the confidence threshold route to a human before any listing action, and publishing stays disabled unless explicitly enabled with a persisted approval. The design extends that same boundary to bulk workflows: automation proposes, a human approves, then the system publishes.

## Current engineering focus

- Multimodal image/OCR analysis and structured extraction
- Valuation, market intelligence, and profitability decision support
- eBay taxonomy, Inventory/Offer, OAuth, and listing workflows
- Typed validation around probabilistic AI output
- Regression and edge-case testing
- Performance optimization, including recent valuation-stat query batching/caching
- Human-in-the-loop approval boundaries
- Security and secrets hygiene

## Target architecture

| Layer | Direction |
|---|---|
| Backend | FastAPI |
| Contracts / ORM | Pydantic + SQLModel |
| Database | PostgreSQL / managed Postgres |
| Frontend | React / Next.js + TailwindCSS |
| Async work | native async/await + Redis-backed jobs |
| AI | Gemini + Google Cloud Vision |
| Marketplace | eBay APIs |
| Dev environment | WSL2 / Linux |

## Migration roadmap

1. Stabilize legacy workflow and regression coverage.
2. Move Flask routes to FastAPI routers.
3. Convert legacy persistence/models to Pydantic + SQLModel/PostgreSQL.
4. Replace Jinja/vanilla UI with React/Next.js.
5. Move external I/O to native async and expensive work to Redis-backed workers.
6. Add reusable AI evaluation datasets, model/prompt comparisons, regression suites, confidence thresholds, and measurable workflow-quality signals.

## Reliability / evaluation

The project is being developed as an applied AI reliability lab: model output is treated as a candidate, then validated, enriched, transformed, and gated by deterministic application logic. The goal is reproducible, measurable AI behavior rather than prompt-only demos.

## Security boundary

The application reads integration configuration from its environment and contains routes with consequential marketplace actions. Authentication, request validation, and publishing safeguards need a separate security review before any deployment or credential-based test. The offline smoke tests do not establish production readiness.

## Local session-authenticated draft review

The local UI uses Flask's signed-cookie session (not server-side session storage); the API bearer key remains for server-to-server requests. Configure `LOCAL_UI_PASSWORD` with a strong value and visit `/login` before using the dashboard. For an explicitly localhost-only HTTP setup, use `LOCAL_HTTP_DEV=1`; otherwise the session cookie requires HTTPS. Browser requests use a CSRF token and never receive `API_KEY`.

Publishing is **disabled by default** (`ENABLE_EBAY_PUBLISHING=0`). An approved status must be persisted on a validated listing draft before the publishing endpoint can proceed when explicitly enabled. The legacy valuation-to-publish shortcut returns HTTP 410. These safeguards do not establish production readiness or complete the eBay OAuth callback.

Do not configure real marketplace credentials for local fixture tests. The UI does not yet expose a complete draft approval interface; the authenticated server endpoint is `POST /api/listing/<listing_id>/approve`.

## Related JenR8ed work

- [jenr8ed-deploy-kit](https://github.com/JenR8ed/jenr8ed-deploy-kit) — deployment/governance layer
- [Engineering portfolio](https://jenr8edai.com/) — primary public destination

**Jennifer McKinley / JenR8ed — AI Engineer · SDET Architect · Agentic Systems Builder**
