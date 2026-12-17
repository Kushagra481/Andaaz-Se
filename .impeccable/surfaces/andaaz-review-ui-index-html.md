---
version: 1
slug: "andaaz-review-ui-index-html"
primary_target: "andaaz/review_ui/index.html"
related_targets: []
---

# Review page (andaaz/review_ui/index.html)

Scope: the one page where a family member confirms or corrects the flagged (vague) amounts in a recipe generated from the cook's video. Served locally (`python -m andaaz review`) and by a Lambda function URL; same JSON API (`/api/review`).
Mode: Operate.
Audience: family member of the cook, often older, phone first (from the review email), sometimes laptop.
Job: check every flagged amount against the video evidence; confirm or change; save. Only flagged amounts are editable.
Constraints: English interface; her words always shown exactly, in Devanagari. No login (cloud token in URL fragment, sent as X-Review-Token). Vanilla HTML/CSS/JS, no build step, no external scripts. Large touch targets, high contrast.
Open decisions: multi-reviewer conflicts (last write wins).

## Direction contract

THESIS: The review page is the kitchen wall calendar: the recipe's facts printed in black and red, the family's own confirmations added in ballpoint blue, as if circled on the calendar by hand. It refuses the SaaS review queue (white cards, blue primary buttons, progress bar).

OWN-WORLD: White page; ink black #161616 for print; calendar red #c8191f only for what still needs attention; ballpoint blue #1f3fbf only for marks the reviewer made. Black 1-2px rules and #d6d6d6 hairlines carry the grid; no cards, no shadows, no radius beyond 4px on buttons. Mukta (Latin + Devanagari) throughout, heavy 800 for times, the dish name and her words; tabular numerals. Marks: open red ring = waiting, blue circle with tick = confirmed, struck estimate with blue rewrite = changed.

STORY: The reviewer opens the link, reads the dish and how many amounts wait, sees the whole video as a timeline with each flagged moment ringed. Each waiting row opens in place with three frames, her exact sentence, what the vision model saw, and two choices. Confirm circles the mark in blue; Change strikes the guess and takes her correction. Each choice writes back at once; the page ends on "All checked" with the finished ingredient list.

FIRST VIEWPORT: Dish name (30px/800) and a one-line count; the video timeline strip (0:00 to end, red rings, current moment filled, blue for checked); the calendar table: right-aligned big time numeral column, "She said · our guess" column, check-mark column; the first waiting row expanded inline with frames, sentence, "Seen in video", and the two buttons in thumb reach. Each choice saves the moment it is made (no separate save step), so closing the tab never loses work; a failed save shows its error under the buttons.

FORM: grounded direction "Kitchen calendar", position 5 of 7 in the re-roll round's grounded list (re-roll 1). seed:e4f8f0f5cbcd0768

FINISH: "unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance"

Raises kept from declined challengers: evidence keyed beside its amount by the same time (centre-rail); right-aligned tabular times, fixed row rhythm (j-card); one body size, rank by weight/case/colour (timetable); no chrome, rules and type carry the grid (metro tiles); whole-video timeline with the current moment emphasised (transit diagram); status by shape as well as colour (emission rail).
Signature interaction: confirming draws the blue ballpoint circle round the mark (a short stroke animation, instant under reduced motion), and the matching ring on the timeline turns blue.
