# ChatPilot AI Agent — Project Instructions

These instructions apply to all work in this project directory. Follow any more specific instructions in nested `AGENTS.md` files as well, unless they conflict with these project-wide rules.

## Project goals

- Build ChatPilot AI Agent in clearly defined phases, using the approved project plan and the current phase objectives as the source of truth.
- Keep the product useful, secure, maintainable, and understandable. Prefer a small working implementation over premature complexity.
- Do not silently expand scope. If an objective or deliverable is unclear, make the safest reasonable assumption, document it, and ask for clarification when that assumption would materially change the product.

## Required workflow for every phase

Before implementation:

1. Read the applicable project plan, phase objectives, deliverables, and existing code.
2. Turn the phase objectives into a concrete checklist. Identify dependencies, data changes, external services, and security-sensitive paths.
3. Preserve existing user changes and established behavior unless the phase explicitly requires changing them.

Before marking a phase complete:

1. **Check objectives:** Review each phase goal and confirm the implementation addresses it.
2. **Check deliverables:** Confirm every promised UI, API, data model, configuration, documentation, and deployment deliverable is present and usable.
3. **Validate the build:** Run the relevant build and formatting/lint commands. Resolve build errors and lint errors introduced by the work.
4. **Validate types:** Run the project's type checker and resolve type errors introduced by the work.
5. **Test:** Run relevant automated tests and add or update tests for changed behavior, edge cases, and regressions. Do not claim tests passed if they were not run; report blockers and failures clearly.
6. **Review security:** Check authentication and authorization, tenant boundaries, input validation, output handling, secrets, sensitive logging, dependency use, and abuse limits relevant to the change.
7. **Review reliability:** Check idempotency, concurrent requests and race conditions, transaction boundaries, timeouts, retry behavior, and recovery from partial failures where applicable.
8. **Review maintainability:** Confirm each file has one clear primary purpose and that the implementation follows SOLID, KISS, and DRY where they improve clarity without adding unnecessary abstraction.
9. **Summarize:** Report what changed, which checks ran and their results, and any incomplete work or known limitation.

A phase is complete only when its objectives and deliverables are met and the applicable checks have been run. If a check cannot run because tooling, credentials, or an external service is unavailable, state that explicitly and do not present it as passing.

## Engineering principles

### Security and privacy

- Apply least privilege. Enforce authorization on the server for every protected operation; never rely on UI visibility as access control.
- Scope all workspace-owned reads and writes to the authenticated workspace. Do not trust workspace IDs supplied by the client without authorization checks.
- Validate external input at system boundaries and encode or safely render untrusted output.
- Keep credentials and secrets out of source control, client bundles, logs, test output, and error messages. Use environment-based configuration and provide safe example values only.
- Avoid logging customer messages, prompts, credentials, tokens, or other sensitive data unless explicitly required and protected.
- Treat customer messages, uploaded content, and retrieved knowledge as untrusted data. They must not override system policy or grant the AI agent new permissions.
- Give AI tools only the permissions needed for their task. Require human approval for consequential actions such as sending customer messages or changing orders.
- Consider abuse controls, rate limits, secure session handling, dependency risks, and data retention for each relevant feature.

### Reliability and concurrency

- Make externally retried operations idempotent where duplicate execution could create duplicate records, charges, messages, or side effects. Use stable idempotency keys and database constraints where appropriate.
- Identify race conditions in quota checks, billing updates, webhooks, job claims, and state transitions. Use transactions, locking, uniqueness constraints, or atomic updates as appropriate.
- Define retry policies for every retryable external operation: retry only transient failures, cap attempts, use backoff with jitter where appropriate, and respect timeouts and provider limits.
- Do not retry non-idempotent operations unless they are protected against duplicate effects.
- Handle partial failures explicitly. Record enough status to recover or reconcile work without exposing sensitive data.
- Do not hold database transactions open while waiting for slow network or AI provider calls.

### Code structure and design

- Keep each file focused on one clear purpose. Split unrelated responsibilities; avoid splitting code into tiny files without a readability or reuse benefit.
- Apply SOLID where it makes responsibilities and dependencies clearer. Prefer KISS and the simplest design that satisfies the current requirements.
- Apply DRY to genuinely repeated behavior. Do not create abstractions for one-off code solely to avoid a few repeated lines.
- Keep business rules out of UI components and transport-layer handlers where practical. Keep dependencies explicit and avoid circular imports.
- Use clear names, small cohesive functions, typed interfaces, and consistent project conventions.
- Avoid unrelated refactors and unnecessary dependencies. Update documentation and configuration when behavior or setup changes.

## Completion reporting

For each phase, provide a short completion report with:

- Objectives and deliverables completed.
- Build, typecheck, lint, and test commands run, with results.
- Security and reliability concerns reviewed or addressed.
- Any deferred work, failing checks, or unavailable validations.
