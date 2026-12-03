# 7. Publish to the portfolio by pull request in batches

Status: accepted, publishing cadence superseded by ADR 0009

## Context

The portfolio is a static Astro site on Netlify. It has no API. A post is a markdown file in
src/content/feed with frontmatter and an image under public/feed, and publishing is a push that
triggers a build. The feed does not filter by date, so a future date cannot be used to schedule a
post.

At the time of writing, Netlify's free plan includes 300 credits a month and each production
deploy costs 15 credits, which is 20 production deploys. Deploy previews cost nothing. Older
accounts may be on a legacy plan.

## Decision

- DevPulse commits a post file and its WebP image to a branch of the portfolio repository through
  the GitHub API and opens a pull request. The Netlify deploy preview is the review step.
- Merging is a production deploy, so posts are published in batches, weekly by default. LinkedIn
  publishing is independent of this schedule.
- Scheduling lives in DevPulse. The post frontmatter format is a contract that DevPulse tests
  against real posts. DevPulse does not import the portfolio's admin scripts.

## Consequences

The portfolio needs no changes and stays within the free tier. The cost is delayed portfolio
posts compared with LinkedIn.
