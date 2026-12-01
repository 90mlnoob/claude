# ADR-0002: Effective-dated security master and isolated event tables

- Status: Accepted
- Date: 2026-11-17

## Context

A ticker is not a durable identity. One issuer may have EQ, BE, partly-paid or preference-share series; symbols can change; surveillance restrictions can be time-bounded; and corporate actions can affect one instrument without affecting another. The current `daily_ohlcv` table is already populated and must remain stable while this model is introduced.

## Decision

Introduce a durable `securities` identity and effective-dated `security_listings`. Store symbol changes, status, trading restrictions, session overrides and corporate actions in separate tables linked to the relevant security/listing. Preserve raw OHLCV. Map existing bars through an additive bridge table. Store adjusted OHLCV separately and version the adjustment algorithm.

## Consequences

- A security-specific event cannot accidentally change another ticker's state.
- Historical ticker and series identity can be reconstructed as of any date.
- The existing OHLCV primary key and loaded history remain unchanged during the migration.
- A security-master importer and a careful historical mapping/reconciliation job are required before indicators or backtests can rely on listing identity.
- Surveillance and corporate-action data need authoritative sources and effective dates; absence of a record must not be interpreted as proof of unrestricted trading.
