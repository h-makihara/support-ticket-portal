# Portal ports implementation plan

> **For agentic workers:** Use superpowers:executing-plans or superpowers:subagent-driven-development.

**Goal:** Isolate integrations without changing public behavior.
**Architecture:** Inject application ports and keep provider formats in adapters.
**Tech Stack:** Python 3.12, FastAPI, React 19, TypeScript
**Spec:** docs/superpowers/specs/2026-12-13-portal-ports-design.md

## Global Constraints
Keep HTTP schemas, permissions, cookie settings and existing default providers. No new dependencies.

## Review Focus
1. Membership service failure denies protected operations.
2. Replacing one provider cannot change another user's credentials.
3. Wiki version conflicts remain 409.
4. Filter before paginating and preserve partial history failures.
5. A missing visit mode must not produce a null write.

### Task 1: Authentication and membership
- [ ] Test login and membership failure using fakes in tests/test_identity.py. Run pytest and observe missing ports.
- [ ] Extract backend/application/identity.py, backend/presentation/api/auth.py and Redmine adapters. Inject authenticate(username, password), roles(user_id) and SessionRepository. Share role checks with remaining routes.
- [ ] Run pytest, compare OpenAPI with develop, review and commit.

### Task 2: FAQ
- [ ] Test search with a fake repository and stale updates. Verify failure before implementation.
- [ ] Split backend/application/faq.py, backend/infrastructure/redmine/faq.py and backend/presentation/api/faq.py. Build FaqService with per-user storage and task 1 role provider.
- [ ] Run pytest, compare OpenAPI, review and commit.

### Task 3: Ticket workflows
- [ ] Test queue filtering, history failure and assignment with in-memory adapters before wiring.
- [ ] Extract backend/application/ticket_queries.py and ticket_commands.py, inject ticket and metadata operations, isolate status cache and move telemetry to infrastructure. Use task 1 role provider.
- [ ] Run pytest, compare OpenAPI, review and commit.

### Task 4: Browser API
- [ ] Test injected API, 401 notification, credentials, null visit mode handling in frontend/src.
- [ ] Separate API transport/client construction from React consumers in frontend/src/api and extract reusable page logic.
- [ ] Run npm test, tsc --noEmit, npm run build, review and commit independently of backend branches.
