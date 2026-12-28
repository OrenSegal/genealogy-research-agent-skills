# For agents

**Doing family research?** Read `skills/family-lines/SKILL.md` and follow it. Keep the family's files in their own private folder, never in this repository.

**Changing this repository?**

- The skill is `skills/family-lines/`. It must work when that folder is copied alone, so nothing in it may depend on files outside it.
- Plain words, short sentences. One rule lives in one place; other files point to it.
- Every name and record here is invented. Real relatives, living or dead, never go in, not even in a test or a search example.
- `skills/family-lines/scripts/vendor/` is other people's work under its own licence. Do not edit it. Put rules in `scripts/lookup.py`.
- `scripts/page.html` loads nothing from outside and puts every name in as text. After changing it, open the page of `examples/tree.json` wide and narrow.
- After changing the vendored scripts or the `APIS` list, run `python3 tools/catalog.py`.
- Test: `python3 -m unittest discover -s tests`. It takes about ten seconds and opens no site.
- New idea from another project? Read its licence first and add it to `ATTRIBUTION.md`.
