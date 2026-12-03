# 4. Postgres with a jobs table instead of a queue server

Status: accepted

## Context

DevPulse handles a handful of events a day but needs durable state, history, retries and
visibility into failures. A free web host without a persistent disk is acceptable.

## Decision

- Postgres through SQLAlchemy 2 and Alembic. A managed external database is expected while the
  host has no disk. Its free-tier terms must be checked at deployment time.
- Jobs live in a table and a worker claims them with row locking, so no Redis or Celery is needed
  yet.
- A post moves through explicit states: received, analysing, needs review or ready, approved,
  scheduled, publishing, then published or failed. Each destination has its own publication
  record with an idempotency key.
- Every table carries an owner id from the start, but accounts are not built yet.
- Images are derived artefacts. The code and metadata are stored and images are regenerated on
  demand.

## Consequences

One datastore to run and back up. If throughput or multi-user needs outgrow it, a queue server can
be added behind the same job interface.
