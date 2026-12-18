# Development

This is the developer manual. It was written as the project grew, so some sections describe
the pieces one at a time. In production the tick (see Running it hands-off) does everything on
a schedule, and new solutions are found by polling the solutions repository. The webhook
service under Running the service locally is not used by the deployed setup.

## Development

Requirements: Python 3.12, uv and git.

    uv sync
    uv run pre-commit install --hook-type pre-commit --hook-type commit-msg
    uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest

## Rendering a card locally

    uv run playwright install chromium
    uv run python -m devpulse.render.cli path/to/leetcode-solutions 0001-two-sum

Cards are written to out/, which git ignores. Long solutions are split into numbered cards
(for example name-1of2.png). The browser test is opt-in:
uv run pytest -m render. On machines where Playwright cannot run, such as Intel Macs on
macOS 12, set DEVPULSE_RASTERIZER=chrome to use an installed Google Chrome instead
(see ADR 0008).

## Running the service locally

    cp .env.example .env
    uv run uvicorn devpulse.service.main:application --factory --reload

Set DEVPULSE_GITHUB_WEBHOOK_SECRET in .env to a random string of at least 16 characters
(openssl rand -hex 24 makes one). GitHub's webhook must use the same secret. The service
exposes GET /health and POST /webhooks/github. Deliveries are verified, filtered and handed to
a sink, which currently only logs them. The .env file is git-ignored.

## Database

Local development and tests use Postgres in a container that listens on 127.0.0.1:5433 only:

    docker compose up -d --wait db
    export DEVPULSE_DATABASE_URL=postgresql+psycopg://devpulse@127.0.0.1:5433/devpulse
    uv run python -m devpulse.db.migrate

The database tests are skipped unless DEVPULSE_TEST_DATABASE_URL names a database ending in
_test. They reset that database, so never point it at real data:

    export DEVPULSE_TEST_DATABASE_URL=postgresql+psycopg://devpulse@127.0.0.1:5433/devpulse_test
    uv run pytest -rs

The local container uses trust authentication and is not reachable from other machines. A real
deployment sets DEVPULSE_DATABASE_URL, with a password, through the host's secret store. Without
DEVPULSE_DATABASE_URL the service only logs deliveries.

## Running the worker

The worker turns stored webhook deliveries into posts. It needs only the database:

    export DEVPULSE_DATABASE_URL=postgresql+psycopg://devpulse@127.0.0.1:5433/devpulse
    uv run python -m devpulse.jobs.run --once
    uv run python -m devpulse.jobs.run

The first command processes every due job and exits with status 1 if a job died. The second keeps
polling until it receives SIGINT or SIGTERM. Files are read from GitHub at the pushed commit.
Without DEVPULSE_GITHUB_TOKEN, a read-only token, GitHub allows about 60 requests an hour.

## Analysis

Posts are analysed by a provider behind the interface in devpulse.analysis.providers. The
analysis explains the approach, gives time and space complexity with the lines that justify
them, and is checked by fixed rules before a post becomes ready. Anything doubtful becomes
needs_review. No provider is configured by default, so posts stay received.

To use Gemini, put DEVPULSE_GEMINI_API_KEY in your git-ignored .env and set
DEVPULSE_ANALYSIS_PROVIDER=gemini. DEVPULSE_GEMINI_MODEL picks the model. The model that
actually answered is stored with each analysis, because a model name can move to a newer one.

    uv run python -m devpulse.jobs.run --once --queue-analysis

--queue-analysis queues analysis for posts that are still received. It needs
DEVPULSE_ANALYSIS_PROVIDER to name a provider.

## Reviewing posts

Nothing is published without a human decision. The review commands work on the posts of
DEVPULSE_OWNER_ID in DEVPULSE_DATABASE_URL:

    uv run python -m devpulse.review list
    uv run python -m devpulse.review show 1
    uv run python -m devpulse.review show 1 --json > post1.json
    uv run python -m devpulse.review edit 1 --from-file post1.json
    uv run python -m devpulse.review approve 1
    uv run python -m devpulse.review skip 1

A post that needs review is approved only with --accept-reasons, after reading the reasons.
An edit is stored as a new analysis from the human provider and the history is kept.

## Publishing to the portfolio

A post is published as a pull request on the portfolio repository, so its deploy preview is the
last look before it goes live. The token is a fine-grained GitHub token limited to that one
repository, with Contents and Pull requests read and write. Put it in .env, never in git.

    uv run python -m devpulse.publish check
    uv run python -m devpulse.publish check --write
    uv run python -m devpulse.publish files 1 --out out/publish

check shows what the token can do, and with --write it makes and deletes a test branch.
files writes the exact markdown and images of a post into a folder, as a preview only.

### Opening pull requests

Approve a post with the review commands, then publish. DEVPULSE_DATABASE_URL, the portfolio
settings and DEVPULSE_TIMEZONE must be set.

    uv run python -m devpulse.publish publish
    uv run python -m devpulse.publish status
    uv run python -m devpulse.publish sync
    uv run python -m devpulse.publish abandon 1
    uv run python -m devpulse.publish refresh --dry-run
    uv run python -m devpulse.publish refresh --post 1

publish opens one pull request for the approved posts, or finishes one that was interrupted.
By default one is opened per day, and never more than three. Look at its deploy preview, then
merge it on GitHub, and run sync so the posts are recorded as published.

refresh redraws the cards of posts that are already published with the current design and
opens one pull request that replaces only those image files. It needs the production database
and the portfolio credentials, so in practice it runs from the Refresh cards workflow (see
docs/deploy.md). Nothing needs recording after the merge.

## Running it hands-off

One pass does everything that is due: it queues analysis for waiting posts, runs jobs,
approves clean posts when DEVPULSE_AUTO_APPROVE is on, records merged pull requests and opens
the day's pull request once DEVPULSE_PUBLISH_AT has passed.

    uv run python -m devpulse.tick --once
    uv run python -m devpulse.tick

The second command repeats every DEVPULSE_TICK_SECONDS until it is stopped. Merging the pull
request on GitHub is the approval. A pull request that is closed without merging is not
proposed again until a post is approved by hand.

## Following the solutions repository

DevPulse reads new commits by polling, so no webhook or public address is needed. Set
DEVPULSE_GITHUB_REPOSITORY to the solutions repository.

    uv run python -m devpulse.poll once
    uv run python -m devpulse.poll status
    uv run python -m devpulse.poll import 0001-two-sum

The first run starts at the current commit and reads nothing. After that each run, and each
tick, reads the commits that are at least two minutes old and stores them as a push event. The
import command adds one existing folder when you want an older solution on the site.

## Git workflow

- Branch from main as type/name, where type is feat, fix, tune, docs or build.
- Small commits with Conventional Commit messages and a scope, for example
  feat(ingestion): parse LeetHub solution files.
- Open a pull request into main. CI must pass before it is merged with a merge commit.
- Secrets never enter the repository. Local configuration lives in ignored .env files and
  gitleaks runs as a pre-commit hook.

## Adding your own note to a post

Put a comment on its own line in the solution that starts with note and a colon:

    // note: tried a hash map first

The comment may start with //, # or --. The text after the colon is added to the post as My
note, on the portfolio after the caption and on LinkedIn after the costs. See ADR 0029.
