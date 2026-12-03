# 2. Modular monolith with a source-independent core

Status: accepted

## Context

The first source is a GitHub repository written by LeetHub-3.0. Other sources, such as LeetSync, a
manual import or a future native connector, are likely. Several publishing destinations and
multiple users may follow.

## Decision

DevPulse is one deployable Python package with separate modules for ingestion, core, analysis,
rendering and publishing. The core only consumes a normalised SolutionEvent that carries the
source, a source event id, the problem, the submission (language and code), provenance and a
content hash. Each connector parses its own source into that event.

A native LeetCode connector is not planned until it is justified. LeetCode has no public API for
submissions, its undocumented endpoints can change without notice, and its terms of service
forbid scraping.

## Consequences

Replacing or adding a source means writing a connector and nothing else. Module boundaries are
enforced by convention and tests, not by network calls between services.
