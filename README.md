# Genealogy research skill

A skill that teaches an AI agent to research a family tree carefully: interview the family, search the records, check every parent and child link, and keep a log so no search is done twice.

It was written while building two real family trees. The common failure was one weak link near the bottom that everything else rested on. So every link gets a grade, and a relative's memory never counts as proof until a record backs it.

## Install

**Claude app, no terminal needed:** on this page choose Code, then Download ZIP. Unzip it, zip the `skills/family-lines` folder on its own, and upload that zip in Claude's skills settings. Save the research log Claude writes, and give it back when you start a new chat.

**Claude Code:**

```bash
git clone https://github.com/OrenSegal/genealogy-research-agent-skills.git
mkdir -p ~/.claude/skills
cp -R genealogy-research-agent-skills/skills/family-lines ~/.claude/skills/
```

**Other agents** can read `skills/family-lines/SKILL.md` directly.

## Start

> Use the family-lines skill and interview me to start my family tree.

Have ready the names, towns and rough years you know, and any papers at home. If you already have a tree:

> Use the family-lines skill to audit my tree and list the weakest links.

## What it does not do

- **It does not connect to any archive.** It tells the agent where and how to look. [The archive list](skills/family-lines/references/archives.md) covers the main sites by country and is thin outside Europe, North America and Israel.
- **Many sites will need you.** FamilySearch, MyHeritage and others need your sign-in or block agents. The agent tells you what to search and you send back what you find.
- **It does not replace your judgement.** It tells the agent to ask before adding anyone to your tree and to keep living people off public pages. Check that it did.

Optional extra: [deeper country guides](https://github.com/ItIsCuthNotCup/genealogy-agent-skills) by another author.

## Does it work?

It is not proven to beat an agent without it. On 27 December 2026 we ran two short cases three times each, with and without the skill, on Claude Sonnet:

| Case | With the skill | Without it |
|---|---|---|
| Invented family papers with planted errors | 8 of 8, every run | 8 of 8, every run |
| A real Dutch family in a public archive | 9 of 9, every run | 9 of 9, every run |

Both cases were too easy to show a difference, and the questions hinted at some of the traps. The skill is meant for long projects with many sessions, and that has not been tested. For developers, the test script is `tests/run.py`.

## Privacy

Keep your tree in a private folder of its own, outside this one. Whatever your agent reads is sent to the company that runs it.

## Credit

Built on ideas from ten public genealogy projects. See [ATTRIBUTION.md](skills/family-lines/ATTRIBUTION.md). MIT licence.
