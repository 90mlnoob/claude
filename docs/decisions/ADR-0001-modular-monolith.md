# ADR-0001: Use a modular monolith for the first release

- **Status:** Accepted
- **Context:** Single-user, daily EOD screening and portfolio planning. No streaming feed, automated orders or multi-tenant requirements.
- **Decision:** Python modular monolith with FastAPI, MySQL 8.0 and a scheduled batch process. Keep domain boundaries explicit; split worker/API processes operationally if needed, not into independently deployed services initially.
- **Consequences:** Lower deployment and maintenance complexity; easier local development and deterministic testing. Future scaling may require a dedicated worker queue, cache or service extraction, but only after measured bottlenecks.
