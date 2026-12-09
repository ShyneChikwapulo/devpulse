# 15. The portfolio post format and its images

Status: accepted, implements the publishing plan of ADR 0009

## Context

The portfolio reads every markdown file in src/content/feed and takes title, date, tags, image
and imageAlt from the frontmatter, with no schema check. A post shows its image above the text,
at full width, and shows a time only when the date carries one. Posts are sorted by date, and
nothing hides a post with a future date, so scheduling must live in DevPulse. The site renders
HTML inside markdown. Measured on a real card, a 1600 pixel wide lossless WebP is 140 KB, against
78 KB at quality 90, while the portfolio's own images reach 1.2 MB.

## Decision

- A post is a markdown file whose frontmatter has date, title, tags, image and imageAlt, in the
  order the portfolio's own posts use. The date is the time the pull request is opened, with the
  owner's timezone, because nothing else decides when a post appears.
- Every frontmatter string is written as JSON, which is valid YAML, so a colon, a quote or a
  line break in a title cannot break the file. Tests read the result back with a real YAML
  parser. Line breaks in a title become spaces.
- The title is LeetCode, the number and the title. Tags are LeetCode, the language and the
  problem's topics, without repeats.
- The body is the caption, the approach, the time and space cost in inline code and links to the
  problem and to the solution at the exact commit. The first card is the image. Any further
  cards come first in the body, so they sit directly under it.
- Text written by a model or a person is neutralised: every less-than sign outside inline code
  becomes an entity, so the text cannot add markup. Only a clean LeetCode link is used.
- Cards are lossless WebP, at most 1600 pixels wide and never enlarged. Image files are named
  from the problem and language and carry no date, so a revised card overwrites its images. The
  markdown file name carries the date of the first publication, and a republication has to keep
  the path that was recorded then, or it would create a second post.

## Consequences

Lossless images are about twice the size of quality 90, which is still small beside the
portfolio's own pictures. Because nothing in the portfolio validates frontmatter, DevPulse is
the only guard. A post whose files change after approval needs a new approval, as ADR 0014 says.
