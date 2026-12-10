# 17. Publications and the publishing flow

Status: accepted, implements ADR 0009 and uses ADR 0016

## Context

A pull request has to carry the exact content that was approved, a failure half way must never
produce two pull requests or lose posts, and the build minutes of the portfolio's host are
limited. A post can be revised after it was approved, and the image files of a post are named
without a date, so publishing a revision of a live post as a new post would overwrite the images
of the old one.

## Decision

- A publication is one pull request. It is saved first with the status opening, together with a
  snapshot of each post's event and analysis, and its posts become publishing in the same
  transaction. Only then is GitHub called. Opening is repeated safely until it works: a pull
  request that already exists for the stored branch is found first, a branch left without a pull
  request only gets its pull request, and the files are rebuilt from the snapshots. A failure
  leaves the publication opening and the next publish run finishes it before anything new starts.
- The branch is derived from the day and the publication id and then stored, so a retry never
  computes a different one.
- A merged pull request makes its posts published. One closed without merging makes them ready,
  so nothing is published again without a fresh approval. A post that was revised while its pull
  request was open goes to received instead, to be analysed again.
- One publication may be opened per local day, and never more than three even when forced,
  which protects the host's monthly build minutes. A publication that was abandoned does not
  count. A publication whose pull request was never opened can be abandoned and frees its posts.
- A post whose code cannot be shown on eight cards is marked failed and reported. A post that
  was published before is left out and reported, because updating a published post in place is
  not supported yet. Doing it needs the earlier markdown path and date to be reused.

## Consequences

Nothing detects a merge until sync runs, so posts stay publishing until then. A scheduled job
will run publish and sync. A revised post whose pull request merged goes to received and needs
its analysis queued again.
