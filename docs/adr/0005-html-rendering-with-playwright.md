# 5. Render post images from HTML and CSS with Playwright

Status: accepted, amended by ADR 0008 (rasterizers and code colours)

## Context

The reference design uses a code panel with font ligatures, rounded corners, shadows and a grid
background. A model asked to draw code can distort or invent text.

## Decision

- Images are rendered from Jinja2 HTML and CSS templates in headless Chromium through Playwright.
  Pillow cannot render ligatures.
- Code is tokenised with Pygments, using a Tokyo Night style to match the portfolio.
- Backgrounds and algorithm motifs are generated procedurally from tokens and tags. Difficulty
  changes the accent colour and motif. Image generation models are not used at first.
- The rendered text must equal the author's source after normalisation: trailing whitespace is
  stripped and blank lines at the start and end are trimmed. A test enforces this.
- Long solutions are cropped to the core function or split across several images.
- Each post renders PNG for LinkedIn, which accepts JPG, GIF and PNG, and WebP for the portfolio,
  which stores feed images as WebP.

## Consequences

Templates are easy to iterate on and visually consistent. The container needs Chromium.
