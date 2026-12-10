# 18. The hands-off tick and the pull request as the approval

Status: accepted, builds on ADR 0014 and ADR 0017

## Context

The owner wants to solve problems, look at one pull request and merge it, and nothing more.
Until now each step was a command: approve, publish, sync, and queueing analysis again after a
job died. The service may later run somewhere that sleeps or is called by a scheduler, so the
steps cannot depend on a process that stays alive.

## Decision

- One function, the tick, does everything that is due, and it keeps no state: it queues
  analysis for waiting posts, runs the jobs, approves clean posts, records merged and closed
  pull requests and opens the day's pull request. A loop calls it every minute, and any
  scheduler can call it once. Each stage runs on its own, so a failure in one is reported and
  does not stop the others, and the next tick tries again.
- Merging the pull request is the approval. A post is approved automatically only when its
  analysis passed every rule and has no reasons, and it has never been in a publication. A
  post that needs review waits for a person. A post whose pull request was closed is not
  approved again, so a post that was turned down does not return every day. The switch is off
  by default and the owner turns it on.
- The publish time is the earliest moment the day's pull request may be opened, in the owner's
  timezone, and not the moment a post goes live, which is the moment of the merge. From that
  time until the end of the day the first tick that finds approved posts opens the pull request,
  within the daily limit of ADR 0017. A publication that was interrupted is finished at any time.
- A job that died because a provider was overloaded is queued again after a cooldown, thirty
  minutes by default, until the provider recovers. A failure that is expected to pass logs one
  line and not a traceback.

## Consequences

Nothing tells the owner that a post needs review, so it waits until the review list is looked
at. That needs a notification. An approved post that was published before is skipped on every
tick until updating a published post in place exists. The tick needs a way for new solutions
to arrive and somewhere to run, which are the next two pieces.
