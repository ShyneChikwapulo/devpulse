# 20. Running the tick on a schedule in GitHub Actions

Status: accepted, builds on ADR 0018 and ADR 0019

## Context

The owner wants to solve a problem, look at one pull request and merge it, with nothing running
on a personal machine and nothing to pay for. The tick is stateless and polls, so it needs no
public address. The choices were a free web service that sleeps and has to be woken, a cloud
account whose free plan closes after six months, and a scheduled workflow. The repository is
public, so standard GitHub-hosted runners are free. GitHub documents scheduled runs as best
effort: the start of every hour is busy and a run can be delayed or dropped, and the shortest
interval is five minutes. Scheduled workflows in a public repository are disabled after 60 days
without activity. A public repository also has public logs.

## Decision

- A scheduled workflow runs the tick once every half hour, at minutes 7 and 37, against a Neon
  database that the free plan keeps without a time limit. A direct connection string is used.
- The publish window of ADR 0018 runs from the publish time until midnight, so a late or missed
  run costs at most half an hour and never a day.
- Secrets are given only to the steps that need them and never to third-party actions. Repository
  secrets hold the database URL, the Gemini key and the portfolio token. The repository's own
  built-in token is used to read the solutions repository, so the unauthenticated limit of
  sixty requests an hour is never reached on a shared runner address.
- Because the logs are public, the tick hides links, the portfolio repository's name and the
  database's host and password, and the database step sends its output nowhere. A test reads the
  workflow and fails if a secret moves to the job, if it runs at minute zero, if it has no time
  limit, if an action is not pinned or if anything prints the environment.
- Runs wait for each other and are never cancelled in the middle, and each has a time limit.

## Consequences

Scheduled runs can be late, and a long delay on a new repository has been reported by others.
If that happens, a free external scheduler can call the manual trigger. The schedule has to be
kept alive, and the portfolio token expires after about 90 days. A GitHub App would fix the token
and also notify the owner of new pull requests, and it is on the to-do list. Nothing tells the
owner a pull request is ready, so for now the pull request list is where to look.

## Correction after the first run

The first run printed the private portfolio repository's name in its log header, because the
name was written in the public workflow and GitHub prints each step's environment. The name is
now a secret that only the tick step receives. A test allows only settings that may be public
in the file's environment, so a private name cannot be added there again. The redaction of
ADR 0020's decision covers what the tick prints and cannot hide what GitHub prints.
