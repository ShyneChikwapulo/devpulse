# 23. LinkedIn publishing

Status: accepted

## Context

Every post that reaches the portfolio should also go to LinkedIn. The owner chose: post after the
portfolio pull request is merged, to the personal profile, with the caption, the code card images
and a link to the portfolio. The portfolio has no page for a single post, because posts appear on
its feed page, so the link goes to the feed page.

What LinkedIn's documentation says, read on 15 December 2026:

- Share on LinkedIn (w_member_social) and Sign In with LinkedIn using OpenID Connect are
  self-serve products. They are enabled on an app in the developer portal. The app has to be
  associated with a LinkedIn Page, so the owner created a page called DevPulse.
- An access token lasts 60 days. Programmatic refresh tokens are documented only for approved
  Marketing Developer Platform partners, so a refresh cannot be counted on.
- A post is created with POST /rest/posts, the headers Linkedin-Version (YYYYMM) and
  X-Restli-Protocol-Version 2.0.0, and the answer is 201 with the post id in the x-restli-id
  header. The documentation describes no idempotency key and no check for duplicates.
- Images are uploaded with POST /rest/images?action=initializeUpload and then sent to the
  returned uploadUrl. Only JPG, GIF and PNG are accepted, so the portfolio's WebP files cannot be
  reused. A post with several images needs between 2 and 20.
- The text of a post uses a small markup in which 15 characters are reserved and must be escaped
  with a backslash. An unescaped opening parenthesis cuts the post short.

## Decision

- A delivery row is saved for a post before anything is sent to LinkedIn. It has one row per
  post and the states pending, sending, sent, uncertain and failed.
- The step runs at the end of every tick, after publishing. A post whose portfolio pull request
  was merged and that has no delivery gets one. A pull request that was closed without merging
  never reaches LinkedIn.
- A start date, DEVPULSE_LINKEDIN_FROM, keeps posts that were live before LinkedIn was switched
  on from being posted. Setting the token without it is a configuration error, so the tick
  refuses to start rather than posting old work. Without the token, LinkedIn is off.
- Sending marks the row sending first and commits. Images are uploaded, then the time the create
  call starts is saved and committed, then the post is created. A failure before that moment puts
  the row back to pending, so it is tried again on a later tick.
- After the create call has started, only a clear rejection by LinkedIn counts as known. An
  answer of 401 or 429 leaves the row pending, because nothing was created. Any other 4xx marks it
  failed. A timeout, a dropped connection, a 5xx or a 409 marks it uncertain. An uncertain
  delivery is never retried by DevPulse, because a second call could post twice.
- A row left in sending for more than 15 minutes, for example by a killed run, is recovered: if
  the create call had not started it goes back to pending, and if it had it becomes uncertain.
- At most three posts are sent in one tick. A pass stops after a rejected token, a try later
  answer or an uncertain delivery, and continues after a refused post.
- The owner settles an uncertain delivery by looking at LinkedIn and running resolve, which
  records it as sent or sets it back to pending. Status lists the queued posts and the reason
  for each one that has not been sent.
- The post is a heading, the time and space complexity, the caption from the analysis, and the
  link to the portfolio's feed page, with the reserved characters escaped and a guard for the
  length limit. One card is a single image post, and several cards are a multi image post. The
  images are PNG from the same rasterizer that makes the cards. Posts are public.
- The author is the owner's person URN. The member id comes from the sub field of the OpenID
  userinfo answer and is kept as a setting.
- The access token and the member id are secrets of the workflow. The expiry date is a
  repository variable, so signing in again needs no commit. The tick prints a warning 14 days
  before it and stops sending after it. The client id and client secret are used only on the
  owner's machine by the login command and never reach Actions.
- A check command confirms the token and the member without posting. With a flag it posts a
  test post visible to connections only, shows the owner what it should read like, and deletes
  it, even when interrupted.
- Nothing about LinkedIn is printed except counts, so the log of the public repository holds no
  links or post ids.

## Consequences

- The owner signs in again about every 60 days, like the outside trigger's token.
- An uncertain delivery needs a person. That is the price of never posting twice.
- The Linkedin-Version value is supported for a limited time, so it has to be moved on.
- A published post that is revised later is not posted again. Updating in place is a separate item.

## Verified on 16 December 2026

A live check against LinkedIn, run by the owner with the check command, showed that:

- the person URN is urn:li:person: followed by the sub value, and it is accepted as author;
- image bytes are sent to the upload URL with PUT and the access token, and are accepted;
- a post with one image and a post with three images, which is a gallery, both work for a
  personal profile;
- the visibility value CONNECTIONS is accepted;
- a text with every reserved character appears exactly as written;
- a post is deleted by its encoded id.

## Not yet verified

- Image size limits in bytes, which the documentation does not give.
- The limit of 3000 characters for a post, which comes from a third party source. The code keeps
  to it.
