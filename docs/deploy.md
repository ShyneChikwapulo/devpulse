# Deployment

DevPulse runs as a scheduled GitHub Actions workflow, tick.yml, against a Neon Postgres
database. Nothing runs on a personal machine.

## What runs

Every half hour, at 7 and 37 minutes past, one job checks out the code, installs it, brings the
database up to date and runs the tick once. The tick follows the solutions repository, analyses
new posts, approves clean ones, records merged and closed pull requests and, from the publish
time until midnight, opens the day's pull request on the portfolio. GitHub may start a run late,
and that does not matter.

## Where things live

- Code and workflow: this repository. The workflow runs the latest commit of the default branch.
- Database: a Neon project, reached with a direct connection string, not the pooled one.
- Secrets, in the repository settings: DEVPULSE_DATABASE_URL, DEVPULSE_GEMINI_API_KEY,
  DEVPULSE_PORTFOLIO_REPOSITORY, DEVPULSE_PORTFOLIO_APP_CLIENT_ID and
  DEVPULSE_PORTFOLIO_APP_PRIVATE_KEY. They are only given to the two steps that need them.
- Settings that are not secret are in the workflow file. Change them there.

## Rules for this being a public repository

The logs are public. The tick prints counts and post numbers only. With DEVPULSE_HIDE_LINKS on,
every line and log message, tracebacks included, has links, the portfolio's name and the
database's host and password replaced. GitHub also masks the secret values themselves. Never
add a step that prints the environment. A test checks the workflow for this.

## Do not run the tick on a laptop

Neon is the real database. A tick run elsewhere against another database would open a second
pull request for the same post. The review and publish commands are fine when
DEVPULSE_DATABASE_URL points at Neon.

## Running it by hand

    gh workflow run tick.yml
    gh run list --workflow tick.yml --limit 3
    gh run watch RUN_ID --exit-status
    gh run view RUN_ID --log

To pause it: gh workflow disable tick.yml. To resume: gh workflow enable tick.yml.

## When something goes wrong

- The portfolio app stopped working. Its tokens are made fresh for every run, so nothing
  expires, but the app can be uninstalled from the portfolio, its private key can be deleted
  or the permissions can change. The message says which: a refused sign-in names the client
  id and the key, and a missing installation says the app is not installed on the
  repository. Generate a new key on the app's page and store it with gh secret set
  DEVPULSE_PORTFOLIO_APP_PRIVATE_KEY < key.pem.
- The Gemini key was revoked or the daily limit was reached. A limit makes jobs wait and try
  again, and posts stay received until Gemini answers.
- Neon ran out of its free compute hours. Its compute stops until the next month. Lower the
  schedule to once an hour, or move to a paid plan.
- The schedule stopped. GitHub disables scheduled workflows in a public repository after 60 days
  without activity. Re-enable it with gh workflow enable tick.yml, and push something now and
  then.
- A post was turned down in the pull request. Close the pull request. The post goes back to
  ready and is not proposed again until it is approved by hand.

## Why the portfolio's repository name is a secret

The portfolio repository is private, and this one is public. GitHub prints the environment of
every step at the top of its log, and the workflow file is public too, so a name written in the
file shows up in both. As a secret it is masked in the logs and is not in the file. The first
run, on 2026-12-11, showed the name because it was written in the file at the time. The name
remains in the history of the file, which is not worth rewriting, and the old run logs were
deleted.
