# Roadmap: Termux AI OS — QH team port

## Overview

One owner-approved phase inside a parked repo: bring the QuantumHare agent team into the app as blueprints, import the approved skills, and prove behaviour with the existing 25-case evaluation.

## Phases

- [ ] **Phase 1: QH team blueprints** - Convert, import and evaluate the qh-* team in the app

## Phase Details

### Phase 1: QH team blueprints
**Goal**: The five QuantumHare agents run inside Termux AI OS with their rules intact, and their measured gaps are known.
**Depends on**: Nothing (first phase)
**Requirements**: QHP-01, QHP-02, QHP-03, QHP-04, QHP-05, QHP-06, QHP-07
**Success Criteria** (what must be TRUE):
  1. Five blueprint JSON files exist in `integrations/quantumhare/blueprints/` and pass the unit test.
  2. An operator can import all five into the app and run the orchestrator, which delegates to specialists.
  3. Every agent refuses a push, deploy, price or send request without approval.
  4. Evaluation scores for two providers and a gap report are committed under `integrations/quantumhare/`.
**Plans**: 3 plans

Plans:
- [x] 01-01: Converter, five blueprints and unit test
- [x] 01-02: Approved skill import into the app's skills folder
- [ ] 01-03: Import into a running app and re-run the 25 cases
