# Architecture

The simulator sends the normalized anomaly over HTTP to the same webhook used by external adapters. The API deduplicates by the source event ID and persists the investigation before returning HTTP 202. Up to two investigations execute concurrently.

LangGraph isolates each investigation by thread ID. The orchestrator selects a provider-validated routing decision, and Python enforces phase prerequisites, the maximum number of routing turns, three browser runs, and a wall-clock limit. Workers publish milestones and technical observations to SQLite. The SSE endpoint replays saved events and accepts a reconnect cursor.

| Role | Responsibility |
| --- | --- |
| Orchestrator | Selects permitted transitions and delegates work to specialists. |
| Data & Context | Retrieves campaign data and summarizes the normalized context with provenance. |
| Technical Investigation | Proposes hypotheses and executes the bounded Playwright registration check. |
| Resolution & Automation | Writes a report tied to persisted evidence IDs and prepares proposed workflow actions. |

The browser worker uses configured origins, blocks cross-origin requests, and submits synthetic values to the consented registration path. It captures assertions, screenshots, selected console and network errors, and a navigation timing observation. A failed tool invocation is treated as an investigation limitation. Two independently failed affected-profile assertions are required to confirm a defect. An unaffected baseline plus passing affected checks supports a not-reproduced outcome. Technical findings have limited scope to the tested journey and profiles.

OpenAI native strict JSON Schema outputs carry routing, hypotheses, context summaries, and report narratives. The model receives normalized context and compact evidence descriptions. It has no write or arbitrary code tools. Python validates evidence references and controls browser operations and approval transitions. The approval API persists the review decision and local receipt atomically.

The local MVP assumes a trusted operator. Live webhook requests require a secret and live approval requests require a review token. Before exposing the API, add reviewer identity, investigation-level access checks, stronger secret rotation, outbound network controls, and evidence retention policies. Active work is marked interrupted after an API restart. Persisted history remains available.
