"""Render the setup guide as readable HTML, including for clients without JavaScript."""
import json
import os
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import urlsplit

from starlette.responses import HTMLResponse

static = Path(__file__).parent / "static"
translations = json.loads((Path(__file__).parent / "guide.json").read_text(encoding="utf-8"))
languages = {"en": "English", "zh-CN": "简体中文", "ja": "日本語", "es": "Español", "fr": "Français"}


def guide_language(request):
    explicit = request.query_params.get("lang")
    if explicit in languages:
        return explicit
    for entry in request.headers.get("accept-language", "").split(","):
        base = entry.split(";")[0].strip().lower().split("-")[0]
        if base == "zh":
            return "zh-CN"
        if base in languages:
            return base
    return "en"


def listing_link(provider, domains, label):
    listing = os.getenv(f"{provider}_LISTING_URL", "")
    url = urlsplit(listing)
    if url.scheme == "https" and url.hostname in domains:
        return f'<a href="{escape(listing, quote=True)}">{label} ↗</a>'
    return ""


async def guide(request):
    lang = guide_language(request)
    words = {key: escape(value) for key, value in translations[lang].items()}
    options = "".join(
        f'<option value="{code}" lang="{code}"{" selected" if code == lang else ""}>{name}</option>'
        for code, name in languages.items()
    )
    page = Template((static / "guide.html").read_text(encoding="utf-8"))
    return HTMLResponse(page.substitute(
        words, lang=lang, options=options,
        claude_listing=listing_link("CLAUDE", {"claude.ai", "claude.com"}, words["listing"]),
    ), headers={"Vary": "Accept-Language"})
