---
name: bmo-doc-design
description: Engineer-reference design criteria for human-facing documents and artifact pages (HTML or Markdown). Use when writing or restyling an explainer, investigation/design doc, or artifact page (not repo READMEs or agent docs).
---

# Document design

Every document is an **engineer reference**: a page a busy engineer opens cold, scans, and leaves knowing what happens, where, why, and what to do next. Aim for full clarity at good-enough accuracy: a page that is right but hard to follow has failed.

These are criteria, not a template. The page's shape follows its content. When a skill ships its own layout for its kind of page (`bmo-pr-brief`'s brief, for example), use that layout and apply these criteria inside it.

## 1. Content: answer the reader's questions in order

Lay the sections out in the order the reader asks, keeping only the questions this topic raises:

1. **Data model:** where the data lives and what each stored value means, so later words like "saves" or "path" are unambiguous. Put it first whenever the topic involves stored data.
2. **Baseline:** what happens today, traced through one concrete example.
3. **What changes or breaks,** and at which step or component.
4. **Why.**
5. **Every affected path,** not only the one that was reported.
6. **Options or the fix,** each compared against the baseline, which is shown and marked as current.
7. **Open points:** what the reader decides or does next.

Define each technical term in one plain phrase where it first appears.

## 2. Hierarchy

- **Header:** the title plus one **headline**, a sentence of at most 20 words stating the takeaway. The content starts right after it.
- **Headings state the point** as a sentence ("Uploads overwrite the stored path"), so the headings alone read as a summary.
- **Each body section is a heading plus a picture** that carries its meaning, with at most one short caption line. Text labels the picture.
- **Zoom in:** the first picture shows the whole system at low detail, and later sections each zoom into one part.
- **Detail goes last,** in collapsed `<details>` (or a final "Details" section in Markdown): code, identifiers, file paths, logs, draft messages.
- **One plain list,** in the final open-points section, at most 4 short bullets.

## 3. Pictures

- Pick the picture the content needs: a flow or sequence for steps across actors, before and after for a change, a table for comparing options, and **real screenshots** for anything on screen (both sides of a comparison, desktop and phone, with labelled boxes on the components in question).
- Each box or label reads alone to a cold reader: a bold plain phrase plus at most one plain sub-line. When short and clear pull apart, clear wins.
- For HTML pages and diagrams, render and visually inspect the output before publishing. Fix overlap, crowding, and text that overflows a shape.

## 4. Colour

- **Colour is meaning.** Pick a few meanings (one hue per issue or actor, plus works / risky / fails), give each meaning one hue across the whole page, and keep everything else neutral grey.
- A one-line **colour key** of small chips sits right under the headline.

## 5. Tone: report, never pitch

The page reports: plain facts, concrete counts and trade-offs, and the decision left to the reader. Apply the hard bans and direct, KISS, DRY register of [`../bmo-tone/SKILL.md`](../bmo-tone/SKILL.md) (keeping the reporting voice and page layout defined here).

A pitch is the page selling itself or the work. Its markers, each replaced by the content it stands in for:

- Hero strips, big counters, "N things to know" headings and step badges: the headline and point-stating headings carry the message.
- Fact or summary cards and legend boxes: the picture plus the one-line colour key carry it.
- Lead paragraphs, benefit-selling openers and celebratory wrap-ups: the page opens on the headline and ends on the open points.
- Side-by-side code panels and prose blockquotes in the body: they move to the details at the end.

## Done

Before publishing, every check holds:

- The headline is one sentence of at most 20 words, and the headings plus pictures alone tell the whole story.
- Every body section (outside open points and details) is a heading plus a picture, with at most a one-line caption.
- When comparing options or fixes, the baseline appears first, marked as current.
- Where colour is used, each hue means one thing and the colour key under the headline lists every hue used.
- Code, identifiers and paths appear only in the details.
- For HTML pages and diagrams, the rendered output was visually inspected (or noted as unrendered if no renderer is available).
