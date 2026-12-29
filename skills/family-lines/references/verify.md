# Attacking a link, and auditing a tree

An agent asked to find a parent will find one. Verification is a separate job, done with the opposite intent: try to break the link you just made.

## The proof standard, and who does each part

Genealogists use one test, the Genealogical Proof Standard. It has five parts, and a line is proven only when all five are met.

| Part | Here |
|---|---|
| 1. Reasonably exhaustive research | The log, the control search, and "When you may call a line proven" below |
| 2. Complete, accurate citations | A source on every fact and link. `family.py check` refuses one without |
| 3. Analysis and correlation | The checklist, and "What counts as one source" |
| 4. Conflicts resolved | `doubts.md`: both versions, which is stronger, and why |
| 5. A written, reasoned conclusion | `why` on the link. For a C that became B, a paragraph in the log that a stranger could check |

A program can check 2, and part of 1. It cannot check 3 to 5. A clean `check` means the form is right, not that the tree is.

## The checklist

Run this before a record gives a link A or B.

Every link answers two questions. **Does the record say X is the child of Y? And is this X ours, or someone with the same name?** Grade the link by the weaker answer. Most wrong links fail on the second.

**Identity**
- Two independent details besides the names agree across both records: town, trade, street, age within reason, a witness name, a neighbour, a ship. Count only what stands in both records, never a detail copied from the tree. Two copies of one document are one detail.
- The candidate did not die as a child, or marry someone else.
- Two people fit equally well? Connect neither. Write both in `doubts.md`.
- Namesakes: how many men of that name and era lived in that town? Search the index for the name alone and count. If you cannot say how many there were, the identity is not clear, and the link is C.
- You can say what would prove the link wrong, and you looked for it. Write it with the link.
- The record names the parent **as the parent**. A census household that states no relationships names people who lived together, not a family.

**Sequence**
- Mother's age at the birth: under about 13 or over about 52 means something is wrong: a generation skipped, a grandmother raising a grandchild, an adoption.
- The father was alive nine months before the birth; the mother was alive at it.
- Siblings less than nine months apart are two different families, two mothers, or a misread year.
- Marriage before the first birth, or a reason why not.
- Ages that imply a child was born when the parent was a child.

**Paper**
- Was the image opened, or only the index? Index transcriptions carry wrong dates, wrong given names and silently dropped parents.
- Were the siblings' records read? They name the same parents and catch the wrong-family error.
- Do two records contradict each other on the parent or the identity? Until that is explained, the link is C at best.
- Is the only evidence an online tree? Then it is D, however many trees agree: they copy each other.

## Never reject on a date alone

Dates disagree by years as standard: stones, indexes, immigration papers and family memory all drift. A date conflict lowers confidence; it does not disprove.

Before rejecting any candidate:
- **Read the margins and the whole opening.** Later hands add marriages and deaths in the margin of a baptism, decades after the entry. The note that proves the identity is often not in the entry itself.
- **Re-read enlarged.** Names read at thumbnail size are wrong often enough that a rejection based on one is worthless. A given name read at small size can turn out to be a different name; a clerk can correct a surname years later; one man can sign his name several ways across his life.
- Reject only on a different named parent in an original record, a different town of birth in two originals, or an impossible sequence.

## The known-hit test

Before writing "not there", search for something you know is there in the same index with the same kind of query. If the control fails, your search is broken and your zero means nothing. Log it as *partial*, not as nothing. Keep a known control query per site in the source index.

## Auditing a tree that already exists

Do this once early and then after every large growth spurt. It is unpleasant and it is the highest-value hour in the project.

1. For every person, list the records actually cited: birth, marriage, death, or none.
2. For every link, assign A, B, Bf, C or D honestly from what was opened, not from how confident the file sounds.
3. Add the **holds** column: a link holds only if every link below it is A or B. Compute the proven generation count from that.
4. Report the count of people whose place in the tree depends on an unproven link. Expect it to be most of them.
   `scripts/family.py check` does steps 3 to 5 from `tree.json`.
5. List the few links that carry everything, and treat them as the project's whole priority.

The usual finding: almost the entire tree hangs on a handful of links, in the recent generations, that rest on nothing but what the family said, grade **Bf**. Those are not an embarrassment: they are the work queue. Rank them by how many people depend on each, and fix the ones nearest the subject first; a nineteenth-century line is worth nothing if the link to the great-grandparent is unproven.

## Reading old handwriting

- Transcribe what is written, not what you expect. Keep the original spelling in the log alongside the normalised name.
- **Never fill in a word you cannot read.** Mark it in the line: `[?]` one letter, `[?Kempen]` a doubtful word, `[Kampen|Kempen]` two readings, `[illegible]` nothing. A likely surname or village is the easiest thing to invent.
- **A name, place or date with an open mark cannot carry an A or B link.** Give it to the owner: `scripts/readings.py add`, then `sheet`. The page shows the word enlarged and its whole line, and asks what they read before it shows your readings. Record the answer with `settle` and the reader's name. "Illegible" is a good answer.
- For a table, cut out the entry with the column headings and one row on each side. A row read alone slips into its neighbour.
- Learn the scribe's own letterforms from the same page: find a word you are sure of and compare letters against it.
- Latin abbreviations, local month names, and double-dating at new year all mislead; so do pre-printed forms where the clerk wrote in a different column than expected.
- Record the archive, film, book, page and act number at the moment you read it. Reconstructing a citation later is expensive and often impossible.

## What counts as one source

A copy, an index, a mirror site, a reprint, a transcription, a second reading of the same image, and the same informant telling you twice are **one source**, not several. Group evidence by the originating document before you count it. Two record types created by different authorities are worth more than ten derivatives of one.

Classify each piece three ways and keep the three apart:
- **Source**: original, derivative (an index or transcript of it), or authored (a book, an online tree).
- **Information**: first-hand (the informant was there) or second-hand. Identify who the informant was: the signer, the doctor and the clerk are often not the person who supplied the facts.
- **Evidence**: direct (it answers the question), indirect (it constrains the answer), or negative (its absence means something, but only if the set really covers that place and year).

Grade **per claim, not per record**. One record can be strong evidence for a date and worthless for a parentage.

## More ways a link breaks

- A **blank parent field** is not "unknown" and not a denial. Record it as blank.
- A **patronymic or a surname** is a hypothesis about a father's name, never a named parent. Do not create a person from it.
- **The birth record names no father**, and a man is named only later: C at best, until an independent record supports him. A later husband may not be the father, and a later wife may not be the mother of the older children.
- **The line reaches a noble, a king or a celebrity.** Stop and attack it link by link, from the subject up. Never start from a famous person and work down.
- **A clan book or a recorded oral genealogy** is an authored source: B at most for the generations close to when it was made, C for the older ones.
- A guardian, a later marriage, or a shared household does not establish parentage. Record the tie as the record states it: birth, adoptive, step, guardian, household.
- **Children are named after children who died.** Before accepting that two records are one person, search the death register for the birth year and the two years after it.
- For siblings, prove **each** shared parent. Compute cousin terms from the chain of parent-child links, never from ages or from position on a chart.
- **Brothers and sisters registered in one year** are more often a late registration of the whole family than twins. Look for the real dates elsewhere.
- **Death papers made by the Nazi authorities** can give a false date or cause. Look for a source that does not come from them.
- Two records whose implied birth years are more than about ten years apart are usually two people, but a gap alone proves nothing either way.
- **Before searching, predict which result would favour which candidate.** A trait both candidates share favours neither, however satisfying it feels.
- Do not trust a site's own match score, confidence bar, or "47 researchers agree".
- Never state confidence as a percentage. Use the grades.

## Numbers that should stop you

Treat these as flags to investigate, not as proof of error: a parent under about 13, a mother over about 52, a father over about 85, a marriage under about 12, a lifespan over about 110, a gap of under nine months between siblings, a birth more than a year after the father's death (nine months plus a margin for a wrong date).

## Dates

Keep the precision the record gives. Never fill in a missing month, never average two conflicting ages or years, and keep an estimate visibly separate from a recorded value with the inputs it was computed from. Recompute estimates after any correction; a calculation is not a source.

Watch for: Julian against Gregorian, feast days used as dates, Latin `7br`–`10br` meaning September to December, baptism or registration date standing in for birth, and Hebrew dates beginning at sunset so that two Gregorian days are possible.

## Corrections

**You do not correct an original record.** It says what it says. When it disagrees with other records, keep its words, write the conflict in `doubts.md` with both versions, and say which is stronger and why. An explanation that fits everything is still a guess until a record supports it. For a public tree, give the owner the evidence. They decide whether to write to its author.

A correction keeps both readings, with the date and the reason, and then **re-checks every person, search and export that depended on the old one**. A later amendment written on a record is part of that record, not a second source.

## When you may call a line proven, and when you may call it dead

A **link** is proven at A or B. A **line** is finished when every relevant record type has been searched or logged as lost, closed or not filmed, and at least two record types created by different authorities agree. These are different claims: a proven link can sit on a line nobody has finished. The test of a finished line: you can name the exact record that would take it further, and say why you cannot read it now. It is lost, closed, not online, or waiting for the owner.

When the work stops, tell the owner: how many generations and people are proven and who is the oldest; what was disproved; the best stories, each with its source; and the next five steps, the likeliest first.

**Dead end** needs at least five materially different avenues tried, not the same search five ways. Until then the status is "unknown", not "dead end". And say which you did: stopped because the search was complete, or stopped because of cost and time.

When a line stalls, work in this order: re-read what you already hold; build a timeline and look for gaps and overlapping namesakes; the associates; the siblings; a wider place; a wider span of years; other record types; other name forms.

## The blind second read

A reader who knows which answer is wanted tends to find it. The second reader therefore gets the image and a neutral question ("whose son is this, and what is the surname in line 4?"), never the hypothesis, and preferably has no history of the question at all. Pages everyone had accepted turn out, read blind, to say something else.

Not every change needs one. These do: a parent link added, removed or re-kinded; two people merged; a source replaced; an alias removed; a line declared closed; anything already marked disputed.

How to run it so it means something:

- Copy the scans into the reader's folder under **neutral, shuffled filenames**, with metadata stripped, and keep the name key outside that folder. A filename like `almasi-1884-bodrogfalva.jpg` has already told the reader the answer.
- The reader sees **only the images and a neutral question**. No proposal, no report, no expected name, no first reading, no hypothesis.
- The reader returns: the locator, a **verbatim transcription in the original language** (abbreviations, strike-throughs, margins and doubtful letters all marked), and then a translation. Transcription first, interpretation second.
- Bind the review to the exact text it reviewed (a hash of the proposal works). Editing the proposal afterwards voids the review.
- The reviewer is never the author. Prefer a different model, and at minimum a session with no history of the question.
- A review with placeholders or unresolved markers left in it has not passed.
- If two readers disagree, look at the image yourself. Never settle a reading by majority vote.

A blind read by a model from another provider sends family images to that provider. Get the owner's approval for that, by name, before the first one; without it the second reader is a fresh session of the same model, which is weaker but allowed.

## Auditing accepted links after the fact

Separate from reviewing a new link: periodically test whether your own "proven" bar is real.

1. Draw a **random sample** of links already graded A or B, about ten. Record the list and the seed. Never swap out an awkward one.
2. Give each to a reader blind, as above: neutral filename, neutral question.
3. Compare only **after all readings are in**. Each comes back confirmed, corrected, lowered (the record does not actually name the parent) or escalated (it names a different parent).
4. **If more than one in ten fails, the rule is too loose, not the sample unlucky.** Tighten the grading definition and resample.
5. The audit is void if the session that built the tree did the reading, or if any reading was changed after the comparison.

## Separating two people of the same name

Build one table of **every** record bearing that name in that place and era, including the ones that do not fit your person. Then:

- Find the impossibilities first: two events in two places on one day, a burial before a later signature.
- Find the anchors: land, a spouse's name, a signature's hand, the same witnesses, the same address, the same trade.
- Leave rows **undecided** rather than assigning them. An undecided row is information; a wrongly assigned one is damage.
- Where two people really are distinct, record "not the same person as" on both, so a later session does not merge them.
- "Senior" and "Junior" in a record often mean older and younger of that name in the town, not father and son.

Keep a **namesake registry**: who was ruled out, what their own proven identity is, and why they are not ours. A candidate with no registry entry gets re-argued forever.

Every competing hypothesis must name **the test that would tell the versions apart**. A hypothesis with no discriminating test is not research but a preference.

## Closing and reopening

A line that cannot move gets **shelved**, not closed, with the reason (nothing survives, the next step is offline, the online sets are exhausted) and the condition that would reopen it. Changed conclusions are written as a new line with a `supersedes` pointer naming the old one, the date and why, never by editing the old line away.

## Named failure modes

Watch for these in your own reports and in other sessions':

- **Confirmation reported as discovery**: a second record for a family you already had, announced as a new find. Ask of every find what it adds that you did not know.
- **Activity reported as a result**: "searched extensively" with no coverage and no finding.
- **Unstated coverage**: "nothing found" without saying what was actually read.
- **Stale overwrite**: a data file rewritten from a copy loaded before someone else's change.
- **Spelling coincidence read as kinship**: a similar surname treated as a relationship.
