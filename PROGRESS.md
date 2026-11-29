# ClaimProof — build progress

## Milestones
- [x] 1. Skeleton (compose + FastAPI + React on :3000, `/api/system/status`)

## Decisions
- Compose reads optional keys via `environment: KEY: ${KEY:-}` (works on any Compose v2, starts with no `.env`).
- No live API keys during the build: Sarvam / LLM paths are tested with mocked HTTP only.
