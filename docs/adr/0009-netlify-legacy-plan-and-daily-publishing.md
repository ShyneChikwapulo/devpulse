# 9. Publish to the portfolio daily, because the Netlify plan allows it

Status: accepted, supersedes the publishing cadence in ADR 0007

## Context

ADR 0007 chose weekly batches because Netlify's credit-based free plan includes 300 credits a
month and charges 15 credits for each production deploy. That plan does not apply to this
account. The team was created before 4 September 2025, so it is on the legacy Free plan: 300
build minutes and 100 GB of bandwidth a month. Netlify has said a site that exceeds its free
monthly limits is suspended for the rest of the month.

The team's build statistics show about one build minute in each of October and November. A recent
deploy preview finished all processing in about 15 seconds, of which the Astro build was 2.7
seconds.

## Decision

- Publishing stays a pull request with the deploy preview as the review step, as in ADR 0007.
- The default cadence is one pull request a day holding that day's approved posts. One pull
  request per post and a weekly batch remain configurable.
- A publish costs two builds, a preview and a merge, about 30 seconds at the current build time. A
  daily cadence is about 15 minutes a month against 300.
- DevPulse caps the pull requests it opens per day, three by default, so a fault cannot exhaust
  the monthly allowance.
- The build time and the plan are re-checked if build times grow or if the account moves to the
  credit-based plan, where daily publishing would cost about 450 credits a month.

## Consequences

Posts reach the portfolio the day they are approved. The weekly delay from ADR 0007 is not
needed. Deploy previews are assumed to consume build minutes on the legacy plan, which is the
conservative reading.
