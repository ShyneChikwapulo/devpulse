# 10. Run background work from a Postgres job queue

Status: accepted

## Context

ADR 0004 chose a jobs table in Postgres over a queue server. The webhook endpoint has to answer
GitHub quickly, so reading files from GitHub, analysis, rendering and publishing run as jobs.

## Decision

- Jobs live in one table. A worker claims the oldest due job with FOR UPDATE SKIP LOCKED, so
  several workers never take the same job.
- A job is queued in the same transaction that stores the webhook delivery it comes from. If the
  job cannot be queued the delivery is not stored, and GitHub's redelivery starts cleanly. A
  repeated delivery stores nothing and queues nothing.
- Jobs of one kind with the same dedupe key are stored once, so work that is requested twice is
  queued once.
- Delivery is at least once. A job whose worker went silent for ten minutes returns to the queue
  and runs again, so every handler must be idempotent.
- A failed attempt is retried after 30 seconds, doubling up to an hour, for at most five
  attempts. After that, or when a handler raises PermanentJobError, the job is dead. Dead jobs
  stay in the table with their last error and are the list of failed jobs.
- Finishing or failing a job checks which worker holds it, so a worker that lost its job cannot
  overwrite a newer run.

## Consequences

No queue server to run. Throughput is limited by Postgres, which is far above what is needed
here. If that changes, a queue server can be put behind the same enqueue and claim functions.
