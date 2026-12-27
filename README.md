# AutoScreen Option 4: local models read, Python decides

Start with **SETUP.md**. This is the final design, chosen from three trials on 27 December 2026.

| File | For | What it does |
|---|---|---|
| `SETUP.md` | You | Starting the project, what to copy from Options 1 and 2, build prompts, checkpoint, acceptance test |
| `CLAUDE.md` | Claude Code | Project brief and constraints, loaded every session |
| `config/settings.yaml` | You and Claude Code | Server address, models, image sizes |
| `config/prompts/` | Claude Code | The prompts sent to the models |
| `config/reference/degree_classes.yaml` | Committee | Accepted degree classes, to be confirmed |
| `docs/specs/00-pages-and-images.md` | Claude Code | Files to upright page images |
| `docs/specs/llm-client.md` | Claude Code | Talking to Ollama safely |
| `docs/specs/01-first-reading.md` | Claude Code | First reading, with the route for Arabic pages |
| `docs/specs/02-second-reading.md` | Claude Code | Blind second reading of every page |
| `docs/specs/03-cross-check.md` | Claude Code | Checks, comparison and confidence |
| `docs/specs/04-rules.md`, `criteria-catalogue.md` | Claude Code and committee | The Option 1 rules |
| `docs/specs/05-results.md` | Claude Code | Reports and committee review |
| `docs/specs/06-evaluation.md` | Both | Trial results, scoring, acceptance test |
| `docs/specs/data-model.md` | Claude Code | Shared data models |
| `docs/open-questions.md` | Committee | Points the announcements leave unclear |
| `docs/source/` | Claude Code | The announcements and criteria files |
| `server/Modelfile` | You | Builds the OCR model in Ollama on the server |
| `tools/check_ollama.py`, `tools/score_trial.py` | You | Server check, and the scripts used in the trials (with the trial prompts) |
| `.claude/settings.json`, `.gitignore` | Claude Code and Git | Keep applicant data out of Claude Code and out of version control |
