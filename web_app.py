#!/usr/bin/env python3
"""
Jury PFE AI - local web interface (Python standard library only, no framework).

  python3 web_app.py                 # then open http://localhost:8000
  python3 web_app.py --port 8080 --offline
  python3 web_app.py --host 0.0.0.0  # reachable from other devices of the local network
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import platform
import re
import secrets
import sys
import uuid
import zlib
from dataclasses import asdict
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

from jury_core import (DIFFICULTIES, KEY_RE, LANGS, MAX_JURY, PRESETS, ROLES, TEMPERAMENTS, AIError, OfflineBackend, Session,
                       GeminiBackend, Settings, ai_available, check_api_key, current_key, get_backend, load_env_file, load_presentation,
                       load_report, make_jury, presentation_from_dict, question_bank_markdown, report_from_dict,
                       save_api_key)

HERE = Path(__file__).resolve().parent
VERSION = "2.1.0"
# Online (Vercel): requests are handled by short-lived functions that share no memory and accept at most 4.5 MB.
# So the server keeps nothing between requests: each defense travels with the browser as a signed "state", and
# the documents are uploaded one at a time and turned into text right away (/api/extract).
ON_VERCEL = bool(os.environ.get("VERCEL"))
MAX_FILE_MB = 3 if ON_VERCEL else 25
MAX_BODY = (4_400_000 if ON_VERCEL else 60 * 1024 * 1024)
DATA_DIR = Path("/tmp/jury-pfe") if ON_VERCEL else HERE       # the deployed code folder is read-only
FEEDBACK_DIR = DATA_DIR / "feedback"
SESSIONS_DIR = DATA_DIR / "sessions"
FORCE_OFFLINE = False
ENV_FILE = HERE / ".env"                 # where the Gemini key entered in the interface is saved (gitignored)
ACCESS_CODE = os.environ.get("ACCESS_CODE", "")      # optional: only people who have the code can use the online app


def _state_secret() -> bytes:
    """Key that signs the defense state. Online, every function instance must share it: STATE_SECRET, or derived
    from the Gemini key. Locally a random key per run is enough (one process)."""
    if os.environ.get("STATE_SECRET"):
        return os.environ["STATE_SECRET"].encode()
    if ON_VERCEL:
        return hashlib.sha256(("jury-pfe-state:" + current_key()).encode()).digest()
    return secrets.token_bytes(32)


STATE_SECRET = _state_secret()
LOCAL_CLIENTS = ("127.0.0.1", "::1", "::ffff:127.0.0.1")
GITHUB_REPO = os.environ.get("GITHUB_REPO", "maha-souyah/ChatBotPFE")      # where 'Report a problem' opens an issue
# Refused in a report, because it becomes a public GitHub issue: API keys / tokens, e-mail addresses, phone numbers.
SENSITIVE_RE = re.compile(r"AIza[0-9A-Za-z_\-]{20,}|gh[pousr]_[0-9A-Za-z]{20,}|github_pat_\w{20,}|sk-[0-9A-Za-z_\-]{20,}"
                          r"|[\w.+-]+@[\w-]+\.[\w.-]+|(?:\+\d{1,3}|\b0)[ .-]?\d(?:[ .-]?\d){7,}")


def question_payload(session: Session) -> dict | None:
    q = session.current
    if q is None:
        return None
    m = session.settings.member(q.member)
    main_done = sum(1 for t in session.turns if not t.question.is_follow_up)
    return {"text": q.text, "member": m.id, "member_name": m.name(session.lang), "role": m.role,
            "temperament": m.temperament, "temperament_name": TEMPERAMENTS[m.temperament]["name"][session.lang],
            "category": q.category, "difficulty": q.difficulty, "source": q.source, "is_follow_up": q.is_follow_up,
            "number": main_done + (0 if q.is_follow_up else 1), "total": session.total_main}


def parse_settings(cfg: dict) -> Settings:
    jury_spec = [(str(j.get("role")), str(j.get("temperament"))) for j in cfg.get("jury", []) if isinstance(j, dict)]
    if not jury_spec and cfg.get("preset") in PRESETS:
        jury_spec = PRESETS[cfg["preset"]]
    lang = cfg.get("language", "auto")
    return Settings(jury=make_jury(jury_spec or None),
                    num_questions=max(1, min(15, int(cfg.get("num_questions", 6)))),
                    difficulty=cfg.get("difficulty") if cfg.get("difficulty") in DIFFICULTIES else "medium",
                    follow_ups=bool(cfg.get("follow_ups", True)),
                    language=lang if lang in LANGS else "auto",
                    opening_pitch=bool(cfg.get("opening_pitch", False)),
                    pitch_minutes=max(1, min(20, int(cfg.get("pitch_minutes", 5)))),
                    answer_seconds=max(0, min(600, int(cfg.get("answer_seconds", 0)))))


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def pack(session: Session) -> str:
    """Compressed, signed state of a defense (signed so that the browser cannot change its grades)."""
    z = zlib.compress(json.dumps(session.to_state(), ensure_ascii=False).encode(), 6)
    return _b64(z) + "." + _b64(hmac.new(STATE_SECRET, z, hashlib.sha256).digest()[:16])


def unpack(token: str, api_key: str = "") -> Session:
    expired = ValueError("This defense has expired or the app was restarted - start a new defense.")
    try:
        data, sig = str(token).split(".")
        z = _unb64(data)
    except (ValueError, base64.binascii.Error):
        raise expired from None
    if not hmac.compare_digest(_unb64(sig), hmac.new(STATE_SECRET, z, hashlib.sha256).digest()[:16]):
        raise expired
    d = zlib.decompressobj()
    raw = d.decompress(z, 30_000_000)
    return Session.from_state(json.loads(raw), api_key)


def save_quietly(session: Session):
    try:
        session.save(SESSIONS_DIR)
    except OSError:
        pass


class Handler(BaseHTTPRequestHandler):
    server_version = f"JuryPFE/{VERSION}"

    # ---------------- helpers ---------------- #
    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: dict, code: int = 200):
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _error(self, message: str, code: int = 400):
        self._json({"error": message}, code)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length > MAX_BODY:
            raise ValueError("Files too large (about 40 MB in total at most). Remove images or appendices.")
        return json.loads(self.rfile.read(length) or b"{}")

    def _real_path(self):
        """If a proxy rewrote the URL to ?__path=/original/path, restore the original path (harmless otherwise)."""
        url = urlparse(self.path)
        q = parse_qs(url.query, keep_blank_values=True)
        if "__path" in q:
            original = q.pop("__path")[0] or "/"
            self.path = original + ("?" + urlencode(q, doseq=True) if q else "")

    def _user_key(self) -> str:
        """Online, each user can use their own Gemini key: the browser keeps it (session storage) and sends it in
        this header with each request. It is used for that request only, never stored or logged by the server."""
        key = self.headers.get("X-Gemini-Key", "").strip()
        return key if KEY_RE.match(key) else ""

    def _allowed(self) -> bool:
        return not ACCESS_CODE or hmac.compare_digest(self.headers.get("X-Access-Code", ""), ACCESS_CODE)

    def log_message(self, fmt, *args):          # quieter console: only API calls
        if "/api/" in (args[0] if args else ""):
            super().log_message(fmt, *args)

    # ---------------- routes ---------------- #
    def do_GET(self):
        self._real_path()
        url = urlparse(self.path)
        try:
            if url.path in ("/", "/index.html"):
                return self._send(200, (HERE / "web" / "index.html").read_bytes(), "text/html; charset=utf-8")
            if url.path == "/api/status":
                return self._json({**self._ai_status(), "version": VERSION, "difficulties": DIFFICULTIES,
                    "online": ON_VERCEL, "max_file_mb": MAX_FILE_MB, "access_required": bool(ACCESS_CODE),
                    "roles": {k: {"name": v["name"], "focus": v["focus"]} for k, v in ROLES.items()}, "max_jury": MAX_JURY,
                    "temperaments": {k: {"name": v["name"], "style": {"en": v["style"], "fr": v["style_fr"]}}
                                     for k, v in TEMPERAMENTS.items()},
                    "presets": {k: [{"role": r, "temperament": t} for r, t in v] for k, v in PRESETS.items()}})
            if url.path.startswith("/samples/"):              # fictional sample documents, for testers
                name = url.path.rsplit("/", 1)[-1]
                path = HERE / "samples" / name
                types = {".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                         ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation", ".md": "text/markdown"}
                if path.suffix in types and path.parent == HERE / "samples" and path.is_file():
                    return self._send(200, path.read_bytes(), types[path.suffix],
                                      {"Content-Disposition": f'attachment; filename="{name}"'})
                return self._error("Not found", 404)
            self._error("Not found", 404)
        except Exception as e:
            self._log_incident(e)
            self._error("Unexpected server error.", 500)

    def _ai_status(self) -> dict:
        user_key = self._user_key()
        key = user_key or current_key()
        return {"backend": "offline" if FORCE_OFFLINE or not key else "gemini", "forced_offline": FORCE_OFFLINE,
                "key_hint": ("..." + key[-4:]) if key else "", "key_source": "user" if user_key else ("server" if key else ""),
                "key_editable": not ON_VERCEL and self.client_address[0] in LOCAL_CLIENTS,
                "user_key_allowed": ON_VERCEL or self.client_address[0] not in LOCAL_CLIENTS}

    def _key(self, data: dict):
        """Saves, checks or removes the Gemini key entered in the interface. Only from the computer running the
        app: with --host 0.0.0.0, other devices of the network can use the app but not change or read the key."""
        if ON_VERCEL or self.client_address[0] not in LOCAL_CLIENTS:
            # online / other device: only CHECK the user's own key; the browser keeps it, the server stores nothing
            if data.get("action") == "remove":
                return self._json({**self._ai_status(), "backend": "offline" if not current_key() else "gemini"})
            key = str(data.get("key", "")).strip()
            check_api_key(key)
            return self._json({**self._ai_status(), "backend": "gemini", "key_hint": "..." + key[-4:], "key_source": "user"})
        if data.get("action") == "remove":
            save_api_key("", ENV_FILE)
        else:
            key = str(data.get("key", "")).strip()
            check_api_key(key)                          # raises AIError (422) with a readable message
            save_api_key(key, ENV_FILE)
        return self._json(self._ai_status())

    def do_POST(self):
        self._real_path()
        try:
            route = {"/api/extract": self._extract, "/api/start": self._start, "/api/answer": self._answer,
                     "/api/hint": self._hint, "/api/export": self._export, "/api/feedback": self._feedback,
                     "/api/key": self._key, "/api/access": lambda d: self._json({"ok": True})}
            if self.path not in route:
                return self._error("Not found", 404)
            if not self._allowed():
                return self._error("Access code required.", 401)
            return route[self.path](self._body())
        except (ValueError, json.JSONDecodeError, base64.binascii.Error) as e:
            self._error(str(e) or "Invalid request.")
        except KeyError as e:
            self._error(str(e.args[0]) if e.args else "Missing field.", 404)
        except (RuntimeError, AIError) as e:
            self._error(str(e), 422)
        except Exception as e:                          # never leave the interface without an answer
            self._log_incident(e)
            self._error("Unexpected server error. It was logged; please use 'Report a problem'.", 500)

    def _extract(self, data: dict):
        """Reads ONE document and returns its text: the browser keeps it and sends it back with /api/start."""
        raw = base64.b64decode(data.get("content_b64") or "")
        if not raw:
            raise ValueError("Empty file.")
        if len(raw) > MAX_FILE_MB * 1024 * 1024:
            raise ValueError(f"File too large ({MAX_FILE_MB} MB at most"
                             + (" in the online demo - use the local version for bigger files)." if ON_VERCEL else ")."))
        name = Path(str(data.get("filename") or "document")).name
        if data.get("kind") == "presentation":
            pres = load_presentation(name, raw)
            return self._json({"doc": asdict(pres), "info": {"slides": len(pres.slides)}})
        report = load_report(name, raw)
        return self._json({"doc": asdict(report), "info": report.stats})

    @staticmethod
    def _doc(d: dict | None, kind: str):
        if not d:
            return None
        if d.get("content_b64"):                       # whole file (terminal / tests): read it here
            loader = load_presentation if kind == "presentation" else load_report
            return loader(Path(str(d.get("filename") or "document")).name, base64.b64decode(d["content_b64"]))
        return presentation_from_dict(d) if kind == "presentation" else report_from_dict(d)

    def _start(self, data: dict):
        report = self._doc(data.get("report"), "report")
        if report is None:
            raise ValueError("Upload your report first.")
        pres = self._doc(data.get("presentation"), "presentation")
        cfg = data.get("settings", {})
        settings = parse_settings(cfg)
        offline = FORCE_OFFLINE or bool(cfg.get("confidential"))      # confidential: documents never leave the PC
        user_key = self._user_key()
        backend = OfflineBackend() if offline else (GeminiBackend(user_key) if user_key else get_backend())
        session = Session(report, settings, backend, pres)
        a = session.analysis
        self._json({"id": session.id, "state": pack(session), "backend": session.backend.name, "language": session.lang,
                    "report": report.filename, "presentation": pres.filename if pres else None,
                    "slides": len(pres.slides) if pres else 0, "stats": report.stats,
                    "warnings": session.structure_warnings, "slide_warnings": session.slide_warnings,
                    "notices": session.notices,
                    "jury": [{"id": m.id, "name": m.name(session.lang), "role": m.role,
                              "temperament": TEMPERAMENTS[m.temperament]["name"][session.lang]} for m in settings.jury],
                    "analysis": {k: a.get(k, []) for k in ("summary", "contributions", "strengths", "weak_points", "slide_issues")},
                    "question": question_payload(session)})

    def _answer(self, data: dict):
        session = unpack(data.get("state", ""), self._user_key())
        if session.current is None:
            return self._error("The defense is finished.")
        seconds = max(0.0, min(3600.0, float(data.get("seconds") or 0)))
        answer = "" if data.get("action") == "skip" else str(data.get("answer", ""))[:8000]
        if data.get("action") == "end":                  # stop early: skip the remaining questions
            while session.current is not None:
                session.skip()
            ev = None
        else:
            ev = session.answer(answer, seconds)
        done = session.current is None
        if done:
            save_quietly(session)
        self._json({"state": pack(session), "evaluation": asdict(ev) if ev else None, "question": question_payload(session),
                    "done": done, "summary": session.summary() if done else None, "notices": session.notices})

    def _hint(self, data: dict):
        s = unpack(data.get("state", ""), self._user_key())
        self._json({"points": s.current.expected_points if s.current else []})

    def _export(self, data: dict):
        """Debrief (Markdown), full record (JSON) or likely questions (Markdown), downloaded by the browser."""
        s = unpack(data.get("state", ""), self._user_key())
        kind = data.get("kind")
        if kind == "json":
            body, name, mime = json.dumps(s.to_dict(), indent=2, ensure_ascii=False), f"defense-{s.id}.json", "application/json"
        elif kind == "questions":
            body, name, mime = question_bank_markdown(s), f"questions-{s.id}.md", "text/markdown"
        else:
            save_quietly(s)
            body, name, mime = s.to_markdown(), f"defense-{s.id}.md", "text/markdown"
        self._json({"filename": name, "mime": mime, "content": body})

    def _feedback(self, data: dict):
        """'Report a problem': saved locally in feedback/, with technical context but WITHOUT the documents, and
        turned into a pre-filled GitHub issue that the user reviews and submits with their own GitHub account."""
        text = str(data.get("message", "")).strip()
        if len(text) < 5:
            raise ValueError("Describe the problem in a few words.")
        if SENSITIVE_RE.search(text):
            raise ValueError("Your message seems to contain sensitive information (a key, a token, an e-mail address "
                             "or a phone number). Remove it: the report becomes a public GitHub issue.")
        entry = {"id": uuid.uuid4().hex[:8], "time": datetime.now().isoformat(timespec="seconds"),
                 "kind": str(data.get("kind", "bug"))[:20], "message": text[:4000],
                 "session": str(data.get("session", ""))[:40], "step": str(data.get("step", ""))[:40],
                 "browser": self.headers.get("User-Agent", "")[:200], "app_version": VERSION,
                 "python": platform.python_version(), "os": platform.platform(terse=True),
                 "backend": "offline" if FORCE_OFFLINE or not ai_available() else "gemini"}
        ctx = data.get("context") if isinstance(data.get("context"), dict) else {}
        if ctx:                                          # sent by the browser: a few short technical fields only
            entry["context"] = {"backend": str(ctx.get("backend", ""))[:40], "language": str(ctx.get("language", ""))[:5],
                                "turns": int(ctx.get("turns") or 0) if str(ctx.get("turns", "0")).isdigit() else 0,
                                "notices": [str(n)[:300] for n in (ctx.get("notices") or [])][-5:]}
        try:
            FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
            with open(FEEDBACK_DIR / "feedback.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass                                         # online: the GitHub issue is the real channel
        self._json({"ok": True, "id": entry["id"], "file": "feedback/feedback.jsonl", "issue_url": issue_url(entry)})

    def _log_incident(self, error: Exception):
        line = f"{datetime.now().isoformat(timespec='seconds')} {self.path} {error.__class__.__name__}: {error}"
        print(line, file=sys.stderr)                     # online: visible in the Vercel logs
        try:
            FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
            with open(FEEDBACK_DIR / "errors.log", "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


def issue_url(entry: dict) -> str:
    """Pre-filled 'new issue' page of the repository: message + technical context. Never the documents, the
    session content or the AI key."""
    kinds = {"bug": "Bug", "question": "Bad question", "grade": "Unfair grade", "idea": "Suggestion"}
    first_line = entry["message"].splitlines()[0][:70]
    ctx = entry.get("context", {})
    rows = [("App version", entry["app_version"]), ("Step", entry["step"] or "-"), ("AI backend", ctx.get("backend", entry["backend"])),
            ("Language", ctx.get("language", "-")), ("Answers given", ctx.get("turns", "-")), ("OS", entry["os"]),
            ("Python", entry["python"]), ("Browser", entry["browser"][:120]), ("Local report id", entry["id"])]
    body = (f"{entry['message'][:2500]}\n\n### Technical context\n\n| | |\n|---|---|\n"
            + "".join(f"| {k} | {str(v).replace('|', '/')} |\n" for k, v in rows)
            + ("\n**Recent notices**\n\n" + "".join(f"- {n}\n" for n in ctx["notices"]) if ctx.get("notices") else "")
            + "\n_Sent from the app's 'Report a problem' button. The documents are not included._\n")
    title = f"[{kinds.get(entry['kind'], 'Report')}] {first_line}"
    return f"https://github.com/{GITHUB_REPO}/issues/new?" + urlencode({"title": title, "body": body})


def main():
    global FORCE_OFFLINE
    ap = argparse.ArgumentParser(description="Jury PFE AI - web interface")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 to open it to the local network")
    ap.add_argument("--offline", action="store_true", help="no AI: template questions and keyword scoring")
    load_env_file()
    args = ap.parse_args()
    FORCE_OFFLINE = args.offline
    backend = "offline" if FORCE_OFFLINE or not ai_available() else "gemini"
    try:
        server = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError:
        sys.exit(f"Port {args.port} is already used. Try: python3 web_app.py --port {args.port + 1}")
    print(f"Jury PFE AI {VERSION} running on http://localhost:{args.port}  (AI: {backend})  - Ctrl+C to stop")
    if backend == "offline" and not FORCE_OFFLINE:
        print("No Gemini key yet: add it in the interface (step 1), or work in offline mode.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
