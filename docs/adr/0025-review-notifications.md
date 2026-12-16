# 25. Review notifications

Status: accepted

## Context

A post that needs a human look waits until the owner runs the review list. With captions held to
fixed rules (ADR 0024), more posts land there, and the owner may leave DevPulse running for weeks
without looking. A failed workflow run already sends an email, but a post that needs review is not
a failure.

## Decision

- After the posts are approved automatically, the tick makes sure every post that needs review has
  a GitHub issue called "DevPulse: post N needs review" in the DevPulse repository.
- It finds out whether the issue exists by searching issues for that exact title, open or closed.
  A closed issue is never opened again, and no table or migration is needed.
- The issue starts with a mention of the repository owner, because GitHub does not notify people
  about their own activity but does notify them about a mention.
- The repository is public, so the issue holds only the post number and the problem's title, which
  is already public on the portfolio. It holds no caption and no reasons.
- It uses the token that the workflow already passes, with the permission to write issues given to
  the job. The repository is set with DEVPULSE_NOTIFY_REPOSITORY, and without it nothing is opened.
- The tick prints a count only.

## Consequences

- The owner closes each issue by hand after dealing with the post.
- A search that fails, or a GitHub outage, only delays the issue to the next tick.
- Whether the mention reaches the owner's email or phone depends on their GitHub notification
  settings, and has to be confirmed by the first real case.
- Posts whose analysis never finished are not covered. That belongs to waiting for a busy provider.
