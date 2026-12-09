# 16. Publishing through GitHub's API with a narrow token

Status: accepted, implements the publishing plan of ADR 0009

## Context

DevPulse has to add a markdown file and its images to a private repository that a person owns,
and the result has to be reviewable before it goes live. The worker will run on a server with
no checkout of that repository. GitHub's documentation says a fine-grained personal access token
belongs to one user or organisation, can be limited to chosen repositories, and carries only the
permissions it is given. It also says that for opening pull requests the permissions needed are
Contents and Pull requests, both with read and write access. GitHub names the permission an
endpoint needs in a response header.

## Decision

- Write through the REST API with plain HTTP, as the Gemini adapter does, and not with a
  checkout. A post is one commit built from blobs and a tree on top of the base branch's tree, so
  its markdown and all its images arrive together, and nothing else in the repository changes.
- Use a fine-grained token limited to the portfolio repository, with Contents and Pull requests
  read and write and nothing more. It lives in the git-ignored .env, travels in a header only,
  and is removed from every error message. Errors that come from a missing permission repeat the
  header that names it.
- A branch name derived from the content is the identity of a publication. Asking again for the
  same branch returns the pull request that exists, and a branch left without one only gets its
  pull request, so a retry can never create a second one.
- Failures are sorted as for the analysis provider: rate limited with a wait, unavailable for
  network and server trouble, rejected for the rest. Code too long for eight cards is rejected
  for good, and a browser or image problem is worth trying again.
- A check command proves the token before anything is published. With the write option it makes
  and deletes a throw-away branch. Opening pull requests cannot be tested without making one, so
  the first real pull request proves that permission.
- A files command writes a post's exact files into a folder, as a preview that changes nothing.

## Consequences

The token is tied to a person and expires, so it has to be renewed, and an expired token is
reported as a rejection that says so. A GitHub App would avoid both and suit other users later,
and the client is the only place that would change. Commits made this way are attributed to the
token's owner and are not signed.
