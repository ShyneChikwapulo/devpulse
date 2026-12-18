# Deployment

DevPulse runs as a scheduled GitHub Actions workflow, tick.yml, against a Neon Postgres
database. Nothing runs on a personal machine.

## What runs

Every half hour, one job checks out the code, installs it, brings the
database up to date and runs the tick once. The tick follows the solutions repository, analyses
new posts, approves clean ones, records merged and closed pull requests and, from the publish
time until midnight, opens the day's pull request on the portfolio. GitHub may start a run late,
and that does not matter.

Two things start the job. GitHub's own schedule, at 7 and 37 minutes past, is best effort and
ran only about every 14 to 16 hours when it was measured. An outside scheduler, cron-job.org,
therefore calls the workflow's dispatch endpoint at 12 and 42 minutes past. Runs wait for each
other and do not overlap, so both can stay.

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

## The outside trigger

cron-job.org sends a POST to
https://api.github.com/repos/ShyneChikwapulo/devpulse/actions/workflows/tick.yml/dispatches
with the body {"ref":"main"} at 12 and 42 minutes past every hour. The headers are
Authorization: Bearer with the token, Accept: application/vnd.github+json,
X-GitHub-Api-Version: 2022-11-28 and Content-Type: application/json.

The token is a fine-grained personal token called devpulse-trigger. It is limited to this
repository and has only Actions read and write, so it can start and disable workflows here
and nothing else. It lives in the job at cron-job.org and not in this repository. It expires
on 14 March 2027. Around 7 March, create a new one with the same settings and put it in the
job's Authorization header.

To check it, press Test run at cron-job.org and expect 204, or look for runs of the kind
workflow_dispatch at about 12 and 42 minutes past:

    gh run list --workflow tick.yml --limit 6 --json event,conclusion,createdAt

## Refreshing the cards of published posts

A post's cards are drawn once, when its pull request is opened. After a design change, the
workflow Refresh cards (refresh-cards.yml) redraws the cards of the published posts and opens one
pull request that replaces only those image files. Start it from the Actions tab, or with
gh workflow run refresh-cards.yml -f dry_run=true. The default is a dry run, which prints how many
cards differ and opens nothing. Run it again with dry_run=false to open the pull request, look at
its deploy preview and merge it. The input post limits it to one post.

It runs on the same kind of runner as the tick, so the cards are drawn the way the tick draws
them. Cards that already match the portfolio are left alone, and a post is left out when the
current design needs a different number of cards. The text of the posts is not touched, and
neither is LinkedIn. The log shows post numbers and counts only.

## Keeping the schedule alive

GitHub disables scheduled workflows in a public repository after 60 days without repository
activity. It does not say what counts as activity, or whether a disabled workflow can still be
started by hand, so the outside trigger cannot be relied on to prevent it.

A second job at cron-job.org sends a PUT request once a month, on the 1st at 03:00, to
https://api.github.com/repos/ShyneChikwapulo/devpulse/actions/workflows/tick.yml/enable
with the same headers as the dispatch job and an empty body. Enabling a workflow that is already
active changes nothing, and it is the documented way to turn on one that GitHub disabled. Test run
at cron-job.org answers 204 No Content.

When the devpulse-trigger token is renewed, change it in every job at cron-job.org that uses it,
this one included.

## Fallback provider

When the main analysis provider is rate limited or unavailable, the analysis can be asked of a
second provider instead of waiting. Set DEVPULSE_FALLBACK_PROVIDER to cloudflare, together with
DEVPULSE_CLOUDFLARE_ACCOUNT_ID and DEVPULSE_CLOUDFLARE_API_TOKEN (a token limited to Workers AI).
The model can be changed with DEVPULSE_CLOUDFLARE_MODEL. The free allowance is 10,000 neurons a
day. Every post that the fallback analysed needs review and is never approved automatically. A
rejected request, such as bad credentials, does not fall back. Without these settings nothing
changes.

The tick workflow sets the fallback to cloudflare and passes the account id and token from
the Actions secrets DEVPULSE_CLOUDFLARE_ACCOUNT_ID and DEVPULSE_CLOUDFLARE_API_TOKEN.

## Review notifications

When a post needs a human look, for example because its caption broke a rule, the tick opens an
issue called "DevPulse: post N needs review" in this repository, and GitHub notifies the owner by
mentioning them. It never opens a second issue for the same post, even after the first one is
closed. The issue holds only the post number and its public title, because this repository is
public. Deal with the post with the review commands, then close the issue.

The workflow gives the tick the permission to open issues and passes the repository name in
DEVPULSE_NOTIFY_REPOSITORY. Without that setting, or without the GitHub token, nothing is opened.

## LinkedIn

After each tick publishes, posts whose portfolio pull request was merged are posted to the
owner's LinkedIn profile (ADR 0023). The settings:

- Secrets DEVPULSE_LINKEDIN_ACCESS_TOKEN and DEVPULSE_LINKEDIN_MEMBER_ID, and the repository
  variable DEVPULSE_LINKEDIN_TOKEN_EXPIRES.
- DEVPULSE_LINKEDIN_FROM and DEVPULSE_LINKEDIN_LINK_URL are written in the workflow file. Posts
  that went live before the start date are never posted.
- Without the token secret, LinkedIn is off.

The access token lasts 60 days and cannot be refreshed by a program, so sign in again about every
60 days. The tick warns in its log 14 days before the expiry and sends nothing after it. On the
owner's machine, with the client id and client secret in .env:

uv run python -m devpulse.linkedin login
uv run python -m devpulse.linkedin check
sed -n 's/^DEVPULSE_LINKEDIN_ACCESS_TOKEN=//p' .env | tr -d ""'" | gh secret set DEVPULSE_LINKEDIN_ACCESS_TOKEN
sed -n 's/^DEVPULSE_LINKEDIN_TOKEN_EXPIRES=//p' .env | tr -d ""'" | gh variable set DEVPULSE_LINKEDIN_TOKEN_EXPIRES



The member id stays the same, so it does not need to be set again.

Other commands, all run as python -m devpulse.linkedin:

- check --write posts a test post for connections only, waits, and deletes it. Add --images N to
  test a post with several images.
- status lists the queued posts, and the reason for each one that has not been sent. It needs
  DEVPULSE_DATABASE_URL.
- resolve POST_ID --sent or --retry settles a post whose state is uncertain.

What the states mean:

- uncertain: the request was sent but the answer was lost, so the post may or may not be on
  LinkedIn. Look at the profile, then record what you saw with resolve.
- failed: LinkedIn refused the post. status shows the reason. DevPulse does not retry it.
- pending: waiting for a later tick, for example after a rejected token. Sign in again if the
  token is the cause.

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
- The outside trigger stopped. Runs of the kind workflow_dispatch no longer appear at about 12
  and 42 minutes past. Most likely the token expired or the job was switched off at
  cron-job.org, which sends an email when a call fails. Create a new token with only Actions
  read and write on this repository, put it in the job's Authorization header and enable the
  job again.
- The schedule stopped. GitHub disables scheduled workflows in a public repository after 60 days
  without activity. The monthly keep-alive job at cron-job.org should prevent that. If it did
  not, check that the job still runs and sends no failure email, then re-enable the workflow
  with gh workflow enable tick.yml.
- A post was turned down in the pull request. Close the pull request. The post goes back to
  ready and is not proposed again until it is approved by hand.

## Why the portfolio's repository name is a secret

The portfolio repository is private, and this one is public. GitHub prints the environment of
every step at the top of its log, and the workflow file is public too, so a name written in the
file shows up in both. As a secret it is masked in the logs and is not in the file. The first
run, on 2026-12-11, showed the name because it was written in the file at the time. The name
remains in the history of the file, which is not worth rewriting, and the old run logs were
deleted.


## Counting what DevPulse has done

Run the Stats workflow by hand from the Actions tab of the repository. It prints counts from the
production database and a few figures about the repository, and it changes nothing. The log of a
public repository is public, so only counts are printed, never titles. For the same figures from
your own computer, set DEVPULSE_DATABASE_URL and run python -m devpulse.stats. See ADR 0030.
