#!/usr/bin/env python3
"""
Jury PFE AI - terminal version.

  python3 cli.py samples/sample_report.md                 # interactive mock defense
  python3 cli.py report.pdf --slides slides.pptx --questions 8 --difficulty hard
  python3 cli.py report.pdf --preset tough                # or --jury president:demanding technical:challenging rapporteur:neutral
  python3 cli.py report.docx --export-questions questions.md   # only the list of likely questions
  python3 cli.py report.pdf --offline                     # without AI (template questions)
  python3 cli.py report.pdf --answers answers.txt         # non-interactive: one answer per paragraph

While answering: type your answer (several lines allowed) and finish with an empty line.
Commands: /skip  /hint  /quit
"""

import argparse
import sys
import textwrap
from pathlib import Path

from jury_core import (load_env_file, DIFFICULTIES, PRESETS, ROLES, SCORE_CRITERIA, TEMPERAMENTS, Settings, Session, get_backend,
                       load_presentation, load_report, make_jury, question_bank_markdown)

USE_COLOR = sys.stdout.isatty()
B, D, R = ("\033[1m", "\033[2m", "\033[0m") if USE_COLOR else ("", "", "")


def wrap(text: str, indent: str = "  ") -> str:
    return textwrap.fill(text, width=92, initial_indent=indent, subsequent_indent=indent)


def read_answer() -> str:
    lines = []
    while True:
        try:
            line = input("> " if not lines else "  ")
        except EOFError:
            break
        if not line.strip():
            break
        lines.append(line)
        if line.strip() in ("/skip", "/hint", "/quit"):
            break
    return "\n".join(lines).strip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Train for your PFE defense with an AI jury.")
    ap.add_argument("report", help="your report: .pdf, .docx, .md or .txt")
    ap.add_argument("--questions", type=int, default=6, help="number of main questions (default 6)")
    ap.add_argument("--difficulty", choices=DIFFICULTIES, default="medium")
    ap.add_argument("--slides", help="your presentation: .pptx or .pdf (optional)")
    ap.add_argument("--preset", choices=list(PRESETS), default="classic", help="ready-made jury (default classic)")
    ap.add_argument("--jury", nargs="+", metavar="ROLE:TEMPERAMENT",
                    help=f"custom jury, roles {list(ROLES)}, temperaments {list(TEMPERAMENTS)}")
    ap.add_argument("--language", choices=["auto", "fr", "en"], default="auto",
                    help="language of the defense (default: language of the documents)")
    ap.add_argument("--pitch", action="store_true", help="start with 'present your project in 5 minutes'")
    ap.add_argument("--no-follow-ups", action="store_true", help="the jury does not dig deeper")
    ap.add_argument("--offline", action="store_true", help="no AI: template questions and keyword scoring")
    ap.add_argument("--export-questions", metavar="FILE", help="only write the likely questions to FILE and exit")
    ap.add_argument("--answers", metavar="FILE", help="non-interactive: answers separated by blank lines")
    load_env_file()
    args = ap.parse_args(argv)

    try:
        report = load_report(args.report)
        pres = load_presentation(args.slides) if args.slides else None
    except (OSError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2

    spec = [tuple((j.split(":") + ["neutral"])[:2]) for j in args.jury] if args.jury else PRESETS[args.preset]
    settings = Settings(jury=make_jury(spec), num_questions=max(1, args.questions), difficulty=args.difficulty,
                        follow_ups=not args.no_follow_ups, language=args.language, opening_pitch=args.pitch)
    backend = get_backend(args.offline)
    print(f"{B}Jury PFE AI{R}  {D}{report.filename} · {report.stats['words']} words · "
          f"~{report.stats['estimated_pages']} pages · {len(report.sections)} sections · backend: {backend.name}{R}")
    if backend.name == "offline" and not args.offline:
        print(f"{D}  No GEMINI_API_KEY found: offline mode with generic questions.{R}")
    print(f"\n{D}The jury is reading your documents...{R}")
    session = Session(report, settings, backend, pres)
    print(f"{D}Language: {session.lang} · jury: " + ", ".join(
        f"{m.name(session.lang)} ({TEMPERAMENTS[m.temperament]['name'][session.lang]})" for m in settings.jury) + R)
    for n in session.notices:
        print(f"  ! {n}")

    a = session.analysis
    print(f"\n{B}Structure check{R}")
    for w in (session.structure_warnings + session.slide_warnings) or ["All expected sections found."]:
        print(wrap("- " + w))
    print(f"\n{B}What the jury understood{R}\n{wrap(a['summary'])}")
    if a.get("weak_points"):
        print(f"\n{B}Weak points the jury may attack{R}")
        for w in a["weak_points"]:
            print(wrap("- " + w))

    if args.export_questions:
        Path(args.export_questions).write_text(question_bank_markdown(session), encoding="utf-8")
        print(f"\nQuestion list written to {args.export_questions}")
        return 0

    scripted = None
    if args.answers:
        scripted = [p.strip() for p in Path(args.answers).read_text(encoding="utf-8").split("\n\n")]

    print(f"\n{B}The defense starts.{R} {D}Answer as you would orally; end with an empty line. "
          f"Commands: /skip /hint /quit{R}")
    number = 0
    while session.current:
        q = session.current
        if not q.is_follow_up:
            number += 1
        label = "follow-up" if q.is_follow_up else f"Question {number}/{session.total_main}"
        print(f"\n{B}{settings.member(q.member).name(session.lang)}{R} {D}({label} · {q.category} · {q.difficulty}){R}")
        print(wrap(q.text))
        if scripted is not None:
            answer = scripted.pop(0) if scripted else ""
            print(wrap(answer or "(no answer)", "> "))
        else:
            answer = read_answer()
        if answer == "/quit":
            break
        if answer == "/hint":
            print(wrap("Hint - a good answer mentions: " + "; ".join(q.expected_points), "  "))
            answer = read_answer()
        if answer in ("/skip", ""):
            session.skip()
            print(f"  {D}skipped{R}")
            continue
        print(f"  {D}evaluating...{R}")
        ev = session.answer(answer)
        if ev.reaction:
            print(wrap(f"« {ev.reaction} »"))
        print(f"  {B}{ev.grade}/20{R}  " + "  ".join(f"{c} {ev.scores[c]}/5" for c in SCORE_CRITERIA))
        print(wrap("Feedback: " + ev.feedback))
        if ev.missed_points:
            print(wrap("Missing: " + "; ".join(ev.missed_points)))
        if ev.model_answer:
            print(wrap(f"{D}Stronger answer: {ev.model_answer}{R}"))

    s = session.summary()
    print(f"\n{B}Debrief{R}")
    print(f"  Overall: {B}{s['grade']}/20{R}  ({s['answered']} answered, {s['skipped']} skipped)")
    if s["criteria"]:
        print("  " + "  ".join(f"{k} {v}/5" for k, v in s["criteria"].items()))
        print(f"  Weakest topic: {s['weakest_category']}")
    if s["to_review"]:
        print(wrap("To prepare: " + "; ".join(s["to_review"])))
    path = session.save()
    print(f"\nFull report saved to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
