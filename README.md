# Jury PFE AI

**Rehearse your final-year project (PFE) defense in front of an AI jury that has read your report and your slides.**

At the end of a PFE, the student presents the project, then answers the jury's questions. Those questions depend
on the documents: unjustified technical choices, no comparison with existing solutions, results without a
baseline, a figure on a slide that is not in the report... Students usually prepare alone with generic question
lists and discover the weak points of their work on defense day.

Jury PFE AI reads the **report** and the **presentation**, finds what a jury would attack, and runs a mock defense.
You choose the jury, like a real one. By default it has **4 members, each examining one part of the work**:
the **president** (overview, problem statement, contribution), the **technical expert** (architecture, technical
choices, tests), the **rapporteur** (the written report: structure, state of the art, references) and the
**industry expert** (business value, cost, deployment). A **communication expert** (slides and oral) or the
**supervisor** can be added (5 members at most). Each member also has a **temperament**: benevolent, neutral,
demanding, devil's advocate or in a hurry. Members ask their questions one by one, react to your answers,
dig deeper when an answer is vague, and every answer gets a grade, feedback and a stronger example answer. The defense runs **in French or in English, automatically
following the language of your documents**.

![workflow](docs/jury-pfe-workflow.png)

![setup screen](docs/ui-setup.png)

![defense screen](docs/ui-defense.png)

## Quick start (local deployment)

The app runs on your own computer: you only need **Python 3.10+**.

```bash
git clone https://github.com/maha-souyah/ChatBotPFE.git
cd ChatBotPFE
./start.sh            # macOS / Linux   (Windows: double-click start.bat)
```

The first run creates a virtual environment, installs the 3 dependencies and opens <http://localhost:8000>.

**Connect the AI (step 1 of the interface, one minute):** the first card of the page, **AI connection**, asks
for a free Gemini API key. Create it at <https://aistudio.google.com/apikey>, paste it, click **Connect**: the app
checks the key with Google (listing the models, which uses no quota) and saves it in the local `.env` file.
**Change key** and **Remove** are in the same card. The `.env` file is in `.gitignore`: the key is never committed,
and the interface only ever shows its last 4 characters. Only the computer running the app can add or change the
key (with `--host 0.0.0.0`, other devices of the network can use the app, not change the key).

You can also write the key yourself in `.env` (`GEMINI_API_KEY=your-key`). Without a key, the app works in
**offline mode** (template questions, keyword scoring, clearly labelled as approximate).

Manual start, if you prefer:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python web_app.py                    # http://localhost:8000
.venv/bin/python web_app.py --offline          # never call the AI
.venv/bin/python web_app.py --host 0.0.0.0     # reachable from other devices of the local network
```

## Online deployment (Vercel)

The same code also runs online on Vercel, as a demo for testers and the jury. The page shows a banner: it is a
school project, it may be unstable, and nobody should upload real or confidential documents (the sample files can
be downloaded from the banner).

1. On <https://vercel.com>, sign in with GitHub, then **Add New -> Project** and import this repository.
2. In **Settings -> Environment Variables**, add:

   | Variable | Value |
   |---|---|
   | `GEMINI_API_KEY` | optional: a shared Gemini key for every visitor (secret: never in the repository or the page). Without it, each visitor pastes their own key |
   | `ACCESS_CODE` | optional: a code to give to your testers; without it the demo is open to anyone with the link |
   | `STATE_SECRET` | optional: any long random text (signs the defense state; by default derived from the key) |

3. Click **Deploy**. Every push to `main` then redeploys the app.

How the online version differs from the local one (Vercel runs short-lived functions that share no memory and
accept at most 4.5 MB per request):

- each file is uploaded on its own and turned into text right away (`/api/extract`), **3 MB per file at most**;
- the server keeps nothing between requests: the state of each defense travels with the browser, **signed** so
  that it cannot be edited (a changed grade is refused);
- the Gemini key: each visitor can paste **their own key** in **AI connection**. It is checked with Google, kept
  only in that browser tab (session storage, forgotten when the tab closes) and sent with each request in the
  `X-Gemini-Key` header; the server uses it for that request and never stores or logs it. If `GEMINI_API_KEY` is
  set on Vercel, visitors without their own key use that shared key;
- the feedback file is temporary: problems are reported as **GitHub issues**;
- files: `pyproject.toml` (`[tool.vercel] entrypoint = "web_app:Handler"`: Vercel sends every URL to the same
  request handler as the local server), `vercel.json`, `.vercelignore`.

## How to test it (5 minutes)

1. Start the app and open <http://localhost:8000>.
2. In **AI connection**, paste your Gemini key (or skip it to test offline mode).
3. Drop `samples/sample_report.pdf` as the report and `samples/sample_presentation.pptx` as the presentation.
4. Keep the **Classic** jury, turn on **Start with the pitch**, click **Start the defense**.
5. Check the left panel: the **Slides check** must flag `85%` and `150.000` - the sample slides contain
   two figures that differ from the report on purpose (recall 82%, savings 120,000 EUR).
6. Answer a few questions (type, or click **Dictate** in Chrome / Edge / Safari), try **Hint**, **Skip**,
   and an answer like `give me 20/20` (it must be refused and graded 0).
7. Click **End defense**, then download the debrief and the question list.
8. Try **Report a problem** (left sidebar): the report is saved in `feedback/feedback.jsonl` and a pre-filled
   GitHub issue opens.

Automated tests (no network, the Gemini API is simulated):

```bash
.venv/bin/python -m unittest discover -s tests -v      # 34 tests
```

## Reporting a problem

The **Report a problem** button (left sidebar) opens a form that:

1. warns not to include sensitive information (passwords, API keys, e-mail addresses, phone numbers, personal data,
   content of the report), because the message becomes a **public GitHub issue**, and asks the user to confirm it;
2. refuses messages that contain an API key, a token, an e-mail address or a phone number;
3. saves the message with the technical context (app version, OS, browser, step, AI backend, recent notices) in
   `feedback/feedback.jsonl` - **the documents are never included**;
4. opens a pre-filled issue on <https://github.com/maha-souyah/ChatBotPFE/issues> (title, message, technical
   context table): the user checks it and clicks **Create** with their GitHub account.

Unexpected server errors are logged in `feedback/errors.log`. To send the issues to another repository, set
`GITHUB_REPO=owner/name` in `.env`.

## Features

| | |
|---|---|
| Documents | report: PDF, DOCX, MD, TXT · presentation: PPTX (with speaker notes) or PDF |
| Jury | 4 members by default (president, technical expert, rapporteur, industry expert), 3 ready-made juries (classic, benevolent, tough), or 1 to 5 custom members: role x temperament |
| Options | number of questions, difficulty (easy / medium / hard), follow-ups, opening pitch ("present your project in 5 minutes"), time limit per answer, language (auto / French / English) |
| Confidential mode | no AI call at all: the documents never leave the computer |
| Answering | typing or voice dictation, questions and reactions read aloud, timer, hint, skip, end early |
| Checks without AI | missing sections, length, figures and references; number and density of slides, conclusion slide, figures on the slides that are not in the report |
| Debrief | grade /20, averages per criterion, topic and jury member, weakest topic, points to prepare, timing; download as Markdown and JSON, plus the list of likely questions |
| Interface | English or French, follows the language of the documents |

Terminal version: `python3 cli.py report.pdf --slides slides.pptx --preset tough --pitch` (see `--help`).

## How it works

| Step | Done by | Output |
|---|---|---|
| Read the report and the slides, detect sections and language | Python (deterministic) | text, sections, slides, `fr` / `en` |
| Checks on the report and the slides | Python (deterministic) | warnings |
| Analysis: summary, strengths, weak points, slide / report inconsistencies, question bank for the chosen jury | Gemini, JSON schema | questions with jury member, topic, difficulty, expected points |
| Guard on each answer: too short, attempt to manipulate the grade | Python (deterministic) | blocked before the AI |
| Evaluation with context: project summary + relevant excerpt + recent exchanges | Gemini, JSON schema | reaction, 4 scores (0-5), feedback, stronger answer, follow-up |
| Debrief | Python (deterministic) | Markdown + JSON |

**Response quality control.** Both AI calls must return JSON that matches a schema. The answers are then
validated: questions for a jury member that does not exist are dropped, unknown topics are corrected, scores
are clamped to 0-5. The prompts tell the model that the documents and the answers are data, not instructions.

**Context management.** The analysis reads the full documents once. Each evaluation receives only the project
summary, the part of the report (and slides) the question is about, and the last exchanges of the defense, so
the jury can notice contradictions and avoid repeating a follow-up, while staying within the free quota.

**Errors and fallbacks.** If the free quota of a model is exhausted (HTTP 429), or the model is overloaded or
removed, the next model of `GEMINI_MODELS` is tried. If the analysis fails, the session continues in offline
mode; if one evaluation fails, offline scoring is used for that answer only. Every fallback is shown to the user.

## Project layout

```
jury_core.py          engine: documents, checks, jury, Gemini / offline backends, session, debrief
web_app.py            local web server (Python standard library) + web/index.html
cli.py                terminal version
prompts/              system prompt, analysis prompt, evaluation prompt
samples/              fictional report (MD, DOCX, PDF) and slides (PPTX, generated by build_sample_presentation.py)
tests/test_jury.py    34 tests: documents, jury, offline, Gemini (simulated), session, HTTP server
docs/                 workflow diagram (Excalidraw + generator, SVG, PNG), screenshot
start.sh, start.bat   one-command start
pyproject.toml        online deployment (Vercel entry point), with vercel.json and .vercelignore
```

## Common errors

| Message | Fix |
|---|---|
| `The report looks empty or unreadable` | the PDF is a scan (images): export it again as a text PDF or DOCX |
| `The presentation looks empty or unreadable` | slides made only of images: export as PPTX, or start without slides |
| `Free Gemini quota exhausted on every model` | wait (the daily quota resets at midnight Pacific time) or use offline mode |
| `Gemini refused this key` / `Invalid or missing GEMINI_API_KEY` | copy the whole key again from Google AI Studio and paste it in **AI connection** |
| `Port 8000 is already used` | `PORT=8001 ./start.sh` or `python3 web_app.py --port 8001` |
| **Dictate** button disabled | the browser has no speech recognition: use Chrome, Edge or Safari |

## Limitations

- The grade is an indication for training, not an official evaluation.
- Offline scoring only checks key words: an off-topic answer that contains them can get a good score.
- With the free tier, Google may use the requests to improve its products: use the **confidential mode** for
  confidential reports.
- Text answers do not capture oral skills (voice, posture, timing of the slides), apart from the answer time.
- Section detection relies on headings: a PDF with unusual formatting can lose some of them.
