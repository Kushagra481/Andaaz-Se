---
name: Andaaz Se
description: The family review page, set like the calendar on the kitchen wall. Print in black and red; the family's own marks in ballpoint blue.
colors:
  ink-black: "#161616"
  ink-grey: "#4a4a4a"
  calendar-red: "#c8191f"
  red-wash: "#fdf1f1"
  ballpoint-blue: "#1f3fbf"
  blue-wash: "#f4f6fd"
  hairline-grey: "#d6d6d6"
  paper-white: "#ffffff"
  frame-putty: "#ece7df"
typography:
  display:
    fontFamily: "Mukta, Nirmala UI, Kohinoor Devanagari, Noto Sans Devanagari, system-ui, sans-serif"
    fontSize: "30px"
    fontWeight: 800
    lineHeight: 1.05
    letterSpacing: "-0.01em"
  date-numeral:
    fontFamily: "Mukta, Nirmala UI, Kohinoor Devanagari, Noto Sans Devanagari, system-ui, sans-serif"
    fontSize: "22px"
    fontWeight: 800
    lineHeight: 1.4
    fontFeature: "tnum"
  her-words:
    fontFamily: "Mukta, Nirmala UI, Kohinoor Devanagari, Noto Sans Devanagari, system-ui, sans-serif"
    fontSize: "19px"
    fontWeight: 800
    lineHeight: 1.15
  question:
    fontFamily: "Mukta, Nirmala UI, Kohinoor Devanagari, Noto Sans Devanagari, system-ui, sans-serif"
    fontSize: "18px"
    fontWeight: 400
    lineHeight: 1.35
  body:
    fontFamily: "Mukta, Nirmala UI, Kohinoor Devanagari, Noto Sans Devanagari, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.4
    fontFeature: "tnum"
  label:
    fontFamily: "Mukta, Nirmala UI, Kohinoor Devanagari, Noto Sans Devanagari, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 800
    letterSpacing: "0.07em"
rounded:
  button: "4px"
  ring: "50%"
spacing:
  gutter: "18px"
  panel: "14px"
  gap: "8px"
  row: "64px"
components:
  button-primary:
    backgroundColor: "{colors.ink-black}"
    textColor: "{colors.paper-white}"
    typography: "{typography.body}"
    rounded: "{rounded.button}"
    padding: "8px 12px"
    height: "48px"
  button-primary-hover:
    backgroundColor: "#000000"
  button-secondary:
    backgroundColor: "{colors.paper-white}"
    textColor: "{colors.ink-black}"
    rounded: "{rounded.button}"
    padding: "8px 12px"
    height: "48px"
  amount-input:
    backgroundColor: "{colors.paper-white}"
    textColor: "{colors.ballpoint-blue}"
    rounded: "{rounded.button}"
    padding: "8px 10px"
    height: "48px"
  calendar-row:
    backgroundColor: "{colors.paper-white}"
    textColor: "{colors.ink-black}"
    height: "64px"
  calendar-row-open:
    backgroundColor: "{colors.red-wash}"
  evidence-panel-checked:
    backgroundColor: "{colors.blue-wash}"
---

# Design System: Andaaz Se

This file is about how the family review page **looks**. The system architecture is in
[DESIGN.md](DESIGN.md), and the product truth is in [../PRODUCT.md](../PRODUCT.md). The one shipped
surface is `andaaz/review_ui/index.html`; its direction contract lives in
`.impeccable/surfaces/andaaz-review-ui-index-html.md`.

## Overview

**Creative North Star: "The Kitchen Wall Calendar"**

The page is set like the dense calendar that hangs in Indian kitchens. The facts are printed in black, and
whatever still needs attention is printed in red. The family member's own marks, a circle round a check or
a corrected amount, go on in ballpoint blue, as if written on the calendar by hand. Each flagged moment of the
cooking video is a dated line: the video time is the date numeral, her words lead, our guess follows, and the
check column takes the pen.

It refuses the generic review queue on purpose: no white cards, no blue primary buttons, no progress bar,
no shadows. Structure comes from black rules, grey hairlines and type weight. Her words are never
translated, softened or shown smaller than ours.

**Key Characteristics:**
- Three inks with one job each: black for print, red for still waiting, blue only for what the reviewer did.
- Hairline grid, no cards, no shadows; corners are square apart from 4px on buttons and inputs.
- Video time set as a big right-aligned numeral, like a calendar date.
- Her words in heavy Devanagari, first in every row and every question.
- Confirming draws a hand-made pen circle; a change gets struck through with the same pen.

## Colors

Printed black and red on white paper, plus one ballpoint blue that belongs to the reader.

### Primary
- **Ink Black** (#161616): all printed text, the 2px header rule, the 1px rule under the table header and
  under an open panel, solid buttons, input borders, focus rings.
- **Calendar Red** (#c8191f): only what still waits for the reviewer: the count in the summary, the time
  numeral of a waiting row, open rings in the table and on the timeline, the filled ring of the open
  row, and save errors.

### Secondary
- **Ballpoint Blue** (#1f3fbf): only marks the reviewer made: the pen circle and tick, the pen strike
  through a replaced guess, the corrected amount, the reviewer's note, the "All amounts checked" line,
  checked rings on the timeline, and the caret and focus ring inside the amount field.

### Neutral
- **Paper White** (#ffffff): the page. The ground is pure white, never cream.
- **Ink Grey** (#4a4a4a): secondary print: rows taken from her exact words, the time label in front of her
  sentence, "Seen in the video", hints, timeline end labels. It is 8.9:1 on white.
- **Hairline Grey** (#d6d6d6): row dividers, the time column's right rule, the timeline bar's bottom edge.
- **Red Wash** (#fdf1f1): background of the open row and its evidence panel while it waits.
- **Blue Wash** (#f4f6fd): background of an open panel that the reviewer has already checked.
- **Frame Putty** (#ece7df): placeholder behind a video picture while it loads.

### Named Rules
**The Three Inks Rule.** Red means "waiting", blue means "you did this", black means "printed". A colour
never takes another's job; if something is neither waiting nor the reviewer's, it is black or grey.

**The Shape Carries State Rule.** No state relies on colour alone: an open ring means waiting, a filled
ring means open now, a pen loop with a tick means checked, a plain grey tick means her exact words, and a
struck-through guess with a blue rewrite means changed.

## Typography

**Font:** Mukta (Google Fonts, weights 400/600/800). One humanist family covers Latin and Devanagari, so her
words and our English share one voice. Fallbacks are Nirmala UI, Kohinoor Devanagari, Noto Sans Devanagari,
then the system sans. Numerals are tabular throughout.

### Hierarchy
- **Display** (800, 30px, 1.05, -0.01em; 40px from 760px wide): the dish name only.
- **Date numeral** (800, 22px; 19px under 420px wide): the video time in the left column, right-aligned.
  It is red while the row waits.
- **Her words** (800, 19px, 1.15): her amount in Devanagari, exactly as she said it. It stays 800 even
  when greyed for exact-word rows.
- **Question** (400, 18px, 1.35, with 800 for her words and our guess): "She said थोड़ा सा for the ghee.
  Is 1-2 tbsp about right?"
- **Her sentence** (400, 18px, 1.45): the transcript line under an open row.
- **Body** (400 or 600, 16px, 1.4): guesses, notes, hints, errors, labels, the finished list. Nothing a
  reader must read is set below 16px.
- **Label** (800, 14px, uppercase, 0.07em): ingredient names in rows. Column headers are 13px, 0.08em.

**The One Body Size Rule.** Anything the reviewer has to read is set at 16px or larger. Rank comes from
weight, case and ink colour, not from shrinking text.

## Layout

- One centred column, max 720px, with 18px side gutters. The same layout serves phone and laptop.
- Header, then the sticky whole-video timeline bar, then the calendar table.
- Table columns: time 76px (64px under 420px), "She said · our guess" flexible, check 56px.
- Rows are at least 64px tall. An open row unfolds an evidence panel in place, indented 86px to line up with
  the text column (14px under 420px).
- The panel's order is fixed: her sentence, the three video pictures, "Seen in the video", "Play this moment
  in the video", the question, then the two buttons side by side.
- The three pictures always sit three across (16:10, 6px gap). Under 600px a visible line says "Tap a picture
  to see it bigger", and tapping one shows it full width above the row (object-fit contain).
- On a 375×812 phone, the dish name, timeline, first waiting row, its evidence, the question and both buttons
  fit on the first screen.
- Breakpoints: 420px (tighter time column and panel indent), 600px (picture hint shown below this), 760px
  (larger header).

## Elevation & Depth

Flat. There are no shadows anywhere. Depth comes only from rules (2px ink under the header, 1px ink under
the table header, under an open panel and above the question; 1px hairline between rows) and from the red
or blue wash behind the open row.

**The Printed Page Rule.** If it would need a shadow to stand out, it needs a rule or a weight change
instead.

## Shapes

- Square corners everywhere except buttons and inputs (4px).
- Circles are reserved for state marks: table rings (26px inside a 30px mark), timeline rings (14px), and
  the hand-drawn pen loop (one authored SVG path, drawn at 38px in the table and 22px on the timeline).
- The change strike is an authored, slightly rising SVG stroke in ballpoint blue. It is cloned across
  wrapped lines and never uses CSS `line-through`.
- The selected thumbnail gets a 3px inset ink outline.

## Components

### Buttons
Printed, plain, large enough for a thumb.
- **Primary** ("Yes, that's right", "Use this amount"): ink black fill, white 16px/800 text, 4px corners,
  48px minimum height. Hover darkens to pure black; disabled drops to 50% opacity with a progress cursor
  and the label "Saving…".
- **Secondary** ("Change amount", "Cancel"): white with a 2px ink border. Hover tints to #f1f1f1.
- **Text button** ("Play this moment in the video"): underlined 16px/600 with a 4px underline offset and a
  44px tap height.
- Focus on every control: a 3px ink outline offset 2px.

### Calendar row
The signature component. It is a table row whose middle and right cells form one full-width button: time
numeral, her words (19px/800), then the ingredient label and our guess, with the mark in the check column.
- **States:** waiting (red numeral, open red ring); open (red wash, filled red ring); checked (pen loop and
  tick in blue, guess in blue); changed (old guess struck in blue pen, new amount in blue); exact words
  (all ink grey, plain grey tick, not a button).
- Hovering underlines her words. `aria-expanded` reports the open state, and a visually hidden phrase gives
  the status to screen readers.

### Pen mark (signature interaction)
Confirming draws the blue loop as one stroke (0.5s, cubic-bezier(.2,.7,.2,1)), then the tick fades in. With
reduced motion it appears already drawn. The matching ring on the timeline becomes a small blue loop.

### Whole-video timeline
A 2px ink line from 0:00 to the video's length, sticky at the top. Each flagged moment keeps its own ring at
its true position, coloured by its own state; rings for the same moment sit 12px apart, side by side. Nearby
moments share one 44px tap area, whose label names each item and its state. Tapping opens the first waiting
amount there.

### Evidence panel and question
Opened in place under its row (see Layout for the order). The question states her words and our guess
outright. An item with no guess shows only "Write the amount".

### Amount input
A 48px field with a 2px ink border and 4px corners. Text, caret and focus ring are ballpoint blue, because
what is typed there is the reviewer's own mark. It is prefilled with our guess, selected. Enter saves and
Escape cancels. The optional note field below it is 16px.

### Finished list
After the last save the page scrolls to "All amounts checked. Thank you." (22px/800, blue) and focuses the
"The recipe now reads" heading. Each line shows the ingredient (600), "she said" plus her Devanagari (16px,
grey), and the amount right-aligned (800, blue if the reviewer checked it).

### States
- **Loading:** three grey skeleton rows in the table's shape.
- **Bad or expired link:** "This link does not work" and how to get a new one.
- **Not found:** "Review not found" with the same guidance.
- **Offline:** "Could not load the review" and to check the connection.
- **Save error:** red 16px/600 text under the buttons, focused and announced.

## Do's and Don'ts

### Do:
- **Do** show her words exactly as said, in Devanagari, at 800 weight, before any English.
- **Do** keep calendar red (#c8191f) for things still waiting and ballpoint blue (#1f3fbf) for the
  reviewer's own marks only.
- **Do** state each question outright, naming her words and our guess.
- **Do** keep all three video pictures visible; enlarge by tap, never hide one behind a swipe.
- **Do** keep tap targets at least 44px (buttons 48px) and readable text at least 16px.
- **Do** save each choice the moment it is made, and keep the reviewer's place: focus the next amount, the
  error, or the finished list.

### Don't:
- **Don't** use cards, shadows, gradients or rounded panels; rules and type carry the grid.
- **Don't** use blue for a primary button or any printed element.
- **Don't** shrink, translate or lighten her words to make room for ours.
- **Don't** rely on colour alone for state; every state has its own shape.
- **Don't** use hidden gestures (sideways swipes, long-press) for anything the reviewer must see.
- **Don't** add a progress bar, kicker label or emoji; the count line and the marks already say where things
  stand.
