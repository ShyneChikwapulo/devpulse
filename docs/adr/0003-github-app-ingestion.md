# 3. Ingest through a GitHub App webhook with reconciliation

Status: accepted

## Context

LeetHub-3.0 writes several commits for one solution: a problem README, the solution file and an
update to the topics index in the root README. The author's repository also contains commits that
change no files, which are resubmissions with new runtime statistics.

GitHub does not automatically redeliver failed webhooks. The service may run on a host that sleeps
when idle, so a delivery can be lost.

## Decision

- A GitHub App installed on the solutions repository sends push events, which DevPulse verifies
  with the HMAC-SHA256 signature header. Apps give per-repository, short-lived credentials and
  can later be installed by other users.
- An event is created when a push adds or changes a solution file. Commit messages are not used.
  Delivery ids are deduplicated and bursts of commits for one problem folder are merged.
- A scheduled GitHub Actions workflow calls a reconciliation endpoint. It wakes the service, lists
  recent commits through the API and processes anything the webhook missed.
- Title, problem URL and difficulty come from the first line of the problem README. Topics come
  from the index in the root README. Problem statements are not stored or republished.

## Consequences

Ingestion works without LeetCode access. The reconciliation step doubles as the clock for
scheduled work while the host is asleep.
