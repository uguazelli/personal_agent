# Spec NNN: <Feature Title>

- **Status:** `draft` | `approved` | `implemented`
- **Date:** YYYY-MM-DD
- **Skill Impact:** `none` | `update skills/agent-project-standard/SKILL.md (<what changed>)`

## 1. Context & Problem
Why are we doing this? What pain point or learning goal does it address?

## 2. Goals
- Concrete outcome 1
- Concrete outcome 2

## 3. Non-Goals
- What this spec explicitly will **not** do

## 4. Proposed Design
Describe modules, data/state schemas, API contracts, folder layout changes, or diagrams.

## 5. Acceptance Criteria
- [ ] Verifiable criterion 1
- [ ] Verifiable criterion 2

## 6. Verification Plan
Exact Docker Compose commands and manual checks:
```bash
docker compose run --rm app ruff check src tests
docker compose run --rm app pytest -v
```

## 7. Skill Evolution Checklist
- [ ] Reviewed whether this change alters the reusable standard in `skills/agent-project-standard/SKILL.md`
- [ ] Updated `AGENTS.md` repository map if folders or rules changed
