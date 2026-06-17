# 🪙🗺️ Uncle G's Treasure Finder

Ask for anything, anywhere in the world, and Uncle G hunts down the best
**free or very-low-cost** deals for it.

The new version of the Free Finder — add as many items as you want, set your
location and a mile radius, and Uncle G returns ranked "treasures" per item with
prices, sources, and direct links.

**Features**
- 🧺 **Multiple items at once** — add a list; each is hunted in parallel.
- 📍 **Your location + radius** — type a city/ZIP or hit "Use my location"
  (browser geolocation), and set a mile radius to stay local.
- 🌍 Works anywhere in the world.

## How it works

| Service  | Role |
|----------|------|
| **Nebius AI Studio** | The brain — understands your request, builds a search plan, and ranks the finds |
| **Tavily** | The eyes — live web search across marketplaces and classifieds |
| **Composio** | Extra hands — optional augmented search tooling (fails soft if unavailable) |

All API keys stay **server-side**. The browser only ever calls `/api/find`.

## Run it — the easy way (no terminal)

1. Double-click **`Start Uncle G.command`**.
   - First time only: macOS may say "unidentified developer." Right-click the
     file → **Open** → **Open**. You only do this once.
2. A black window opens and sets things up, then your browser opens automatically
   to the app. **The app picks its own open port** (avoiding the macOS AirPlay
   conflict on port 5000), so there's nothing to configure.
3. **Leave that black window open** while you use the app. Close it to stop.

> ⚠️ Don't double-click `index.html` — opening the page as a file gives a
> "failed to fetch" error because the server isn't behind it. Always launch via
> `Start Uncle G.command` and let it open the browser for you.

## Run it — the manual way

```bash
cd uncle-g-treasure-finder
python3 -m venv venv && source venv/bin/activate     # optional but recommended
pip install -r requirements.txt
# keys are already in .env — edit if you want to change them
python app.py
```

Then open <http://localhost:5050> in your browser.

## Files

```
uncle-g-treasure-finder/
├── app.py                 # Flask backend (Nebius + Tavily + Composio)
├── templates/index.html   # The Treasure Finder web UI
├── requirements.txt
├── .env                   # your real keys (keep private)
└── .env.example           # template for sharing
```

## Put it online (a real public web app)

To give it a public URL anyone can visit (great for a demo or submission):

1. Push this folder to a GitHub repo (don't commit `.env` — it's gitignored).
2. Go to [render.com](https://render.com) → **New** → **Blueprint** → pick the repo.
   `render.yaml` and `Procfile` are already included.
3. In the Render dashboard, add your three keys as environment variables:
   `NEBIUS_API_KEY`, `TAVILY_API_KEY`, `COMPOSIO_API_KEY`.
4. Deploy. Render gives you a `https://...onrender.com` link — that's your live app.

It runs under **gunicorn** in production (no port juggling — the host sets `$PORT`).

## "Failed to fetch"?

That browser error means the page couldn't reach the backend. Almost always one of:

1. **The server isn't running.** Run `python app.py` first and leave it open.
2. **You opened the HTML file directly** (double-clicked it / `file://...`). You
   must open **http://localhost:5050** so the page and the API share an origin.
3. **A key is missing.** The bar under the search button shows what's connected;
   check `.env`.

The app now shows the real reason on screen instead of a blank failure.

> Note on radius: it's an *approximate* local filter — Uncle G biases queries and
> ranking toward your area, but listings rarely expose exact GPS coordinates.

## Notes

- Change the LLM with `NEBIUS_MODEL` in `.env` (any Nebius-hosted chat model).
- `GET /api/health` shows which keys are detected.
- Composio is optional: if its search toolkit isn't set up, the app still works
  on Nebius + Tavily alone.
- **Keep `.env` private** — don't commit it or share it. Rotate keys if exposed.
