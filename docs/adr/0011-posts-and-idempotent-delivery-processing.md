# 11. One post per problem and language, and idempotent delivery processing

Status: accepted

## Context

A solved problem arrives as a push event, possibly several times and possibly out of order. The
queue delivers jobs at least once (ADR 0010). LeetHub writes a README, a solution and a topics
index update as separate commits, and resubmissions produce commits that change no files.

## Decision

- A post is one row per owner, problem and language, identified by the problem key from the
  normalised event, for example leetcode:0009:csharp. It holds the latest event as JSON, the
  content hash, a revision counter and one of the nine states from ADR 0004.
- Recording a solution has four outcomes. A new problem creates a post. The same normalised code
  changes nothing. Changed code is a revision: the counter goes up and the post returns to
  received so that it is analysed again, unless it is being published at that moment. An event
  older than the stored one is ignored, so a late job cannot overwrite newer code. A row lock
  serialises concurrent events for one problem.
- The process_delivery job loads the stored push, reads the changed files from GitHub at the
  pushed commit before the database transaction starts, and records every solution of the push
  in one transaction. Running it again for the same delivery is harmless.
- A GitHub outage raises, so the job is retried with backoff. Files that cannot be parsed do not
  stop the other solutions of the push. Those are stored, and the job then ends dead with the
  failing paths in its error, which is the failed-job list. A delivery that is missing, is not a
  usable push or is for another repository is dead at once.
- The worker is a separate command, python -m devpulse.jobs.run, that shares the image and the
  database with the service. It runs until it receives a stop signal, or once with --once.

## Consequences

Resubmissions and redeliveries cost nothing. A revision of a post that is already publishing
keeps its state, and the publisher will have to take a snapshot of the content when it starts so
that an in-flight publication stays consistent. Unauthenticated GitHub reads are limited to about
60 an hour, so a read-only token is needed once volume grows.
