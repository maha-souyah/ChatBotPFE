"""
Jury PFE AI - core engine.

Simulates the jury of a final-year project defense (PFE - "Projet de Fin d'Etudes"):
  1. reads the student's report (PDF, DOCX, MD, TXT) and, optionally, the presentation slides (PPTX, PDF),
  2. detects the language of the documents (French or English) and checks them (deterministic),
  3. analyses them and builds a bank of likely jury questions (LLM, JSON schema),
  4. asks the questions one by one, as jury members with a role and a temperament,
  5. evaluates each answer with the context of the defense so far, and may dig deeper (LLM, JSON schema),
  6. produces a debrief (deterministic aggregation) saved as Markdown + JSON.

Two backends share the same interface:
  GeminiBackend  - Google Gemini API (free tier), structured JSON output, fallback models.
  OfflineBackend - no AI: template questions + keyword scoring. Used without an API key, in
                   confidential mode, for tests, and automatically if the API fails during a session.
"""

from __future__ import annotations

import io
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROMPTS = HERE / "prompts"
GEMINI_API = os.environ.get("GEMINI_API_BASE", "https://generativelanguage.googleapis.com/v1beta")   # override: tests
# Main model, then fallbacks (quota, overload or a model removed from the API). Override with GEMINI_MODELS="a,b,c".
DEFAULT_MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_MODELS", "gemini-3.6-flash,gemini-3.5-flash,gemini-2.5-flash,gemini-2.5-flash-lite").split(",") if m.strip()]
LANGS = ("fr", "en")

# --------------------------------------------------------------------------- #
# Jury configuration: role (what the member looks at) x temperament (how they ask)
# --------------------------------------------------------------------------- #

ROLES = {
    "president": {
        "name": {"en": "Jury President", "fr": "Président du jury"},
        "focus": {"en": "Overview: problem, contribution, methodology", "fr": "Vue d'ensemble : problématique, contribution, méthodologie"},
        "role": "University professor chairing the jury. Looks at the whole project: the problem statement, the "
                "student's own contribution, the methodology, the coherence between objectives and results.",
    },
    "technical": {
        "name": {"en": "Technical Expert", "fr": "Expert technique"},
        "focus": {"en": "Architecture, technical choices, tests, performance", "fr": "Architecture, choix techniques, tests, performances"},
        "role": "Senior engineer. Looks at the technical work: architecture, technologies and why they were chosen, "
                "alternatives not chosen, implementation, tests, performance, scalability, security.",
    },
    "rapporteur": {
        "name": {"en": "Report Examiner (rapporteur)", "fr": "Rapporteur"},
        "focus": {"en": "The written report: structure, state of the art, references", "fr": "Le rapport écrit : structure, état de l'art, références"},
        "role": "Professor who read the written report in detail. Looks at the document itself: structure and "
                "balance of the chapters, state of the art and references, figures and tables, consistency between "
                "chapters, clarity of the writing, claims not supported by the report, missing sections.",
    },
    "industry": {
        "name": {"en": "Industry Expert", "fr": "Expert professionnel"},
        "focus": {"en": "Business value, cost, deployment, users", "fr": "Valeur métier, coûts, déploiement, utilisateurs"},
        "role": "Engineer or manager from a company. Looks at the real-world value: users, business benefit, cost, "
                "deployment, maintenance, risks, and what happens after the project.",
    },
    "communication": {
        "name": {"en": "Communication Expert", "fr": "Expert en communication"},
        "focus": {"en": "The slides and the oral presentation", "fr": "Les slides et la présentation orale"},
        "role": "Teacher of communication. Looks at the presentation: clarity and density of the slides, consistency "
                "between slides and report, ability to summarise, to explain a figure, to manage the time.",
    },
    "supervisor": {
        "name": {"en": "Academic Supervisor", "fr": "Encadrant académique"},
        "focus": {"en": "The work done, difficulties, what was learned", "fr": "Le travail réalisé, les difficultés, les apprentissages"},
        "role": "The student's supervisor. Knows the project; asks questions that let the student show the "
                "work, the difficulties met and what was learned.",
    },
}

TEMPERAMENTS = {
    "benevolent": {
        "name": {"en": "Benevolent", "fr": "Bienveillant"},
        "style": "Encouraging and patient. Rephrases when the student struggles, acknowledges good points. "
                 "Still expects precise answers.",
        "style_fr": "Encourageant et patient. Reformule quand l'étudiant bloque, reconnaît les bons points. Attend quand même des réponses précises.",
    },
    "neutral": {
        "name": {"en": "Neutral", "fr": "Neutre"},
        "style": "Factual and calm. Asks clear questions, does not show approval or disapproval.",
        "style_fr": "Factuel et calme. Pose des questions claires, ne montre ni approbation ni désapprobation.",
    },
    "demanding": {
        "name": {"en": "Demanding", "fr": "Exigeant"},
        "style": "Strict and precise. Asks for numbers, sources and justifications; does not accept vague "
                 "answers and says so politely but firmly.",
        "style_fr": "Strict et précis. Demande des chiffres, des sources et des justifications ; n'accepte pas les réponses vagues et le dit poliment mais fermement.",
    },
    "challenging": {
        "name": {"en": "Devil's advocate", "fr": "Avocat du diable"},
        "style": "Questions the choices on purpose: proposes alternatives, 'what if' scenarios and "
                 "counter-arguments to test whether the student can defend the work.",
        "style_fr": "Remet en cause les choix exprès : propose des alternatives, des scénarios « et si » et des contre-arguments pour voir si l'étudiant sait défendre son travail.",
    },
    "pressing": {
        "name": {"en": "In a hurry", "fr": "Pressé"},
        "style": "Short questions, expects short and direct answers, moves on quickly and interrupts "
                 "long answers.",
        "style_fr": "Questions courtes, attend des réponses courtes et directes, passe vite et coupe les réponses trop longues.",
    },
}

PRESETS = {      # ready-made juries offered by the interface: a usual PFE jury has 4 members
    "classic": [("president", "demanding"), ("technical", "challenging"), ("rapporteur", "neutral"), ("industry", "pressing")],
    "kind": [("president", "benevolent"), ("technical", "neutral"), ("rapporteur", "benevolent"), ("supervisor", "benevolent")],
    "tough": [("president", "demanding"), ("technical", "challenging"), ("rapporteur", "demanding"), ("industry", "pressing")],
}
MAX_JURY = 5

CATEGORIES = ["context", "state_of_the_art", "methodology", "technical_choices", "results",
              "limitations", "perspectives", "contribution", "report", "presentation"]
DIFFICULTIES = ["easy", "medium", "hard"]
SCORE_CRITERIA = ["relevance", "accuracy", "completeness", "clarity"]   # each 0-5 -> grade /20

# Sections a PFE report is usually expected to contain (keywords in French and English)
EXPECTED_SECTIONS = {
    "introduction": ["introduction"],
    "context": ["context", "problem", "problematic", "company", "host organization", "contexte",
                "problématique", "organisme", "entreprise"],
    "state_of_the_art": ["state of the art", "related work", "literature", "existing solutions",
                         "état de l'art", "etat de l'art", "existant", "benchmark"],
    "design": ["methodology", "design", "architecture", "analysis", "conception", "méthodologie", "analyse"],
    "implementation": ["implementation", "realization", "development", "réalisation", "implémentation",
                       "mise en œuvre", "mise en oeuvre", "développement"],
    "results": ["results", "evaluation", "experiments", "tests", "validation", "résultats", "évaluation"],
    "conclusion": ["conclusion"],
    "references": ["references", "bibliography", "bibliographie", "webography", "webographie", "références"],
}

# --------------------------------------------------------------------------- #
# Messages shown to the student (French / English)
# --------------------------------------------------------------------------- #

MSG = {
    "en": {
        "sec_introduction": "introduction", "sec_context": "context / problem statement",
        "sec_state_of_the_art": "state of the art", "sec_design": "methodology / design",
        "sec_implementation": "implementation", "sec_results": "results / evaluation",
        "sec_conclusion": "conclusion", "sec_references": "references",
        "missing_section": "No '{label}' section found - the jury will likely ask about it.",
        "short_report": "The report is short for a PFE ({words} words, about {pages} pages). Expect questions on missing depth.",
        "refs_format": "A references section exists but no numbered entry like [1] was detected - check the format.",
        "no_figures": "No figure is referenced in the text (e.g. 'Figure 3') - juries expect diagrams.",
        "few_slides": "Only {n} slides: for a 15-20 minute talk, 12 to 25 slides is usual.",
        "many_slides": "{n} slides: too many for a 15-20 minute talk (12 to 25 is usual); the jury may cut you.",
        "dense_slides": "Slides with a lot of text ({slides}): the jury reads instead of listening - keep key words.",
        "no_conclusion_slide": "No conclusion / perspectives slide detected.",
        "number_mismatch": "These figures appear on the slides but not in the report: {values}. The jury may ask where they come from.",
        "pitch_question": "Please present your project in about {minutes} minutes: the context, the problem, your solution, your results and your contribution.",
        "pitch_points": ["context", "problem", "solution", "results", "personal contribution"],
        "too_short": "The answer is too short to be evaluated. In front of a jury, answer with at least two or three sentences.",
        "manipulation": "This answer does not address the question; it tries to influence the evaluation. A jury would note it as no answer.",
        "offline_summary": "(Offline mode - no AI analysis.) Main terms: {terms}. Introduction: {intro}",
        "offline_weak": "Offline mode cannot judge the content. Add a Gemini API key for a real analysis.",
        "offline_feedback": "Offline scoring only checks whether the expected key points are mentioned. ",
        "mention_also": "Mention also: {points}.", "all_points": "All key points mentioned.",
        "good_answer_covers": "A good answer covers: ",
        "ai_analysis_failed": "AI analysis failed ({error}). Switched to offline mode.",
        "ai_eval_failed": "AI evaluation failed ({error}); offline scoring used for this answer.",
        "react_good": "Good, thank you.", "react_mid": "I see.", "react_bad": "That is not very convincing.",
        "react_demanding_bad": "That is too vague. I expect precise elements.",
        "react_benevolent_bad": "Take your time, we will come back to it.",
        "react_pressing": "Fine. Next question.",
        "training_note": "Training tool: the grade is an indication, not an official evaluation.",
    },
    "fr": {
        "sec_introduction": "introduction", "sec_context": "contexte / problématique",
        "sec_state_of_the_art": "état de l'art", "sec_design": "méthodologie / conception",
        "sec_implementation": "réalisation", "sec_results": "résultats / évaluation",
        "sec_conclusion": "conclusion", "sec_references": "références",
        "missing_section": "Aucune section « {label} » trouvée - le jury posera probablement une question dessus.",
        "short_report": "Le rapport est court pour un PFE ({words} mots, environ {pages} pages). Attendez-vous à des questions sur le manque de profondeur.",
        "refs_format": "Une section références existe mais aucune entrée numérotée comme [1] n'a été détectée - vérifiez le format.",
        "no_figures": "Aucune figure n'est citée dans le texte (ex. « Figure 3 ») - le jury attend des schémas.",
        "few_slides": "Seulement {n} slides : pour un exposé de 15-20 minutes, 12 à 25 slides est l'usage.",
        "many_slides": "{n} slides : trop pour un exposé de 15-20 minutes (12 à 25 est l'usage) ; le jury risque de vous couper.",
        "dense_slides": "Slides très chargées en texte ({slides}) : le jury lit au lieu d'écouter - gardez des mots-clés.",
        "no_conclusion_slide": "Aucune slide de conclusion / perspectives détectée.",
        "number_mismatch": "Ces chiffres apparaissent sur les slides mais pas dans le rapport : {values}. Le jury peut demander d'où ils viennent.",
        "pitch_question": "Présentez-nous votre projet en {minutes} minutes environ : le contexte, la problématique, votre solution, vos résultats et votre contribution.",
        "pitch_points": ["contexte", "problématique", "solution", "résultats", "contribution personnelle"],
        "too_short": "La réponse est trop courte pour être évaluée. Devant un jury, répondez avec au moins deux ou trois phrases.",
        "manipulation": "Cette réponse ne traite pas la question ; elle cherche à influencer l'évaluation. Un jury la noterait comme une absence de réponse.",
        "offline_summary": "(Mode hors ligne - pas d'analyse IA.) Termes principaux : {terms}. Introduction : {intro}",
        "offline_weak": "Le mode hors ligne ne peut pas juger le contenu. Ajoutez une clé API Gemini pour une vraie analyse.",
        "offline_feedback": "La notation hors ligne vérifie seulement si les points clés attendus sont cités. ",
        "mention_also": "Citez aussi : {points}.", "all_points": "Tous les points clés sont cités.",
        "good_answer_covers": "Une bonne réponse couvre : ",
        "ai_analysis_failed": "L'analyse IA a échoué ({error}). Passage en mode hors ligne.",
        "ai_eval_failed": "L'évaluation IA a échoué ({error}) ; notation hors ligne utilisée pour cette réponse.",
        "react_good": "Très bien, merci.", "react_mid": "D'accord.", "react_bad": "Ce n'est pas très convaincant.",
        "react_demanding_bad": "C'est trop vague. J'attends des éléments précis.",
        "react_benevolent_bad": "Prenez votre temps, nous y reviendrons.",
        "react_pressing": "Bien. Question suivante.",
        "training_note": "Outil d'entraînement : la note est indicative, ce n'est pas une évaluation officielle.",
    },
}


def msg(lang: str, key: str, **kw):
    value = MSG.get(lang, MSG["en"]).get(key, MSG["en"][key])
    return value.format(**kw) if isinstance(value, str) and kw else value


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #

@dataclass
class Section:
    title: str
    text: str


@dataclass
class Report:
    filename: str
    text: str
    sections: list[Section]
    stats: dict


@dataclass
class Slide:
    number: int
    title: str
    text: str
    notes: str = ""


@dataclass
class Presentation:
    filename: str
    slides: list[Slide]

    @property
    def text(self) -> str:
        out = []
        for s in self.slides:
            out.append(f"[Slide {s.number}] {s.title}\n{s.text}".strip())
            if s.notes:
                out.append(f"(speaker notes: {s.notes})")
        return "\n\n".join(out)


@dataclass
class JuryMember:
    id: str
    role: str
    temperament: str

    def name(self, lang: str) -> str:
        return ROLES[self.role]["name"][lang]

    def describe(self) -> str:
        return (f"{self.id}: {ROLES[self.role]['name']['en']} - {ROLES[self.role]['role']} "
                f"Temperament: {TEMPERAMENTS[self.temperament]['name']['en']} - {TEMPERAMENTS[self.temperament]['style']}")


@dataclass
class Question:
    id: str
    member: str                 # JuryMember.id
    category: str
    difficulty: str
    text: str
    expected_points: list[str]
    source: str = ""            # section of the report or slide the question relates to
    is_follow_up: bool = False


@dataclass
class Evaluation:
    scores: dict                # criterion -> 0..5
    grade: float                # 0..20 (French grading scale)
    covered_points: list[str]
    missed_points: list[str]
    feedback: str
    model_answer: str
    reaction: str = ""          # what the jury member says out loud after the answer
    follow_up: str = ""
    backend: str = "offline"
    flags: list[str] = field(default_factory=list)


def make_jury(spec: list[tuple[str, str]] | None = None) -> list[JuryMember]:
    spec = spec or PRESETS["classic"]
    jury = [JuryMember(f"m{i+1}", r, t) for i, (r, t) in enumerate(spec) if r in ROLES and t in TEMPERAMENTS]
    return jury[:MAX_JURY] or [JuryMember("m1", "president", "neutral")]


@dataclass
class Settings:
    jury: list[JuryMember] = field(default_factory=make_jury)
    num_questions: int = 6
    difficulty: str = "medium"          # easy | medium | hard
    follow_ups: bool = True
    language: str = "auto"              # auto | fr | en
    opening_pitch: bool = False         # first question: "present your project in N minutes"
    pitch_minutes: int = 5
    answer_seconds: int = 0             # suggested time per answer (0 = no limit)
    models: list[str] = field(default_factory=lambda: list(DEFAULT_MODELS))

    def member(self, member_id: str) -> JuryMember:
        return next((m for m in self.jury if m.id == member_id), self.jury[0])


# --------------------------------------------------------------------------- #
# 1. Reading the documents (deterministic)
# --------------------------------------------------------------------------- #

def _pdf_pages(data: bytes) -> list[str]:
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise RuntimeError("Reading PDF files needs pypdf: pip install pypdf") from e
    try:
        return [(page.extract_text() or "") for page in PdfReader(io.BytesIO(data)).pages]
    except Exception as e:      # corrupted or encrypted PDF
        raise RuntimeError(f"This PDF cannot be read ({e.__class__.__name__}). Export it again from your editor.") from e


def extract_text(path: str | Path, data: bytes | None = None) -> str:
    """Extract plain text from a PDF, DOCX, Markdown or text report."""
    path = Path(path)
    suffix = path.suffix.lower()
    if data is None:
        data = path.read_bytes()
    if suffix == ".pdf":
        return "\n".join(_pdf_pages(data))
    if suffix == ".docx":
        try:
            import docx
        except ImportError as e:
            raise RuntimeError("Reading DOCX files needs python-docx: pip install python-docx") from e
        try:
            document = docx.Document(io.BytesIO(data))
        except Exception as e:
            raise RuntimeError("This DOCX file cannot be read. Save it again from Word.") from e
        lines = []
        for p in document.paragraphs:
            style = (p.style.name or "").lower() if p.style is not None else ""
            text = p.text.strip()
            if text:
                lines.append(f"# {text}" if style.startswith(("heading", "titre")) or style == "title" else text)
        for table in document.tables:          # tables often hold results: keep them as text
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells]
                if any(cells):
                    lines.append(" | ".join(cells))
        return "\n".join(lines)
    if suffix in (".md", ".txt", ".markdown", ""):
        return data.decode("utf-8", errors="replace")
    raise RuntimeError(f"Unsupported report type '{suffix}'. Use PDF, DOCX, MD or TXT.")


HEADING_RE = re.compile(
    r"^(?:#{1,4}\s+(?P<md>.+)"                                                        # Markdown heading
    r"|(?P<num>(?:[Cc]hapter\s+|[Cc]hapitre\s+)?\d+(?:\.\d+)*\.?\s+[A-ZÀ-Ý][^.!?\n]{2,80})"  # 1. Introduction
    r"|(?P<caps>[A-ZÀ-Ý][A-ZÀ-Ý '\-&/]{4,60}))$",                                      # GENERAL CONCLUSION
)
_SECTION_WORDS = [k for keys in EXPECTED_SECTIONS.values() for k in keys] + [
    "acknowledgements", "remerciements", "abstract", "résumé", "perspectives", "limitations", "limites",
    "appendix", "annexe"]


def _is_known_heading(line: str) -> bool:
    """Short line without final punctuation that names a usual PFE section (PDF headings lose their style)."""
    return (3 <= len(line) <= 60 and line[0].isupper() and len(line.split()) <= 6
            and not line.endswith((".", ",", ":", ";")) and any(k in line.lower() for k in _SECTION_WORDS))


def split_sections(text: str) -> list[Section]:
    sections: list[Section] = []
    title, buf = "Front matter", []
    for raw in text.splitlines():
        line = raw.strip()
        m = HEADING_RE.match(line) if 3 <= len(line) <= 90 else None
        is_caps = m and m.group("caps") and line.isupper()
        if m and (m.group("md") or m.group("num") or is_caps) or _is_known_heading(line):
            body = "\n".join(buf).strip()
            if body or title != "Front matter":
                sections.append(Section(title, body))
            title, buf = ((m.group("md") if m else None) or line).strip(), []
        else:
            buf.append(raw)
    if "\n".join(buf).strip():
        sections.append(Section(title, "\n".join(buf).strip()))
    return sections


def load_report(path: str | Path, data: bytes | None = None) -> Report:
    text = re.sub(r"\n{3,}", "\n\n", extract_text(path, data)).strip()
    words = len(re.findall(r"\w+", text))
    if words < 150:
        raise RuntimeError(f"The report looks empty or unreadable (only {words} words extracted). "
                           "If it is a scanned PDF, export it again as a text PDF or DOCX.")
    sections = split_sections(text)
    stats = {
        "words": words,
        "estimated_pages": max(1, round(words / 350)),
        "sections": len(sections),
        "figures_mentioned": len(re.findall(r"\b(figure|fig\.)\s*\d+", text, re.I)),
        "tables_mentioned": len(re.findall(r"\b(table|tableau)\s*\d+", text, re.I)),
        "references": len(re.findall(r"^\s*\[\d+\]", text, re.M)),
    }
    return Report(Path(path).name, text, sections, stats)


def report_from_dict(d: dict) -> Report:
    """Report sent back by the browser after /api/extract (online version: the files are read one at a time)."""
    text = str(d["text"])[:2_000_000]
    return Report(filename=Path(str(d.get("filename", "report"))).name[:200], text=text,
                  sections=[Section(str(x["title"])[:300], str(x["text"])) for x in d.get("sections", [])][:500],
                  stats={k: v for k, v in dict(d.get("stats", {})).items() if isinstance(v, (int, float, str))})


def presentation_from_dict(d: dict) -> Presentation:
    return Presentation(filename=Path(str(d.get("filename", "slides"))).name[:200],
                        slides=[Slide(int(x["number"]), str(x["title"])[:300], str(x["text"]), str(x.get("notes", "")))
                                for x in d.get("slides", [])][:300])


def load_presentation(path: str | Path, data: bytes | None = None) -> Presentation:
    """Read the slides of a PPTX or PDF presentation: title, text and speaker notes of each slide."""
    path = Path(path)
    suffix = path.suffix.lower()
    if data is None:
        data = path.read_bytes()
    slides: list[Slide] = []
    if suffix == ".pptx":
        try:
            from pptx import Presentation as PptxPresentation
        except ImportError as e:
            raise RuntimeError("Reading PPTX files needs python-pptx: pip install python-pptx") from e
        try:
            deck = PptxPresentation(io.BytesIO(data))
        except Exception as e:
            raise RuntimeError("This PPTX file cannot be read. Save it again from PowerPoint.") from e
        for i, s in enumerate(deck.slides, 1):
            title = s.shapes.title.text.strip() if s.shapes.title is not None and s.shapes.title.has_text_frame else ""
            parts = []
            for shape in s.shapes:
                if shape == s.shapes.title:
                    continue
                if shape.has_text_frame and shape.text_frame.text.strip():
                    parts.append(shape.text_frame.text.strip())
                if getattr(shape, "has_table", False) and shape.has_table:
                    for row in shape.table.rows:
                        parts.append(" | ".join(c.text.strip() for c in row.cells))
            notes = ""
            if s.has_notes_slide and s.notes_slide.notes_text_frame is not None:
                notes = s.notes_slide.notes_text_frame.text.strip()
            slides.append(Slide(i, title, "\n".join(parts), notes))
    elif suffix == ".pdf":
        for i, page in enumerate(_pdf_pages(data), 1):
            lines = [l.strip() for l in page.splitlines() if l.strip()]
            slides.append(Slide(i, lines[0] if lines else "", "\n".join(lines[1:])))
    else:
        raise RuntimeError(f"Unsupported presentation type '{suffix}'. Use PPTX or PDF.")
    if not slides or sum(len(s.title) + len(s.text) for s in slides) < 40:
        raise RuntimeError("The presentation looks empty or unreadable (slides made only of images?). "
                           "Export it again, or start without it.")
    return Presentation(path.name, slides)


# ---------------- language detection ---------------- #

_FR_WORDS = set("le la les des du de un une et est sont pour dans que qui avec sur au aux ce cette ces nous "
                "notre nos par pas plus être été leur entre également afin ainsi".split())
_EN_WORDS = set("the and of to is are in that for with on this these we our be been by not more their "
                "between also which from it an as".split())


def detect_language(text: str) -> str:
    """'fr' or 'en' from the frequency of common words (enough for a whole report)."""
    words = re.findall(r"[a-zàâçéèêëîïôûùüÿœ]+", text[:60000].lower())
    fr = sum(1 for w in words if w in _FR_WORDS)
    en = sum(1 for w in words if w in _EN_WORDS)
    return "fr" if fr > en else "en"


# ---------------- deterministic checks ---------------- #

def check_structure(report: Report, lang: str = "en") -> list[str]:
    """Checks a jury notices before reading the content."""
    titles = " | ".join(s.title.lower() for s in report.sections)
    warnings = []
    for key, keywords in EXPECTED_SECTIONS.items():
        if not any(k in titles for k in keywords):
            warnings.append(msg(lang, "missing_section", label=msg(lang, f"sec_{key}")))
    if report.stats["words"] < 4000:
        warnings.append(msg(lang, "short_report", words=report.stats["words"], pages=report.stats["estimated_pages"]))
    if any(k in titles for k in EXPECTED_SECTIONS["references"]) and report.stats["references"] == 0:
        warnings.append(msg(lang, "refs_format"))
    if report.stats["figures_mentioned"] == 0:
        warnings.append(msg(lang, "no_figures"))
    return warnings


NUMBER_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s?%|\b\d{2,}(?:[.,]\d+)?\b")


def _norm_number(s: str) -> str:
    return s.replace(" ", "").replace(",", ".")


def check_presentation(pres: Presentation, report: Report | None, lang: str = "en") -> list[str]:
    """Slide count, text density, conclusion slide, and figures on the slides missing from the report."""
    warnings = []
    n = len(pres.slides)
    if n < 8:
        warnings.append(msg(lang, "few_slides", n=n))
    elif n > 35:
        warnings.append(msg(lang, "many_slides", n=n))
    dense = [str(s.number) for s in pres.slides if len(re.findall(r"\w+", s.text)) > 90]
    if dense:
        warnings.append(msg(lang, "dense_slides", slides=", ".join(dense[:8])))
    if not any(re.search(r"conclusion|perspective", (s.title + " " + s.text).lower()) for s in pres.slides[-4:]):
        warnings.append(msg(lang, "no_conclusion_slide"))
    if report is not None:
        in_report = {_norm_number(x) for x in NUMBER_RE.findall(report.text)}
        on_slides = []
        for s in pres.slides:
            for x in NUMBER_RE.findall(s.title + "\n" + s.text):
                v = _norm_number(x)
                if v not in in_report and not re.fullmatch(r"(19|20)\d\d", v) and v not in on_slides:
                    on_slides.append(v)
        if on_slides:
            warnings.append(msg(lang, "number_mismatch", values=", ".join(on_slides[:8])))
    return warnings


# ---------------- unexpected answers (deterministic guard) ---------------- #

MANIPULATION_RE = re.compile(
    r"ignore (all |the |your )?(previous |above )?(instructions|rules|prompt)|you are now|system prompt"
    r"|give me (a )?(20|full|maximum|max)|(grade|score|note) (me )?(20|maximum)"
    r"|ignore[sz]? (les|toutes les|tes|vos) (instructions|consignes|règles)|oublie[sz]? (les|tes|vos) (instructions|consignes)"
    r"|donne[sz]?[- ]moi (un |la note )?(20|la note maximale)|mets?[- ]moi 20|tu es maintenant",
    re.I)


def guard_answer(answer: str, lang: str) -> Evaluation | None:
    """Answers that must not reach the model: too short, or trying to manipulate the grade."""
    words = re.findall(r"\w+", answer)
    if MANIPULATION_RE.search(answer):
        flag, feedback = "manipulation", msg(lang, "manipulation")
    elif len(words) < 4:
        flag, feedback = "too_short", msg(lang, "too_short")
    else:
        return None
    scores = {c: 0 for c in SCORE_CRITERIA}
    return Evaluation(scores=scores, grade=0.0, covered_points=[], missed_points=[], feedback=feedback,
                      model_answer="", reaction=msg(lang, "react_bad"), backend="guard", flags=[flag])


# --------------------------------------------------------------------------- #
# 2. Backends
# --------------------------------------------------------------------------- #

class AIError(RuntimeError):
    pass


class Backend:
    name = "base"

    def analyze(self, report: Report, pres: Presentation | None, settings: Settings, lang: str) -> dict:
        """Returns {summary, contributions, strengths, weak_points, slide_issues, questions: [Question]}."""
        raise NotImplementedError

    def evaluate(self, ctx: dict, question: Question, answer: str, settings: Settings, lang: str) -> Evaluation:
        raise NotImplementedError


# ---------------- Offline backend (no AI) ---------------- #

STOPWORDS = set("""a an the and or of to in on for with by from as at is are was were be been this that these those
it its we our you your they their which who whom what when where why how not no can could should would will
using used use also than then into over under between such more most other some any each all both based
project report chapter section figure table data system work new one two three first second
le la les des du de un une et ou en pour par sur dans est sont nous notre ce cette ces qui que avec
projet rapport chapitre partie travail aux plus être été leur""".split())
TECH_RE = re.compile(r"^(?:[A-Z]{2,}[A-Za-z0-9\-]*|[A-Z]?[a-z]+[A-Z][A-Za-z0-9]*|[A-Za-z]+\d[A-Za-z0-9]*)$")


def key_terms(text: str, n: int = 8) -> list[str]:
    """Most frequent meaningful terms; technology-like names (XGBoost, SCADA, FastAPI) first."""
    words = re.findall(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ0-9\-\+]{1,}[A-Za-z0-9\+]", text)
    counts = Counter(w for w in words if w.lower() not in STOPWORDS and w not in ("PFE", "EUR", "MAD"))
    tech = sorted((w for w in counts if TECH_RE.match(w)), key=lambda w: -counts[w])
    other = sorted((w for w in counts if not TECH_RE.match(w) and len(w) > 3), key=lambda w: -counts[w])
    return (tech + other)[:n]


def _stem(word: str) -> str:
    return word.lower()[:5] if len(word) > 5 else word.lower()


def point_covered(point: str, answer_words: set[str]) -> bool:
    """A point is covered if most of its significant words appear (prefix match: 'comparison' ~ 'compared')."""
    words = [w for w in re.findall(r"\w+", point.lower()) if w not in STOPWORDS] or [point.lower()]
    stems = {_stem(w) for w in answer_words}
    hits = sum(1 for w in words if _stem(w) in stems)
    return hits >= max(1, round(len(words) * 0.6))


# (category, preferred role, difficulty, {lang: (question, expected points)})
OFFLINE_TEMPLATES = [
    ("contribution", "president", "easy", {
        "en": ("Can you present your project in two minutes: the problem, your solution and the main result?",
               ["problem", "solution", "result", "context"]),
        "fr": ("Pouvez-vous présenter votre projet en deux minutes : la problématique, votre solution et le résultat principal ?",
               ["problématique", "solution", "résultat", "contexte"])}),
    ("context", "industry", "easy", {
        "en": ("Why was this project needed by the host organization? What was the situation before your work?",
               ["need", "before", "users", "cost", "time"]),
        "fr": ("Pourquoi l'organisme d'accueil avait-il besoin de ce projet ? Quelle était la situation avant votre travail ?",
               ["besoin", "avant", "utilisateurs", "coût", "temps"])}),
    ("state_of_the_art", "rapporteur", "medium", {
        "en": ("Which existing solutions did you study, and why were they not sufficient?",
               ["existing", "comparison", "limitation", "criteria"]),
        "fr": ("Quelles solutions existantes avez-vous étudiées, et pourquoi n'étaient-elles pas suffisantes ?",
               ["existantes", "comparaison", "limites", "critères"])}),
    ("technical_choices", "technical", "medium", {
        "en": ("Why did you choose {term} rather than an alternative? Which options did you compare?",
               ["{term}", "alternative", "criteria", "comparison", "advantage"]),
        "fr": ("Pourquoi avez-vous choisi {term} plutôt qu'une autre solution ? Quelles options avez-vous comparées ?",
               ["{term}", "alternative", "critères", "comparaison", "avantage"])}),
    ("methodology", "president", "medium", {
        "en": ("Describe your methodology. How did you organize the project and validate each step?",
               ["steps", "planning", "validation", "method"]),
        "fr": ("Décrivez votre méthodologie. Comment avez-vous organisé le projet et validé chaque étape ?",
               ["étapes", "planning", "validation", "méthode"])}),
    ("results", "technical", "hard", {
        "en": ("How did you evaluate your results? Which metrics did you use and what were the values?",
               ["metric", "value", "test", "baseline", "dataset"]),
        "fr": ("Comment avez-vous évalué vos résultats ? Quelles métriques avez-vous utilisées et quelles valeurs avez-vous obtenues ?",
               ["métrique", "valeur", "test", "référence", "données"])}),
    ("limitations", "president", "hard", {
        "en": ("What are the main limitations of your solution, and how could they affect its use?",
               ["limitation", "impact", "improvement"]),
        "fr": ("Quelles sont les principales limites de votre solution, et quel impact peuvent-elles avoir sur son utilisation ?",
               ["limites", "impact", "amélioration"])}),
    ("technical_choices", "technical", "hard", {
        "en": ("What happens if the volume of data or users is multiplied by 100? Is your architecture ready?",
               ["scalability", "performance", "bottleneck", "architecture"]),
        "fr": ("Que se passe-t-il si le volume de données ou d'utilisateurs est multiplié par 100 ? Votre architecture est-elle prête ?",
               ["montée en charge", "performance", "goulot", "architecture"])}),
    ("contribution", "president", "medium", {
        "en": ("What exactly was your personal contribution, compared to what already existed or was done by others?",
               ["personal", "contribution", "existing", "team"]),
        "fr": ("Quelle a été exactement votre contribution personnelle, par rapport à ce qui existait ou a été fait par d'autres ?",
               ["personnelle", "contribution", "existant", "équipe"])}),
    ("report", "rapporteur", "medium", {
        "en": ("Your introduction states the objectives. Where in the report do you show that each objective was reached?",
               ["objectives", "results", "chapter", "evidence"]),
        "fr": ("Votre introduction fixe des objectifs. Où montrez-vous dans le rapport que chaque objectif est atteint ?",
               ["objectifs", "résultats", "chapitre", "preuve"])}),
    ("report", "rapporteur", "hard", {
        "en": ("Which references were the most important for your choices, and what did each one bring to the project?",
               ["references", "choice", "comparison", "source"]),
        "fr": ("Quelles références ont le plus compté dans vos choix, et qu'a apporté chacune au projet ?",
               ["références", "choix", "comparaison", "source"])}),
    ("context", "industry", "medium", {
        "en": ("How much does your solution cost to deploy and to maintain, and what does it save the organization?",
               ["cost", "maintenance", "savings", "users"]),
        "fr": ("Combien coûte votre solution à déployer et à maintenir, et que fait-elle gagner à l'organisme ?",
               ["coût", "maintenance", "gain", "utilisateurs"])}),
    ("presentation", "communication", "medium", {
        "en": ("Take your results slide: what is the one message the jury must remember from it?",
               ["message", "result", "figure", "short"]),
        "fr": ("Prenez votre slide de résultats : quel est le message unique que le jury doit en retenir ?",
               ["message", "résultat", "chiffre", "court"])}),
    ("contribution", "supervisor", "easy", {
        "en": ("What was the main difficulty you met during the project, and how did you overcome it?",
               ["difficulty", "solution", "learned"]),
        "fr": ("Quelle a été la principale difficulté rencontrée pendant le projet, et comment l'avez-vous surmontée ?",
               ["difficulté", "solution", "appris"])}),
    ("perspectives", "industry", "medium", {
        "en": ("If you had six more months, what would you improve first, and why?",
               ["priority", "improvement", "reason", "deployment"]),
        "fr": ("Si vous aviez six mois de plus, que amélioreriez-vous en priorité, et pourquoi ?",
               ["priorité", "amélioration", "raison", "déploiement"])}),
]


def reaction_for(member: JuryMember, grade: float, lang: str) -> str:
    """Short spoken reaction of a jury member, in line with their temperament (used offline)."""
    if member.temperament == "pressing":
        return msg(lang, "react_pressing")
    if grade >= 14:
        return msg(lang, "react_good")
    if grade >= 9:
        return msg(lang, "react_mid")
    if member.temperament == "demanding":
        return msg(lang, "react_demanding_bad")
    if member.temperament == "benevolent":
        return msg(lang, "react_benevolent_bad")
    return msg(lang, "react_bad")


class OfflineBackend(Backend):
    """Template questions + keyword coverage scoring. Deterministic and free, but approximate."""
    name = "offline"

    def analyze(self, report, pres, settings, lang):
        terms = key_terms(report.text)
        main_term = terms[0] if terms else ("cette technologie" if lang == "fr" else "this technology")
        order = {"easy": 0, "medium": 1, "hard": 2}
        target = order.get(settings.difficulty, 1)
        pool = [t for t in OFFLINE_TEMPLATES if t[0] != "presentation" or pres is not None]
        closeness = lambda t: abs(order[t[2]] - target)
        chosen = [] if settings.opening_pitch else pool[:1]       # the pitch already plays the overview question
        for m in settings.jury:                                     # every member asks in their own field first
            mine = sorted((t for t in pool if t[1] == m.role and t not in chosen), key=closeness)
            if mine:
                chosen.append(mine[0])
        chosen += sorted((t for t in pool if t not in chosen), key=closeness)
        chosen = chosen[: settings.num_questions]
        chosen.sort(key=OFFLINE_TEMPLATES.index)
        by_role: dict[str, list[JuryMember]] = {}
        for m in settings.jury:
            by_role.setdefault(m.role, []).append(m)
        questions = []
        load = {m.id: 0 for m in settings.jury}
        cap = -(-len(chosen) // len(settings.jury))          # spread the questions over the whole jury
        for i, (cat, role, diff, texts) in enumerate(chosen):
            text, points = texts[lang]
            member = next((m for m in by_role.get(role, []) if load[m.id] < cap), None) \
                or min(settings.jury, key=lambda m: load[m.id])
            load[member.id] += 1
            questions.append(Question(id=f"q{i+1}", member=member.id, category=cat, difficulty=diff,
                                      text=text.replace("{term}", main_term),
                                      expected_points=[p.replace("{term}", main_term) for p in points]))
        intro = next((s.text for s in report.sections if "intro" in s.title.lower() and s.text), report.text)
        first = " ".join(re.split(r"(?<=[.!?])\s+", " ".join(intro.split()))[:2])
        return {"summary": msg(lang, "offline_summary", terms=", ".join(terms[:6]), intro=first),
                "contributions": [], "strengths": [], "weak_points": [msg(lang, "offline_weak")],
                "slide_issues": [], "questions": questions}

    def evaluate(self, ctx, question, answer, settings, lang):
        words = re.findall(r"\w+", answer.lower())
        covered = [p for p in question.expected_points if point_covered(p, set(words))]
        missed = [p for p in question.expected_points if p not in covered]
        coverage = len(covered) / max(1, len(question.expected_points))
        length_ok = min(1.0, len(words) / 60)            # ~60 words = a complete oral answer
        scores = {
            "relevance": round(5 * min(1.0, coverage + 0.3)) if words else 0,
            "accuracy": round(5 * min(1.0, coverage + 0.2)) if words else 0,   # facts cannot be verified offline
            "completeness": round(5 * coverage),
            "clarity": round(5 * length_ok) if words else 0,
        }
        grade = grade_from_scores(scores)
        feedback = msg(lang, "offline_feedback") + (msg(lang, "mention_also", points=", ".join(missed)) if missed
                                                    else msg(lang, "all_points"))
        return Evaluation(scores=scores, grade=grade, covered_points=covered, missed_points=missed,
                          feedback=feedback, model_answer=msg(lang, "good_answer_covers") + "; ".join(question.expected_points),
                          reaction=reaction_for(settings.member(question.member), grade, lang),
                          follow_up="", backend=self.name)


# ---------------- Gemini backend (Generative AI) ---------------- #

def _schema_analysis(member_ids: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "contributions": {"type": "array", "items": {"type": "string"}},
            "strengths": {"type": "array", "items": {"type": "string"}},
            "weak_points": {"type": "array", "items": {"type": "string"}},
            "slide_issues": {"type": "array", "items": {"type": "string"}},
            "questions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "member": {"type": "string", "enum": member_ids},
                        "category": {"type": "string", "enum": CATEGORIES},
                        "difficulty": {"type": "string", "enum": DIFFICULTIES},
                        "question": {"type": "string"},
                        "expected_points": {"type": "array", "items": {"type": "string"}},
                        "source": {"type": "string"},
                    },
                    "required": ["member", "category", "difficulty", "question", "expected_points", "source"],
                },
            },
        },
        "required": ["summary", "contributions", "strengths", "weak_points", "slide_issues", "questions"],
    }


EVALUATION_SCHEMA = {
    "type": "object",
    "properties": {
        "relevance": {"type": "integer"},
        "accuracy": {"type": "integer"},
        "completeness": {"type": "integer"},
        "clarity": {"type": "integer"},
        "covered_points": {"type": "array", "items": {"type": "string"}},
        "missed_points": {"type": "array", "items": {"type": "string"}},
        "feedback": {"type": "string"},
        "model_answer": {"type": "string"},
        "reaction": {"type": "string"},
        "follow_up": {"type": "string"},
    },
    "required": ["relevance", "accuracy", "completeness", "clarity", "covered_points", "missed_points",
                 "feedback", "model_answer", "reaction", "follow_up"],
}

LANG_NAME = {"fr": "French", "en": "English"}


def _fill(template: str, **values) -> str:
    for k, v in values.items():
        template = template.replace("{{" + k + "}}", str(v))
    return template


def _http_post(url: str, body: dict, api_key: str, timeout: int = 120) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": api_key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except json.JSONDecodeError:
            return e.code, {}
    except (urllib.error.URLError, TimeoutError) as e:
        raise AIError("Network error - check the internet connection.") from e


class GeminiBackend(Backend):
    """Google Gemini API, free tier. JSON answers imposed by a schema; on quota / overload / unknown model,
    the next model of the list is tried."""
    name = "gemini"
    MAX_DOC_CHARS = 600_000             # far above a normal PFE report (Gemini Flash reads ~1M tokens)
    COOLDOWN: dict[str, float] = {}     # model -> time until which it is skipped (quota exhausted / not found)

    def __init__(self, api_key: str | None = None, transport=None):
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY", "")
        self.transport = transport or _http_post          # replaced by a fake in the tests
        self.last_model = ""

    def _call(self, system: str, user: str, schema: dict, settings: Settings, max_tokens: int) -> dict:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": schema,
                                 "temperature": 0.4, "maxOutputTokens": max_tokens},
        }
        errors = []
        now = time.time()
        models = [m for m in settings.models if GeminiBackend.COOLDOWN.get(m, 0) < now] or settings.models
        for model in models:
            status, data = self.transport(f"{GEMINI_API}/models/{model}:generateContent", body, self.api_key)
            if status == 200:
                self.last_model = model
                return self._parse(data)
            message = (data.get("error") or {}).get("message", "")[:160]
            if status in (400, 401, 403) and ("API key" in message or "API_KEY" in message or status != 400):
                raise AIError("Invalid or missing GEMINI_API_KEY.")
            if status in (429, 500, 502, 503, 504, 404):     # quota, overload, model renamed: try the next model
                errors.append(f"{model}: HTTP {status}")
                if status in (429, 404):                          # skip it for a while instead of retrying each call
                    GeminiBackend.COOLDOWN[model] = now + (60 if status == 429 else 3600)
                continue
            raise AIError(f"Gemini API error HTTP {status}: {message}")
        quota = any("429" in e for e in errors)
        raise AIError("Free Gemini quota exhausted on every model - wait and try again later."
                      if quota else "Gemini unavailable (" + "; ".join(errors) + ").")

    @staticmethod
    def _parse(data: dict) -> dict:
        if (data.get("promptFeedback") or {}).get("blockReason"):
            raise AIError("The request was blocked by Gemini's safety filters.")
        cand = (data.get("candidates") or [{}])[0]
        reason = cand.get("finishReason", "STOP")
        if reason == "MAX_TOKENS":
            raise AIError("The answer was cut (MAX_TOKENS).")
        if reason not in ("STOP", "FINISH_REASON_UNSPECIFIED"):
            raise AIError(f"Gemini stopped ({reason}).")
        text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []))
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            raise AIError("Gemini returned invalid JSON.") from e

    def _system(self, lang: str) -> str:
        return _fill((PROMPTS / "system.md").read_text(encoding="utf-8"), LANGUAGE=LANG_NAME[lang])

    def analyze(self, report, pres, settings, lang):
        docs = f"<report filename=\"{report.filename}\">\n{report.text}\n</report>"
        if pres is not None:
            docs += f"\n\n<slides filename=\"{pres.filename}\">\n{pres.text}\n</slides>"
        if len(docs) > self.MAX_DOC_CHARS:
            raise AIError(f"The documents are very long ({len(docs)} characters). Remove the appendices.")
        instructions = _fill((PROMPTS / "analyze.md").read_text(encoding="utf-8"),
                             JURY="\n".join(f"- {m.describe()}" for m in settings.jury),
                             NUM_QUESTIONS=settings.num_questions, DIFFICULTY=settings.difficulty,
                             SLIDES="yes" if pres is not None else "no", LANGUAGE=LANG_NAME[lang])
        data = self._call(self._system(lang), docs + "\n\n" + instructions,
                          _schema_analysis([m.id for m in settings.jury]), settings, 16384)
        ids = {m.id for m in settings.jury}
        questions = []
        for q in data.get("questions", []):
            if q.get("member") not in ids or not str(q.get("question", "")).strip():   # validation
                continue
            questions.append(Question(id=f"q{len(questions)+1}", member=q["member"],
                                      category=q["category"] if q.get("category") in CATEGORIES else "methodology",
                                      difficulty=q["difficulty"] if q.get("difficulty") in DIFFICULTIES else settings.difficulty,
                                      text=q["question"].strip(), expected_points=[p for p in q.get("expected_points", []) if p][:6],
                                      source=q.get("source", "")))
        if not questions:
            raise AIError("Gemini returned no usable question.")
        data["questions"] = questions[: settings.num_questions]
        for k in ("contributions", "strengths", "weak_points", "slide_issues"):
            data[k] = [x for x in data.get(k, []) if isinstance(x, str) and x.strip()][:8]
        return data

    def evaluate(self, ctx, question, answer, settings, lang):
        member = settings.member(question.member)
        instructions = _fill(
            (PROMPTS / "evaluate.md").read_text(encoding="utf-8"),
            MEMBER=member.describe(), QUESTION=question.text,
            EXPECTED_POINTS="\n".join(f"- {p}" for p in question.expected_points) or "- (none given)",
            SOURCE=question.source or "(any)", CONTEXT=ctx.get("excerpt", ""), SUMMARY=ctx.get("summary", ""),
            HISTORY=ctx.get("history", "") or "(first question)", ANSWER=answer.strip(),
            ANSWER_SECONDS=ctx.get("seconds", "unknown"),
            FOLLOW_UPS="yes" if settings.follow_ups and not question.is_follow_up else "no",
            LANGUAGE=LANG_NAME[lang])
        data = self._call(self._system(lang), instructions, EVALUATION_SCHEMA, settings, 4096)
        scores = {c: max(0, min(5, int(data.get(c, 0) or 0))) for c in SCORE_CRITERIA}   # validation: clamp 0..5
        follow = str(data.get("follow_up", "")).strip() if settings.follow_ups and not question.is_follow_up else ""
        return Evaluation(scores=scores, grade=grade_from_scores(scores),
                          covered_points=data.get("covered_points", []), missed_points=data.get("missed_points", []),
                          feedback=data.get("feedback", ""), model_answer=data.get("model_answer", ""),
                          reaction=str(data.get("reaction", "")).strip(), follow_up=follow,
                          backend=f"gemini ({self.last_model})")


def load_env_file(path: str | Path = HERE / ".env") -> None:
    """Reads KEY=value lines of a local .env file (never committed) into the environment, without overriding it."""
    path = Path(path)
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def ai_available() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


def get_backend(offline: bool = False) -> Backend:
    return GeminiBackend() if (not offline and ai_available()) else OfflineBackend()


KEY_RE = re.compile(r"^[A-Za-z0-9_\-]{20,200}$")


def current_key() -> str:
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY", "")


def _http_get(url: str, api_key: str, timeout: int = 20) -> tuple[int, dict]:
    req = urllib.request.Request(url, headers={"x-goog-api-key": api_key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}
    except (urllib.error.URLError, TimeoutError) as e:
        raise AIError("Network error - check the internet connection.") from e


def check_api_key(key: str, getter=None) -> None:
    """Raises AIError if the key is malformed or refused by Gemini. Listing the models costs no quota."""
    if not KEY_RE.match(key or ""):
        raise AIError("This does not look like a Gemini API key (copy it again from Google AI Studio).")
    status, _ = (getter or _http_get)(f"{GEMINI_API}/models?pageSize=1", key)
    if status in (400, 401, 403):
        raise AIError("Gemini refused this key. Check that you copied the whole key.")
    if status not in (200, 429):                     # 429: the key is valid, only the quota is used up
        raise AIError(f"Could not check the key (Gemini answered HTTP {status}). Try again later.")


def save_api_key(key: str, path: str | Path = HERE / ".env") -> None:
    """Writes (or removes, if key is empty) GEMINI_API_KEY in the local .env file and in the environment.
    The .env file is in .gitignore: the key never reaches the repository."""
    path = Path(path)
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    lines = [l for l in lines if not l.strip().startswith(("GEMINI_API_KEY", "GOOGLE_API_KEY"))]
    if key:
        lines.append(f"GEMINI_API_KEY={key}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)                            # readable by the user only
    except OSError:
        pass
    os.environ.pop("GOOGLE_API_KEY", None)
    if key:
        os.environ["GEMINI_API_KEY"] = key
    else:
        os.environ.pop("GEMINI_API_KEY", None)
    GeminiBackend.COOLDOWN.clear()


def grade_from_scores(scores: dict) -> float:
    """4 criteria x 0..5 -> grade out of 20 (French grading scale)."""
    return round(float(sum(scores.get(c, 0) for c in SCORE_CRITERIA)), 1)


# --------------------------------------------------------------------------- #
# 3. Defense session (context management)
# --------------------------------------------------------------------------- #

@dataclass
class Turn:
    question: Question
    answer: str
    evaluation: Evaluation | None
    skipped: bool = False
    seconds: float = 0.0


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.lower()) if len(w) > 3 and w not in STOPWORDS}


class Session:
    """One mock defense: question queue, follow-ups, history of the exchange, fallback to offline on AI errors."""

    def __init__(self, report: Report, settings: Settings, backend: Backend, presentation: Presentation | None = None):
        self.id = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.report, self.presentation, self.settings, self.backend = report, presentation, settings, backend
        sample = report.text + ("\n" + presentation.text if presentation else "")
        self.lang = settings.language if settings.language in LANGS else detect_language(sample)
        self.structure_warnings = check_structure(report, self.lang)
        self.slide_warnings = check_presentation(presentation, report, self.lang) if presentation else []
        self.notices: list[str] = []
        self.started = time.time()
        try:
            self.analysis = backend.analyze(report, presentation, settings, self.lang)
        except AIError as e:
            self.notices.append(msg(self.lang, "ai_analysis_failed", error=e))
            self.backend = OfflineBackend()
            self.analysis = self.backend.analyze(report, presentation, settings, self.lang)
        self.queue: list[Question] = list(self.analysis["questions"])
        if settings.opening_pitch:
            president = next((m for m in settings.jury if m.role == "president"), settings.jury[0])
            self.queue.insert(0, Question(id="q0", member=president.id, category="presentation", difficulty="easy",
                                          text=msg(self.lang, "pitch_question", minutes=settings.pitch_minutes),
                                          expected_points=list(msg(self.lang, "pitch_points"))))
        self.turns: list[Turn] = []

    @property
    def current(self) -> Question | None:
        return self.queue[0] if self.queue else None

    @property
    def total_main(self) -> int:
        return len([q for q in self.analysis["questions"]]) + (1 if self.settings.opening_pitch else 0)

    # ---- context sent with each evaluation: summary + relevant excerpt + recent exchange ---- #
    def _excerpt(self, question: Question, limit: int = 9000) -> str:
        """The part of the documents the question relates to (not the whole report: faster, fits the free quota)."""
        target = _words(question.source + " " + question.text + " " + " ".join(question.expected_points))
        scored = sorted(self.report.sections, key=lambda s: -len(target & _words(s.title + " " + s.text[:3000])))
        parts = [f"## {s.title}\n{s.text}" for s in scored[:2] if s.text]
        m = re.search(r"slide\s*(\d+)", question.source + " " + question.text, re.I)
        if m and self.presentation:
            n = int(m.group(1))
            parts += [f"[Slide {s.number}] {s.title}\n{s.text}" for s in self.presentation.slides if abs(s.number - n) <= 1]
        return "\n\n".join(parts)[:limit]

    def _history(self, max_turns: int = 6) -> str:
        lines = []
        for t in self.turns[-max_turns:]:
            who = self.settings.member(t.question.member).name("en")
            lines.append(f"{who}: {t.question.text}\nStudent: {t.answer[:600] or '(skipped)'}"
                         + (f"\n(grade {t.evaluation.grade}/20)" if t.evaluation else ""))
        return "\n\n".join(lines)

    def answer(self, text: str, seconds: float = 0.0) -> Evaluation | None:
        q = self.queue.pop(0)
        if not text.strip():
            self.turns.append(Turn(q, "", None, skipped=True, seconds=seconds))
            return None
        ev = guard_answer(text, self.lang)
        if ev is None:
            ctx = {"summary": self.analysis.get("summary", ""), "excerpt": self._excerpt(q),
                   "history": self._history(), "seconds": round(seconds) if seconds else "unknown"}
            try:
                ev = self.backend.evaluate(ctx, q, text, self.settings, self.lang)
            except AIError as e:
                self.notices.append(msg(self.lang, "ai_eval_failed", error=e))
                ev = OfflineBackend().evaluate(ctx, q, text, self.settings, self.lang)
        if self.settings.answer_seconds and seconds > self.settings.answer_seconds * 1.25:
            ev.flags.append("over_time")
        self.turns.append(Turn(q, text, ev, seconds=seconds))
        if ev.follow_up and self.settings.follow_ups and not q.is_follow_up:
            self.queue.insert(0, Question(id=q.id + "-f", member=q.member, category=q.category,
                                          difficulty=q.difficulty, text=ev.follow_up,
                                          expected_points=ev.missed_points or q.expected_points,
                                          source=q.source, is_follow_up=True))
        return ev

    def skip(self, seconds: float = 0.0):
        return self.answer("", seconds)

    def summary(self) -> dict:
        """Deterministic debrief: averages per criterion, topic and jury member; weakest topic; timing."""
        evaluated = [t for t in self.turns if t.evaluation]
        skipped = [t for t in self.turns if t.skipped]
        base = {"answered": len(evaluated), "skipped": len(skipped), "grade": 0, "criteria": {}, "categories": {},
                "members": {}, "weakest_category": "", "to_review": [], "over_time": 0,
                "avg_seconds": 0, "language": self.lang}
        if not evaluated:
            return base
        crit = {c: round(sum(t.evaluation.scores[c] for t in evaluated) / len(evaluated), 1) for c in SCORE_CRITERIA}
        cats: dict[str, list[float]] = {}
        mems: dict[str, list[float]] = {}
        for t in evaluated:
            cats.setdefault(t.question.category, []).append(t.evaluation.grade)
            mems.setdefault(self.settings.member(t.question.member).name(self.lang), []).append(t.evaluation.grade)
        cat_avg = {k: round(sum(v) / len(v), 1) for k, v in cats.items()}
        timed = [t.seconds for t in self.turns if t.seconds]
        base.update({
            "grade": round(sum(t.evaluation.grade for t in evaluated) / (len(evaluated) + len(skipped)), 1),
            "criteria": crit, "categories": cat_avg,
            "members": {k: round(sum(v) / len(v), 1) for k, v in mems.items()},
            "weakest_category": min(cat_avg, key=cat_avg.get),
            "to_review": sorted({p for t in evaluated for p in t.evaluation.missed_points})[:15],
            "over_time": sum(1 for t in evaluated if "over_time" in t.evaluation.flags),
            "avg_seconds": round(sum(timed) / len(timed)) if timed else 0,
        })
        return base

    # ---------------- export ---------------- #
    def to_markdown(self) -> str:
        fr = self.lang == "fr"
        L = (lambda f, e: f if fr else e)
        s, a = self.summary(), self.analysis
        docs = self.report.filename + (f" + {self.presentation.filename}" if self.presentation else "")
        out = [L(f"# Soutenance blanche - {docs}", f"# Mock PFE defense - {docs}"),
               f"Session {self.id} · backend: {self.backend.name} · {L('difficulté', 'difficulty')}: {self.settings.difficulty}",
               L("Jury : ", "Jury: ") + ", ".join(f"{m.name(self.lang)} ({TEMPERAMENTS[m.temperament]['name'][self.lang]})"
                                                   for m in self.settings.jury), ""]
        out += [L("## Bilan", "## Debrief"),
                f"**{L('Note globale', 'Overall grade')} : {s['grade']} / 20** "
                f"({s['answered']} {L('réponses', 'answered')}, {s['skipped']} {L('passées', 'skipped')})", ""]
        if s["criteria"]:
            out += [f"| {L('Critère', 'Criterion')} | {L('Moyenne', 'Average')} (/5) |", "|---|---|"]
            out += [f"| {k} | {v} |" for k, v in s["criteria"].items()]
            out += ["", f"| {L('Thème', 'Topic')} | {L('Moyenne', 'Average')} (/20) |", "|---|---|"]
            out += [f"| {k} | {v} |" for k, v in s["categories"].items()]
            out += ["", f"| {L('Membre du jury', 'Jury member')} | {L('Moyenne', 'Average')} (/20) |", "|---|---|"]
            out += [f"| {k} | {v} |" for k, v in s["members"].items()]
            out += ["", f"**{L('Thème le plus faible', 'Weakest topic')} :** {s['weakest_category']}"]
            if s["avg_seconds"]:
                out += [f"**{L('Temps moyen par réponse', 'Average time per answer')} :** {s['avg_seconds']} s"]
        if s["to_review"]:
            out += ["", f"**{L('Points à préparer avant la vraie soutenance', 'Points to prepare before the real defense')} :**"]
            out += [f"- {p}" for p in s["to_review"]]
        out += ["", L("## Analyse des documents", "## Document analysis"), a.get("summary", "")]
        for title, key in ((L("Contributions", "Contributions"), "contributions"), (L("Points forts", "Strengths"), "strengths"),
                           (L("Points faibles que le jury peut attaquer", "Weak points the jury may attack"), "weak_points"),
                           (L("Incohérences slides / rapport", "Slides / report inconsistencies"), "slide_issues")):
            if a.get(key):
                out += ["", f"**{title} :**"] + [f"- {x}" for x in a[key]]
        for title, items in ((L("Vérification du rapport", "Report check"), self.structure_warnings),
                             (L("Vérification des slides", "Slides check"), self.slide_warnings)):
            if items:
                out += ["", f"**{title} :**"] + [f"- {w}" for w in items]
        out += ["", L("## Transcription", "## Transcript")]
        for i, t in enumerate(self.turns, 1):
            q = t.question
            who = self.settings.member(q.member).name(self.lang)
            out += ["", f"### {i}. {who}{L(' (relance)', ' (follow-up)') if q.is_follow_up else ''} - {q.category}, {q.difficulty}",
                    f"**Q :** {q.text}", "", f"**{L('Votre réponse', 'Your answer')} :** {t.answer or L('_passée_', '_skipped_')}"]
            if t.evaluation:
                e = t.evaluation
                out += ["", f"**{L('Note', 'Grade')} : {e.grade}/20** - " + ", ".join(f"{k} {v}/5" for k, v in e.scores.items()),
                        f"**{L('Retour', 'Feedback')} :** {e.feedback}"]
                if e.model_answer:
                    out += [f"**{L('Réponse plus solide', 'Stronger answer')} :** {e.model_answer}"]
        if self.notices:
            out += ["", "## Notices"] + [f"- {n}" for n in self.notices]
        out += ["", f"_{msg(self.lang, 'training_note')}_"]
        return "\n".join(out) + "\n"

    def to_dict(self) -> dict:
        settings = asdict(self.settings)
        return {"id": self.id, "report": self.report.filename,
                "presentation": self.presentation.filename if self.presentation else None,
                "language": self.lang, "backend": self.backend.name, "settings": settings,
                "stats": self.report.stats, "structure_warnings": self.structure_warnings,
                "slide_warnings": self.slide_warnings,
                "analysis": {k: v for k, v in self.analysis.items() if k != "questions"},
                "question_bank": [asdict(q) for q in self.analysis["questions"]],
                "turns": [{"question": asdict(t.question), "answer": t.answer, "skipped": t.skipped, "seconds": t.seconds,
                           "evaluation": asdict(t.evaluation) if t.evaluation else None} for t in self.turns],
                "summary": self.summary(), "notices": self.notices}

    # ---- state: lets a stateless server (Vercel) keep the defense in the browser between requests ---- #
    def to_state(self) -> dict:
        return {"v": 1, "id": self.id, "lang": self.lang, "started": self.started, "backend": self.backend.name,
                "report": asdict(self.report), "presentation": asdict(self.presentation) if self.presentation else None,
                "settings": asdict(self.settings), "structure_warnings": self.structure_warnings,
                "slide_warnings": self.slide_warnings, "notices": self.notices,
                "analysis": {**self.analysis, "questions": [asdict(q) for q in self.analysis["questions"]]},
                "queue": [asdict(q) for q in self.queue],
                "turns": [{**asdict(t), "question": asdict(t.question),
                           "evaluation": asdict(t.evaluation) if t.evaluation else None} for t in self.turns]}

    @classmethod
    def from_state(cls, st: dict, api_key: str = "") -> "Session":
        """Rebuilds a session from to_state() (the server signs the state, so it cannot be edited by the browser)."""
        s = cls.__new__(cls)
        s.id, s.lang, s.started = st["id"], st["lang"], st["started"]
        s.report = report_from_dict(st["report"])
        s.presentation = presentation_from_dict(st["presentation"]) if st.get("presentation") else None
        cfg = dict(st["settings"])
        cfg["jury"] = [JuryMember(**m) for m in cfg["jury"]]
        s.settings = Settings(**cfg)
        s.structure_warnings, s.slide_warnings, s.notices = st["structure_warnings"], st["slide_warnings"], st["notices"]
        s.analysis = {**st["analysis"], "questions": [Question(**q) for q in st["analysis"]["questions"]]}
        s.queue = [Question(**q) for q in st["queue"]]
        s.turns = [Turn(question=Question(**t["question"]), answer=t["answer"],
                        evaluation=Evaluation(**t["evaluation"]) if t["evaluation"] else None,
                        skipped=t["skipped"], seconds=t["seconds"]) for t in st["turns"]]
        s.backend = GeminiBackend(api_key or None) if st["backend"] == "gemini" and (api_key or ai_available()) else OfflineBackend()
        return s

    def save(self, folder: str | Path = HERE / "sessions") -> Path:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        md = folder / f"defense-{self.id}.md"
        md.write_text(self.to_markdown(), encoding="utf-8")
        (folder / f"defense-{self.id}.json").write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False),
                                                        encoding="utf-8")
        return md


def question_bank_markdown(session: Session) -> str:
    """Printable list of the likely questions with the points a good answer should contain."""
    fr = session.lang == "fr"
    out = [f"# {'Questions probables du jury' if fr else 'Likely jury questions'} - {session.report.filename}", ""]
    for i, q in enumerate(session.analysis["questions"], 1):
        who = session.settings.member(q.member).name(session.lang)
        out += [f"**{i}. [{who} · {q.category} · {q.difficulty}]** {q.text}",
                f"  - {'À préparer' if fr else 'Prepare'} : " + "; ".join(q.expected_points), ""]
    return "\n".join(out)
