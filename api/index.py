"""Vercel entry point: every URL is rewritten to this function (see vercel.json), which reuses the request
handler of the local server. Configuration comes from the Vercel environment variables (GEMINI_API_KEY,
optional ACCESS_CODE, GEMINI_MODELS, STATE_SECRET)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from web_app import Handler as handler  # noqa: E402,F401  (Vercel looks for a class named "handler")
