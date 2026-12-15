# To do

## After the full scope is done

- Redesign the post card images so they look even better and are more personal. This was asked
  for once the rest of the scope works. Ideas collected so far:
  - balanced title wrapping, so a long title does not leave one word alone
  - GitHub and language icons
  - small motifs for the technique, such as a hash map or a sliding window
  - themes by difficulty
  - an option to leave comments out of the code
  - general polish of colours, spacing and fonts
- Keep the rules that already hold: the code is shown exactly as written, and a card checks its
  own layout and fonts. Cards that are already published keep their old image until updating a
  published post in place exists.

## Known gaps in what is built

- Updating a published post in place. A post that is revised after it was published is left out
  of publishing with a reason, because republishing it as new would overwrite the images of the
  live one. It needs the earlier markdown path and date to be reused.
- A scheduled worker. One long-running loop should queue analysis for posts that are waiting,
  including ones whose job died, publish at a set time of day within the daily limit, and sync
  merged pull requests. Today each of those is a command that is run by hand.
- Provider overload. A job uses its five attempts in about eight minutes of Gemini being busy
  and then dies. It should wait instead, and the log should show one line, not a traceback.
- Automatic approval of ready posts that have no reasons, only after the manual gate has
  proved itself for some weeks.
- A second analysis provider, if the free tier's daily limit ever becomes a problem. A paid
  Gemini tier is the other option.
- Find out whether the portfolio's daily rebuild reaches Netlify. The workflow ends green even
  when its secret is missing.
- A post's date is the time its pull request was opened, so a pull request merged much later
  shows an earlier date.
- The outside trigger sends X-GitHub-Api-Version 2022-11-28, which GitHub marked deprecated on
  10 March 2026 and lists for removal on 10 March 2028. Move to a newer version before then.
- LinkedIn posts have no hashtags yet.
- The Linkedin-Version value 202611 is supported for a limited time. Move to a newer one
  before LinkedIn retires it.
- LinkedIn image size limits in bytes are not documented and were not tested.

## Still to build

- Deployment: a GitHub App for the webhook and the solutions repository, a hosted server and
  database, and a scheduled call that wakes the server.
- A place to add your own notes to a caption.
- Topics that arrive after the solution commit.

## Added when the hands-off worker was built

- The scheduled worker now exists as python -m devpulse.tick. It still needs somewhere to run
  all the time and a way for new solutions to reach it without a public webhook.
- Deploy the tick: a scheduled GitHub Actions workflow with a hosted Neon Postgres, so that
  nothing has to run on a personal machine. Keep scheduled workflows alive, because GitHub
  disables them in a public repository after 60 days without activity.
- Remember that the logs of a public repository are public, so the tick must print counts
  and links only.
- Tell the owner when a post needs review, for example in the pull request text or by email.
  Today such a post waits quietly until review list is run.
- Optional: merge the pull request from DevPulse at a chosen time after the owner marks it
  ready, so a post goes live at the slot without being merged by hand.
- An approved post that was already published stays approved and is skipped every time. It
  needs updating a published post in place.

## Added when deployment was planned

- Make sure the owner is notified of a new portfolio pull request: watch the repository for
  pull requests, which works now that the app opens them. Consider an @mention in the
  pull request text as well.
- Tell the owner when a pull request is ready or a post needs review, in a way that does not
  put links in a public log.
- GitHub disables scheduled workflows in a public repository after 60 days without activity,
  so a keep-alive is needed. Scheduled runs are best effort, and an outside scheduler now also
  starts the workflow (ADR 0022). Whether a run started that way counts as activity for the 60
  day rule has not been checked, so the keep-alive stays on this list.
