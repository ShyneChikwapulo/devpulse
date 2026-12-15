# 22. An outside scheduler starts the tick

Status: accepted, adds to ADR 0020

## Context

ADR 0020 runs the tick from GitHub's own schedule, at 7 and 37 minutes past each hour, and
accepts that GitHub may start a run late. Measured from 12 to 14 December 2026, the schedule
started a run only about every 14 to 16 hours, where half hourly was asked for. The publish
window runs from 15:30 until midnight, so a day could pass with no run inside it and no pull
request. Lateness is covered by the window. A whole day of silence is not.

GitHub documents an endpoint that starts a workflow run, and a fine-grained token needs only
the Actions write permission on one repository to call it.

## Decision

- cron-job.org, a free scheduler, sends a POST to the dispatch endpoint of tick.yml with the body
  {"ref":"main"} at 12 and 42 minutes past every hour. Those minutes keep it away from GitHub's
  own 7 and 37.
- The call is made with a fine-grained token that is limited to this repository and has only
  Actions read and write. It can start and disable workflows here and nothing else. It expires on
  14 March 2027 and has to be replaced by hand. It is stored at cron-job.org and is not a secret
  of this repository.
- GitHub's own schedule stays. The workflow runs for one job at a time, so a run from either
  source waits for the other and nothing is processed twice.
- cron-job.org sends an email when the job fails.

## Consequences

- A second service and a token that expires are now part of the system. When the token expires
  the calls fail and only GitHub's patchy schedule is left, so the failure email must not be
  ignored.
- The call sends API version 2022-11-28. GitHub marked it deprecated on 10 March 2026 and lists
  its removal for 10 March 2028, so the version has to be moved before then.
- cron-job.org ignores a User-Agent header that is set on a job and sends its own, and GitHub
  accepts that.
- Any scheduler that can send the same request can replace cron-job.org.
