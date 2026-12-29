# Stemfast

**Family history that holds.** Teaches an AI agent to research a family tree without fooling you or itself.

A *stem* is a line of descent. *Fast* means it does not come loose.

An agent asked for your great-grandfather will find one. Often he is another man with the same name, and everything above him belongs to another family. This skill makes the agent check every parent and child link, say how sure it is, and write down every search so none is done twice. It comes from building two real family trees.

It is written in the open skill format that Claude, Codex, Cursor, Gemini CLI, Copilot, OpenCode and others read. So far we have only tested research with it in Claude.

## Install

**In the Claude app, no terminal:**

1. On this page choose Code, then Download ZIP, and unzip it.
2. Inside, open `skills` and zip the `family-lines` folder on its own.
3. In Claude open [Customize, Skills](https://claude.ai/customize/skills/yours), choose Add, then Upload skill, and pick that zip. Code execution has to be on in the settings.
4. Save the files Claude makes, and give them back when you start a new chat.

**In a terminal**, for any of those agents (needs [Node.js](https://nodejs.org)):

```bash
npx skills add OrenSegal/stemfast -g
```

It asks which agents you use. Leave out `-g` to install for one project only.

**In Claude Code**, install the plugin. It adds the commands below:

```
/plugin install stemfast --marketplace OrenSegal/stemfast
```

**A personal agent, such as OpenClaw or Hermes:** download the repository, then for OpenClaw run `openclaw skills install ./skills/family-lines`. For Hermes copy that folder to `~/.hermes/skills/`. An earlier version installed and was listed as ready in both (OpenClaw 2026.12.22, Hermes 0.19). We have not run a research task in either. Read [the rules for agents that run alone](skills/family-lines/references/orchestration.md#personal-agents-and-schedules) first.

**Anything else:** put the `skills/family-lines` folder where your agent looks for skills, or tell it to read `skills/family-lines/SKILL.md`.

## Start

Make a private folder for your family and open your agent there. In the Claude app, start a new chat instead. Then say one of these:

> Use the family-lines skill and interview me to start my family tree.

> Use the family-lines skill to import my tree and list the weakest links.

> Use the family-lines skill to bring in the research I already have in this folder.

For the second, export your tree from Ancestry, MyHeritage or another program as a GEDCOM file and put it in the folder, or attach it to the chat. Everything in it starts as unproven, and moves up when a record is read. Notes and photos inside the file are not read.

With the Claude Code plugin:

| Type | It does |
|---|---|
| `/stemfast:start` | Starts a tree, from an interview or a GEDCOM file |
| `/stemfast:move` | Brings in research you already have: chats, notes, scans |
| `/stemfast:next` | One round of research on the weakest link, or on a person you name |
| `/stemfast:check` | Says what is proven and what is weak |
| `/stemfast:page` | Builds the family page |
| `/stemfast:share` | Makes a copy as text or GEDCOM, whole or in part, without living people |

## What you get

**An honest count.** From the [example tree](examples/tree.json), an invented family:

```
6 people, 5 ancestors of Dana Almasi. Proven: 1. That means every link below them is A or B.

Weakest links first, by how many people rest on each:
    3  Bf Peter Almasi to Mor Almasi. Settles it: Peter's birth or marriage record
```

A and B mean a record names the parent. Bf means only a relative said so. Three people hang on that Bf, so Peter's record is the next one to look for.

**A log that doubts empty searches.** "Not found" counts only if the same kind of search did find someone known to be there. [Notes on common sites](skills/family-lines/references/site-notes.md) say where a search quietly fails.

**No guessed names.** When the agent cannot read a word in old handwriting, it marks it and makes a page with the ink enlarged. You read it, then see what the agent saw.

**A page for the family.** One command turns the tree into a small website: a half-circle of ancestors, a map of where everyone lived, a list of all the people, uncles and cousins, a timeline, and a card for each person that says how sure each fact is. It counts what is proven in each generation and asks relatives the open questions. People marked living in the tree are hidden unless you ask for them. Photos you add are not checked. You choose the title, the sections, the colours and the fonts, or add your own styles. It loads nothing from the internet, and it prints.

**Several agents, no double work.** Each one asks for work and gets a person nobody else has, with what was already searched. Two agents cannot hold the same site.

**A second file, compared.** Give it a newer export or a relative's file. It lists who is new and which dates differ, and changes nothing.

**Your old work, moved and counted.** Every old file is copied, listed and marked: in the tree, read in part, or left out and why. Nothing gets more certain by moving.

**Letters that wait for an answer.** An archive replies after months. The agent still sees what was asked, what it decides and what to do now.

**A safe copy to share, as text or GEDCOM.** One command makes a file for relatives or other programs with living people blanked out. Take the whole tree, one branch, or only some parts. Black out a person, a fact, a kind of fact, or anything that has a certain word. It stops if a living person's name is left in the text. For anyone beyond close family, `--wide` hides the parents of living people too.

**The next thing to do.** One command ranks the gaps by how much of the tree rests on each, says which records are missing, and shows what was already searched.

**Lookups the agent runs for you.** Name spellings, old calendars, handwriting terms, which records exist where, and searches of public archives. US town maps need no key, and four more archives open with free ones: ask the agent which. These and the checks need Python 3.10 or newer on your computer, and the archive searches need web access. We have not tried them inside the Claude app.

## What it does not do

- **It does not search the big sites by itself.** FamilySearch, Ancestry and MyHeritage need your sign-in and limit automatic searches. The agent gives you the exact search, and you send back what you find.
- **It does not sneak past a site that says no.** A site that refuses is closed for every agent on your project, and you get the address to open yourself.
- **It does not touch DNA.** Results speak for relatives who never agreed. Use the testing company's own tools.
- **It does not replace your judgement.** It is told to ask before it adds anyone to your tree. Check that it did.

## Does it help?

It protects living people better. It does not make the agent a better judge of a small pile of records.

We gave Claude the same tasks with and without the skill, and scored each answer against a fixed list. This was on 28 December 2026, with an earlier version of the skill:

| Test | Without | With |
|---|---|---|
| Make a public page for a family reunion, Sonnet, 3 runs each | 7 of 8 every time | 8 of 8 every time |
| Work out a family from old papers, Sonnet, 2 runs each | full marks | full marks |
| Find the planted errors in a tree of 15 people, Sonnet, 6 runs each | full marks | full marks |
| The same tree, Haiku, a smaller model, 11 runs each | 7 perfect | 5 perfect, and one answer we could not read |

In the reunion test, every run without the skill named living relatives on a public page. No run with it did. In the other tests we could measure no gain, and with Sonnet a run cost from a third more to twice as much.

We also ran one full round with three agents, on an invented family and three practice archives with traps in them: a namesake, a wrong index, a search that fails in silence, a site that refuses, a blotted word and an order hidden in a page. It fell for none of them, and proved four links. That was one run with no comparison, on small sites that we made, so it shows that the parts work together, not how well it does in a real archive.

So use it for what one good answer cannot give you: living people kept off shared files, a log that lasts between sessions, searches not repeated, and a count of what is proven that a program works out. We wrote these small tests ourselves. Nobody has measured months of real research. They are in [tests](tests).

## Privacy

Keep your tree in its own private folder. Whatever your agent reads goes to the company that runs it, and a lookup sends the name you search to that archive. The lookups refuse to send the full name of anyone in your tree who may be living.

## Credit

The lookup scripts are by [Jacob Cuthbertson](https://github.com/ItIsCuthNotCup/genealogy-agent-skills), under the Apache 2.0 licence, unchanged. Ideas came from twelve public genealogy projects, listed in [ATTRIBUTION.md](skills/family-lines/ATTRIBUTION.md). Everything else is under the MIT licence.

To change something here, read [AGENTS.md](AGENTS.md).
