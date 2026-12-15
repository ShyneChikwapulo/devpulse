# 23. LinkedIn publishing

Status: proposed

## Context

Every post that reaches the portfolio should also go to LinkedIn. The owner chose: post after the
portfolio pull request is merged, to the personal profile, with the caption, the code card images
and a link to the portfolio post.

What LinkedIn's documentation says, read on 15 December 2026:

- Share on LinkedIn (w_member_social) and Sign In with LinkedIn using OpenID Connect are
  self-serve products. They are enabled on an app in the developer portal.
- An access token lasts 60 days. Programmatic refresh tokens are documented only for approved
  Marketing Developer Platform partners, so a refresh cannot be counted on.
- A post is created with POST /rest/posts, the headers Linkedin-Version (YYYYMM) and
  X-Restli-Protocol-Version 2.0.0, and the answer is 201 with the post id in the x-restli-id
  header. The documentation describes no idempotency key and no check for duplicates.
- Images are uploaded with POST /rest/images?action=initializeUpload and then sent to the
  returned uploadUrl. Only JPG, GIF and PNG are accepted, so the portfolio's WebP files cannot be
  reused. A post with several images needs between 2 and 20.

## Decision

- A delivery row is saved for a post before anything is sent to LinkedIn. It has one row per
  post and the states pending, sending, sent, uncertain and failed.
- The step runs after sync. A post whose portfolio pull request was merged and that has no
  delivery gets one. A pull request that was closed without merging never reaches LinkedIn.
- Sending marks the row sending first and commits. Images are uploaded, then the post is
  created. A failure before the create call started puts the row back to pending, so it is tried
  again on a later tick.
- After the create call has started, only a clear rejection by LinkedIn counts as known. An
  answer of 401 or 429 leaves the row pending, because nothing was created. Any other 4xx marks it
  failed. A timeout, a dropped connection, a 5xx or a 409 marks it uncertain. An uncertain
  delivery is never retried by DevPulse, because a second call could post twice. The tick prints
  one line, and the owner looks at LinkedIn and runs a command that records it as sent, or sets
  it back to pending.
- The post is the caption from the analysis, then the link to the portfolio post. One card is a
  single image post, and several cards are a multi image post. The images are PNG from the same
  rasterizer that makes the cards.
- The author is the owner's person URN. The member id comes from the sub field of the OpenID
  userinfo answer and is kept as a setting.
- The access token is a secret of the workflow. Its expiry date is a plain setting. The tick
  prints a warning 14 days before it and stops sending after it. The client id and client secret
  are used only on the owner's machine by a one time sign in command and never reach Actions.
- Nothing about LinkedIn is printed except counts, so the log of the public repository holds no
  links or post ids.

## Consequences

- The owner signs in again about every 60 days, like the outside trigger's token.
- An uncertain delivery needs a person. That is the price of never posting twice.
- The Linkedin-Version value is supported for a limited time, so it has to be moved on.
- A published post that is revised later is not posted again. Updating in place is a separate item.

## Not yet verified

- That the person URN is urn:li:person: followed by the sub value.
- The method and headers for sending image bytes to the upload URL.
- That multi image posts work for a personal profile.
- The pattern of a portfolio post's address, which a setting has to carry.
- Whether LinkedIn asks for a LinkedIn Page when the app is created.
- Image size limits in bytes, which the documentation does not give.
