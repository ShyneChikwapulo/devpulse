# 28. Refreshing the cards of published posts

Status: accepted

## Context

A post's cards are drawn once, when its pull request is opened. A later design change leaves the
old posts with old cards, and publishing skips a post that was published before. Every published
post still has the exact event and analysis that were selected, stored with its publication.

## Decision

- The command publish refresh redraws the cards of every post of a merged publication from that
  stored event and analysis, and opens one pull request that replaces the image files at their
  existing paths. Image names carry no date, so the paths do not change.
- It is started by hand. It has a dry run, and can be limited to one post.
- Each new image is compared with the file already in the portfolio by its git hash, which GitHub
  reports for a file on a branch. Cards that match are left alone, so a refresh without a design
  change opens nothing.
- A post is left out when the current design needs a different number of cards than the portfolio
  holds, because its markdown refers to a fixed number of images.
- The branch name is made from the content of the changed cards, so asking again returns the same
  pull request.
- It does not use the publication records. Closing a publication makes its posts ready for
  publishing again, which a card refresh must not cause. LinkedIn is not touched.
- It runs from a workflow that is started by hand, with a dry run as the default. The production
  database and the portfolio credentials are Actions secrets, and the cards are then drawn on the
  same kind of runner as the tick. The log shows post numbers and counts only, and the titles go
  into the pull request, which is in the private repository.

## Consequences

- The text, caption and dates of a post stay as they were. A solution that was revised later is
  still not updated.
- The file names stay the same, so a cache in front of the portfolio may show the old card for a
  while. This has not been checked.
- A refresh pull request that was closed without merging is not proposed again with identical
  cards, until the pull request is reopened or the design changes.
- The command writes only to GitHub, so it needs the same permissions as publishing.
