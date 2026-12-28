# The family page

The research is for the family, not for the researcher. A log nobody opens has not told anyone where they come from. Build the page early: it is also the best audit of the data, because a page cannot hide a person with no sources.

## What earns its place

- **A fan chart.** A half-circle from one person outward reads better than a box tree for ancestry, fits on a phone, and makes the empty wedges obvious. Give each side of the family its own colour. Mark an unproven stretch differently (stripes, a dashed wedge, a lighter fill) so nobody reads a guess as a fact.
- **A card per person**: names in every form, the facts with their mark (`d` / `f` / `g`), the source behind each fact, the scans, and a link to the moment in any recording where they are spoken about.
- **The original pages**, with a transcription and a translation beside them. The scan is the authority; the machine transcript is a draft a person corrects.
- **A timeline and a map.** A map with a play control, where the family moves across the years, is the thing relatives actually sit and watch.
- **A confidence mark per person**, visible, not buried in a tooltip. It is derived from the weakest link on their path to the subject, so a well-documented ancestor behind one family-memory link shows as unproven, which is the truth. If the page cannot show that a person is a guess, do not put them on it.
- **An open-questions page**, with an "I know something" control under each question. The questions are the part relatives can answer; some of them will.
- **An empty box you can tap.** If a relative knows who belongs in a gap, let them say so from the page.

## Two audiences, two pages

Build the family page and the research page from **one source file** with markers for which blocks belong to which, so the two cannot drift apart. The research page holds the open points, the drafts of letters, and anything about living people. Only the family page is shared.

## Rules that are not negotiable

- **Living people**: no names, dates, addresses or document numbers on anything shared, unless the owner has ruled otherwise in writing with a date. Generate a shareable export with them stripped, and a validator that fails the build if one leaks.
- **No invented media.** No moving photographs, no cloned voices, no generated images of historical events, no chatbot speaking as a dead relative. Memorial institutions object to invented victims and invented images for good reason, and a family cannot unsee a fake of their grandfather. Show the real scan, the real recording, the real silence where there is nothing.
- **Do not publish a raw machine transcript.** It is wrong in exactly the places that matter: names.
- **Quote testimony only from the transcript file**, with its timestamp, and read the surrounding minutes before you use a line. A sentence pulled out of a filmed testimony can invert its meaning.
- **Do not soften what a source says** because it is hard to read. Cut only what the owner has asked to keep off the page, and keep a list of what was cut and why.
- **Do not identify a person from a face.**

## Build discipline

- One build step produces every page and export from the source file and the data file. Nothing hand-edited downstream.
- The build fails loudly when a quote, a timestamp or a source id does not exist. A silent fallback puts an unsourced claim in front of the family.
- If the page is translated, keep the second language in its own data file and have a check that lists text with no translation and translations nothing uses.
- Scans get heavy fast. When one file passes a few tens of megabytes, move the images out and link them rather than inlining.
- Ask the owner before each update to anything already shared with relatives.

## Showing uncertainty honestly

- Never colour alone for evidence status: it fails for a colourblind relative and prints as grey. Pair it with a label, a pattern or a word.
- On a map: never pin a place you only know as a region to that region's capital, draw unproven points differently from proven ones, and never draw a straight line as a journey nobody recorded.
- Never generate an image that imitates a document or a portrait, for any purpose, including a placeholder.
- Public demo data uses invented families only, never real relatives.

## Drawing confidence

A meter with a word beside it reads better than a percentage, and it cannot pretend to a precision the evidence does not have. Use one bar per grade (A, B, Bf, C, D), filled to the person's **derived** mark, which is the weakest link between them and the subject, not the grade of their own record. Outline the bars for a candidate, hatch them and strike the label through for a disputed person, and mark a contradiction with a sign of its own. Give every meter a text summary a screen reader can read.

A person's page shows the breakdown, not just the verdict: the grade, how many independent sources, how many of those are original records, and the contradictions listed one by one with what each claims, what would resolve it, and whether it is open.

A mystery card carries: the question in one line, its priority, its era and region, **what would unlock it**, where it stands now, and a control for "I have this record" or "I know this". Sort the cards by priority then by generation, and let a relative filter by both. These cards are the part of the page relatives can act on.

## Releasing

- Build the public bundle by **copying an explicit list of approved fields through one function**, never by removing fields from the full record. A whitelist fails safe; a blacklist fails silently.
- Stamp reviewed text with a hash of itself. Any later edit withholds it until it is reviewed again.
- Scan the built output for contact details, identifiers and living relatives' names, and have the build fail rather than warn.
- Block a photograph from publishing until its metadata is stripped.
- Put a relative's submission (a document, a correction, a new person) in quarantine until someone reviews it. A page that writes straight into the tree is a page that will be vandalised, or worse, politely filled with guesses.
- Write the living-status check twice, independently, and compare the two. It is the one check whose failure cannot be taken back.
