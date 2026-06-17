"""
Uncle G's Treasure Finder
=========================
Ask for any number of items, anywhere in the world, within a mile radius of
your location, and Uncle G hunts down the best FREE or very-low-cost deals.

Stack
-----
- Nebius AI Studio  -> the brain (query understanding + ranking/formatting)
- Tavily            -> the eyes (live web search for deals)
- Composio          -> extra hands (optional augmented search tooling)

All API keys stay server-side. The frontend only ever talks to /api/find.
"""

import os
import json
import logging
import traceback
from concurrent.futures import ThreadPoolExecutor

from flask import Flask, request, jsonify, render_template
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("treasure-finder")

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
NEBIUS_API_KEY = os.environ.get("NEBIUS_API_KEY", "")
NEBIUS_BASE_URL = os.environ.get("NEBIUS_BASE_URL", "https://api.studio.nebius.com/v1/")
NEBIUS_MODEL = os.environ.get("NEBIUS_MODEL", "meta-llama/Meta-Llama-3.1-70B-Instruct")

TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "")
COMPOSIO_API_KEY = os.environ.get("COMPOSIO_API_KEY", "")

HTTP_TIMEOUT = 30  # seconds per external call

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__, template_folder=BASE_DIR)


# ---------------------------------------------------------------------------
# Lazy clients (so the app still boots if a key is missing)
# ---------------------------------------------------------------------------
def get_nebius():
    from openai import OpenAI
    if not NEBIUS_API_KEY:
        raise RuntimeError("NEBIUS_API_KEY is not set.")
    return OpenAI(base_url=NEBIUS_BASE_URL, api_key=NEBIUS_API_KEY, timeout=HTTP_TIMEOUT)


def get_tavily():
    from tavily import TavilyClient
    if not TAVILY_API_KEY:
        raise RuntimeError("TAVILY_API_KEY is not set.")
    return TavilyClient(api_key=TAVILY_API_KEY)


def where_str(location, radius):
    """Human-readable location+radius used in prompts and queries."""
    location = (location or "").strip()
    if location and radius:
        return f"within {radius} miles of {location}"
    if location:
        return f"in {location}"
    return "anywhere / global"


# ---------------------------------------------------------------------------
# Step 1 — Nebius understands the request and builds a hunt plan
# ---------------------------------------------------------------------------
PLAN_SYSTEM = """You are Uncle G, a world-class bargain hunter.
Given an item a person wants and a location/radius, produce a JSON search plan
to find FREE or very-low-cost deals nearby.

Return ONLY valid JSON:
{
  "item": "<short name of what they want>",
  "queries": ["<2-3 specific web search queries to find free/cheap local deals>"]
}
Bake the location into the queries. Use terms like "free", "cheap", "used",
"clearance", "giveaway", "marketplace", "classifieds", and the place name.
Keep queries short and search-engine friendly."""


def build_plan(client, item, location, radius):
    msg = f"Item wanted: {item}\nArea: {where_str(location, radius)}"
    resp = client.chat.completions.create(
        model=NEBIUS_MODEL, temperature=0.4,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": PLAN_SYSTEM},
                  {"role": "user", "content": msg}],
    )
    try:
        plan = json.loads(resp.choices[0].message.content)
    except (json.JSONDecodeError, TypeError):
        plan = {}
    if not plan.get("queries"):
        base = f"free {item}".strip()
        loc = (location or "").strip()
        plan = {"item": plan.get("item", item),
                "queries": [f"{base} {loc}".strip(), f"cheap used {item} {loc}".strip()]}
    plan.setdefault("item", item)
    return plan


# ---------------------------------------------------------------------------
# Step 2 — Tavily (+ optional Composio) hunt the live web
# ---------------------------------------------------------------------------
def tavily_search(client, query):
    res = client.search(query=query, search_depth="basic", max_results=5,
                        include_answer=False, timeout=HTTP_TIMEOUT)
    out = []
    for r in res.get("results", []):
        out.append({"title": r.get("title", ""), "url": r.get("url", ""),
                    "snippet": (r.get("content") or "")[:400],
                    "score": r.get("score", 0), "source": "tavily"})
    return out


def composio_search(query):
    """Optional widen-the-net via Composio. Fails soft if unavailable."""
    if not COMPOSIO_API_KEY:
        return []
    try:
        from composio import Composio
        composio = Composio(api_key=COMPOSIO_API_KEY)
        result = composio.tools.execute("COMPOSIO_SEARCH_SEARCH",
                                        arguments={"query": query}, user_id="uncle-g")
        data = result.get("data", result) if isinstance(result, dict) else {}
        items = data.get("results") or data.get("organic") or []
        return [{"title": r.get("title", ""),
                 "url": r.get("url") or r.get("link", ""),
                 "snippet": (r.get("snippet") or r.get("description") or "")[:400],
                 "score": 0.5, "source": "composio"} for r in items[:4]]
    except Exception as e:  # noqa: BLE001
        log.info("Composio search skipped: %s", e)
        return []


def hunt(tavily_client, plan):
    found, seen = [], set()
    for q in plan["queries"][:3]:
        for hit in tavily_search(tavily_client, q) + composio_search(q):
            u = hit["url"]
            if u and u not in seen:
                seen.add(u)
                found.append(hit)
    return found


# ---------------------------------------------------------------------------
# Step 3 — Nebius ranks the loot into clean "treasures"
# ---------------------------------------------------------------------------
RANK_SYSTEM = """You are Uncle G ranking bargain finds.
From the raw search hits, pick the best FREE or very-low-cost options for the
item, preferring ones in or near the requested area. Return ONLY valid JSON:
{
  "treasures": [
    {"name":"<what it is>","price":"<'Free' or price/estimate; 'Unknown' if unclear>",
     "why":"<one short line on why it's a great find>",
     "source":"<site/marketplace name>","url":"<link>"}
  ],
  "tip": "<one friendly Uncle-G tip>"
}
Cheapest/most-relevant first. Max 6 treasures. Only use the given URLs.
Drop anything irrelevant, spammy, or not a real deal."""


def rank(client, item, location, radius, hits):
    if not hits:
        return {"treasures": [], "tip": "No live deals found — try broadening the request or radius."}
    compact = [{"title": h["title"], "url": h["url"], "snippet": h["snippet"]} for h in hits[:20]]
    resp = client.chat.completions.create(
        model=NEBIUS_MODEL, temperature=0.3,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": RANK_SYSTEM},
                  {"role": "user", "content": json.dumps(
                      {"item": item, "area": where_str(location, radius), "hits": compact})}],
    )
    try:
        return json.loads(resp.choices[0].message.content)
    except (json.JSONDecodeError, TypeError):
        return {"treasures": [], "tip": "Found results but could not rank them cleanly."}


# ---------------------------------------------------------------------------
# Per-item pipeline (run in parallel across items)
# ---------------------------------------------------------------------------
def find_one(item, location, radius):
    nebius = get_nebius()
    tavily = get_tavily()
    plan = build_plan(nebius, item, location, radius)
    hits = hunt(tavily, plan)
    result = rank(nebius, item, location, radius, hits)
    result["item"] = plan.get("item", item)
    result["searched"] = plan.get("queries", [])
    return result


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/health")
def health():
    return jsonify({"ok": True, "nebius": bool(NEBIUS_API_KEY),
                    "tavily": bool(TAVILY_API_KEY), "composio": bool(COMPOSIO_API_KEY)})


@app.route("/api/find", methods=["POST"])
def find():
    body = request.get_json(force=True, silent=True) or {}

    # Accept a list of items, or a single "want" string (comma-splittable)
    items = body.get("items")
    if not items:
        raw = (body.get("want") or "").strip()
        items = [s.strip() for s in raw.replace("\n", ",").split(",") if s.strip()]
    items = [i for i in (items or []) if i][:6]  # cap at 6 items

    location = (body.get("location") or "").strip()
    try:
        radius = int(body.get("radius") or 0)
    except (ValueError, TypeError):
        radius = 0

    if not items:
        return jsonify({"error": "Tell Uncle G what you're hunting for."}), 400
    if not NEBIUS_API_KEY or not TAVILY_API_KEY:
        return jsonify({"error": "Server is missing Nebius/Tavily keys in .env."}), 500

    results = [None] * len(items)
    with ThreadPoolExecutor(max_workers=min(4, len(items))) as ex:
        futs = {ex.submit(find_one, it, location, radius): idx for idx, it in enumerate(items)}
        for fut in futs:
            idx = futs[fut]
            try:
                results[idx] = fut.result()
            except Exception as e:  # noqa: BLE001
                log.exception("item failed")
                results[idx] = {"item": items[idx], "treasures": [],
                                "tip": f"Hunt failed for this item: {e}"}

    return jsonify({"location": location, "radius": radius, "results": results})


# Always return JSON for errors (so the frontend never gets an HTML crash page)
@app.errorhandler(404)
def _404(e):
    return jsonify({"error": "Not found. Open the app at http://localhost:5000 (not the HTML file directly)."}), 404


@app.errorhandler(500)
def _500(e):
    return jsonify({"error": "Server error. Check the terminal running app.py for details."}), 500


@app.errorhandler(Exception)
def _any(e):
    log.error("Unhandled: %s\n%s", e, traceback.format_exc())
    return jsonify({"error": f"Server error: {e}"}), 500


def _find_free_port(preferred=5050):
    """Return an open localhost port. Avoids macOS AirPlay (5000) and any
    port already in use, so the app never collides with another program."""
    import socket
    for p in [preferred, 5051, 5052, 8000, 8080, 8765, 0]:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", p))
            chosen = s.getsockname()[1]
            s.close()
            return chosen
        except OSError:
            s.close()
            continue
    return preferred


if __name__ == "__main__":
    import threading
    import webbrowser

    host = os.environ.get("HOST", "127.0.0.1")
    env_port = os.environ.get("PORT")
    port = int(env_port) if env_port else _find_free_port(5050)
    url = f"http://localhost:{port}"

    print("\n" + "=" * 50)
    print("   🪙  Uncle G's Treasure Finder")
    print(f"   Open in your browser:  {url}")
    print("   (it should open automatically in a moment)")
    print("   Keep this window OPEN. Press Control-C to stop.")
    print("=" * 50 + "\n")

    # Open the browser to the exact port we picked — no mismatch possible.
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    app.run(host=host, port=port, debug=False)
