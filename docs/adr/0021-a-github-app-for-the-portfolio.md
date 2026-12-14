# 21. A GitHub App for the portfolio

Status: accepted, replaces the token of ADR 0016

## Context

The portfolio was reached with a fine-grained personal token that expires, and a pull request
opened with it is authored by the owner, so GitHub sends the owner no notification. GitHub
documents how an app signs in: a JWT signed with the app's private key using RS256, an expiry of
at most ten minutes, an issue time a minute in the past to allow for clock drift, and the app's
client id as the issuer, which is traded for an installation token.

## Decision

- The portfolio is reached through a GitHub App that is installed on that one repository with
  Contents and Pull requests read and write. A token is made for each run, limited to the
  repository and to those two permissions, kept until five minutes before it expires and made
  again after that. Nothing has to be renewed by hand.
- The portfolio client asks a credential source for a token on every request, so a token that
  was renewed is picked up at once. A fixed token is one kind of source and still works.
- The app wins when it is configured, and a half configured app is an error and not a silent
  fall back. The private key is given as text in CI and as a file locally. Every token and JWT
  that was made is removed from messages, and the key is never part of a message.
- Pull requests are authored by the app, so the owner can be notified by watching the
  repository for pull requests.

## Consequences

The private key is the one secret that matters. If it leaks it must be deleted on the app's page
and replaced. Commits made through an installation token are attributed to the app and are not
signed by the owner.
