# 30. Counting what DevPulse has done

Status: accepted

## Context

The owner wants figures for the project, such as how many posts it published and how often its
checks held a post back. The figures sit in the production database, which only the Actions
workflows can reach, and the log of a public repository is public.

## Decision

- The command stats reads counts from the database and writes nothing. It prints posts and how
  many were published, LinkedIn posts sent, days running, how many model answers passed every
  rule and how many were held for a look, how often the fallback provider answered, how many
  background jobs needed a retry and still succeeded, the median time from receiving a solution
  to a finished analysis, and the published posts by language and by difficulty.
- It prints counts only. No title, link or text of a post can appear in the log.
- It is started by hand from the Stats workflow, which also prints the merged pull requests, the
  tick runs by result and the lines of source and tests, using the repository's own read access.
- Passed every rule is not called auto-approved, because the database does not record who
  approved a post.
- The time from a commit to a published post is not reported. Posts are published once a day at a
  set time, so that figure would measure the schedule, not the system.

## Consequences

- Early figures are small. They are only worth quoting once enough posts have gone through.
- Analyses that were regenerated count again, so the model answers can outnumber the posts.
- A job that never needed a retry has one attempt, so the retry count is a lower bound if attempts
  are counted differently in some path.
