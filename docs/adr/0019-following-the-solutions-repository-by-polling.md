# 19. Following the solutions repository by polling

Status: accepted, replaces the webhook as the way new solutions arrive

## Context

A webhook needs a public address and a GitHub App, which a personal machine does not have and a
scheduled job on a hosted runner does not need. GitHub does not send a webhook again when a
delivery fails, so a missed push would be lost. LeetHub writes three commits for one solution
within seconds: the problem readme, the solution and the topics index.

## Decision

- Each tick reads the commits on the default branch that are new since a stored cursor, one row
  per owner and repository, and hands them over as one push event through the same store and job
  that the webhook uses. Everything after that point is unchanged and already tested.
- The first run only remembers where the branch is, so the history is not read. A command adds
  one existing folder at a time, read at the head of the branch so that the topics index at that
  commit includes the problem. It does not move the cursor.
- The delivery id is made from the range of commits, so reading a range twice stores it once. The
  cursor moves after the delivery is stored. A crash in between repeats the range harmlessly.
- Commits younger than a settle time, two minutes by default, are left for the next run, so a
  solution that is still being written is not read half done. At most fifty commits are read at
  a time, and a longer absence is worked off over several runs.
- Commits are put in order by following their parent links from the cursor and not by the order
  GitHub returns them in. If the history was rewritten and the cursor is no longer in it, the
  cursor restarts at the head with a warning, and nothing is lost silently.
- An unavailable GitHub is a failure that is expected to pass. It is reported as one warning
  line, and the other stages of the tick run as usual.

## Consequences

A new solution reaches the site up to one polling interval plus two minutes after the push, which
does not matter for a pull request that is opened once a day. A rate limit of sixty requests an
hour without a token is enough for a few solutions a day but not for a large import, so a token
is recommended. Reading a repository other than the configured one is not supported.
