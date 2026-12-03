# 8. Rasterize with Playwright, fall back to an installed Chrome, and take code colours from the reference

Status: accepted

## Context

ADR 0005 chose Playwright for rendering and a Tokyo Night style for highlighting. Building the
renderer changed three things.

- The development machine is an Intel Mac on macOS 12. Playwright's bundled driver does not start
  there, because the system C++ library lacks a symbol that newer Node runtimes need. Playwright's
  documentation lists macOS 13 or later as the minimum. An installed Google Chrome does work in
  headless mode.
- Headless Chrome prints the page or writes the screenshot correctly, but on this machine its main
  process does not exit by itself afterwards.
- The reference design has its own palette, which is not Tokyo Night.

## Decision

- Rasterizing sits behind a small interface with two implementations, chosen by name or by the
  DEVPULSE_RASTERIZER environment variable. Playwright is the default and is used in CI, in
  containers and in production on Linux. The Chrome implementation drives an installed Chrome
  through its headless command line and exists for development machines where Playwright cannot
  run.
- Both implementations refuse to produce an image unless the bundled Fira Code font has loaded,
  which the card reports through a data-fonts attribute, and unless the result is exactly 2160 by
  2160 pixels.
- The Chrome runner writes output to files, polls for completion (a complete DOM dump, or a
  screenshot whose size has stopped changing), and then terminates the whole process group.
  A timeout is an error.
- Code colours come from the reference design and live in one Theme object. Pygments only
  classifies tokens, and the Tokyo Night style from ADR 0005 is not used. The palette was
  estimated by eye from the reference image and is expected to be tuned.

## Consequences

- Development on older macOS versions works without changing the production path.
- Headless Chrome briefly shows a window on macOS.
- The two rasterizers may differ slightly in anti-aliasing, so golden-image tests must use one
  rasterizer, the Playwright one in CI.
- The Chrome implementation depends on command line behaviour that Chrome may change, so it stays
  a development convenience and not a production path.
