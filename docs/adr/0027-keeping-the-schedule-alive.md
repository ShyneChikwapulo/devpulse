# 27. Keeping the schedule alive

Status: accepted

## Context

ADR 0020 notes that GitHub disables scheduled workflows in a public repository after 60 days
without activity. GitHub does not say what counts as activity, or whether a disabled workflow can
still be started by hand. The outside scheduler of ADR 0022 therefore cannot be relied on to keep
the schedule alive, and the owner may leave DevPulse running without touching the repository.

## Decision

- A second job at cron-job.org sends a PUT request once a month, on the 1st at 03:00, to the
  enable endpoint of tick.yml, with the same token and headers as the dispatch job.
- Enabling a workflow that is already active changes nothing, and enabling is the documented way
  to turn on a workflow that GitHub disabled.
- A keep-alive workflow inside the repository was rejected, because the same rule could disable
  it too.

## Consequences

- On 2026-12-17 a test run of the job with the devpulse-trigger token answered 204 No Content, and
  GitHub reported that the call needs the Actions write permission. That shows the call is
  accepted. Only time can show that it prevents the disabling.
- The token is renewed about 7 March 2027. The renewal has to include this job.
- cron-job.org sends an email when the job fails, and any scheduler that can send the same
  request can replace it.
