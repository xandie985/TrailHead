---
title: Trailhead
emoji: 🌲
colorFrom: green
colorTo: blue
sdk: gradio
sdk_version: 6.18.0
python_version: "3.11"
app_file: app.py
pinned: false
license: mit
short_description: Trail computer with stage planning and off-route alerts
---

# Trailhead

[![CI](https://github.com/xandie985/TrailHead/actions/workflows/ci.yml/badge.svg)](https://github.com/xandie985/TrailHead/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A trail computer for hikers. Load a GPX route, split it into days, walk it with live guidance and look up first aid. No accounts, no paywall and no cloud AI.

**[▶ Try it live](https://huggingface.co/spaces/sxandie/TrailHead)** &nbsp;·&nbsp; **[Project page](https://xandie985.github.io/TrailHead/)** &nbsp;·&nbsp; [Local model results](docs/LOCAL_MODELS.md)

[![The project page: a pixel-art mountain trail at sunset under the headline "Which small model can you trust on a mountain?"](docs/images/project-page.png)](https://xandie985.github.io/TrailHead/)

## About

Trailhead is an open-source trail computer. In a test of five small language models that run offline, Gemma 4 E2B picked the right first-aid section for 59 of 64 questions, against 46 for keyword search. The [project page](https://xandie985.github.io/TrailHead/) shows the results and their limits.

![Off-route alert with the direction back to the trail](docs/images/navigate.png)

This repository holds the Python showcase. An offline-first Android and web app built on the same algorithms is in [`app/`](https://github.com/xandie985/TrailHead/tree/main/app), as an early preview. It works without internet on a real phone, and draws its map at 120 frames per second on a Pixel 10.

## What it does

| Problem hikers report | What Trailhead does |
|---|---|
| Recorded distance is far too long | Rejects implausible GPS fixes, then filters and smooths the track. Try it in the **GPS lab** tab. |
| No warning after a wrong turn | Detects leaving the route, says how far and in which direction the trail is, and speaks the alert if sound is on. |
| Progress jumps around on loops | Matches position to route segments and uses where you were a moment ago. |
| Multi-day planning is manual | Splits a route into balanced days that end at huts or campsites, and lists water, ways out and long dry stretches. |
| Arrival times ignore you | Starts from slope-aware walking models, then adapts to your observed pace. |
| Unsure what works without signal | A readiness panel checks each item, and says "missing" when it is. See the **Plan** tab. |
| Chatbots invent medical advice | Quotes a sourced first-aid guide word for word, and declines when nothing matches. |

## Results

| Measure | First prototype | Now |
|---|---|---|
| Distance error of a recorded hike, open sky / poor signal | +341 % / +1107 % (raw) | -3 % / +3 % |
| Mean progress error on a loop | 208 m | 7 m |
| False off-route alarms per walk, open sky / poor signal | 18.6 / 72.5 (plain threshold) | 0 / 1.4 |
| Change in total ascent when the same route is sampled differently | 9.0 % | 1.3 % |
| First-aid question answered with the wrong section | 47 % | 3 % |
| Off-topic question answered anyway | 88 % | 6 % |

**How to read these.** GPS noise is simulated over one real route, and the first-aid test questions were written for this project, not collected from users. The numbers compare methods; they do not predict accuracy outdoors. The new first-aid search declines about a quarter of valid questions instead of guessing. [docs/RESEARCH.md](docs/RESEARCH.md) has the full tables, and `benchmarks/` reproduces them.

## Research behind it

[docs/RESEARCH.md](docs/RESEARCH.md) covers 57 papers, articles and technical documents: what each one found, which ideas are implemented, what I changed, and what is left. The main ones in the code:

- **Map matching:** the cost terms of Newson & Krumm (2009), reduced to one known route
- **GPS filtering:** Kalman (1960) with a Rauch–Tung–Striebel smoother, motivated by Ranacher et al. (2016) on why GPS overstates distance
- **Day stages:** the optimal line breaking of Knuth & Plass (1981), applied to huts instead of words
- **Walking time:** Tobler (1993), Naismith (1892) and Langmuir's descent correction
- **First aid:** BM25 retrieval that can abstain, and quoted text by default. In a 2026 trial, people using capable language models chose no better than a control group.

## Architecture

```mermaid
flowchart LR
    GPX[GPX file] --> IO[services<br/>GPX, places, elevation]
    IO --> Route[Route]
    Route --> Plan[core<br/>timing, stages]
    Pos[Device GPS or<br/>simulated walk] --> Nav[core<br/>matching, off-route, HUD]
    Route --> Nav
    Plan --> UI[ui<br/>Gradio + Leaflet]
    Nav --> UI
    Guide[Sourced first-aid guide] --> AI[ai<br/>retrieval, optional local model]
    AI --> UI
    UI <--> Store[storage<br/>one per visitor]
```

- `trailhead/core` is pure computation: no network, no interface.
- `trailhead/services` handles untrusted files and outside APIs.
- `trailhead/ai` works without any model installed. Language and speech models are optional.
- `trailhead/storage` lives in the visitor's session. There is no shared database.
- `spec/` describes the algorithms independently of Python, with test fixtures for the future app.

## Run it

Needs Python 3.11 or newer.

```bash
git clone https://github.com/xandie985/TrailHead.git
cd TrailHead
pip install -r requirements.txt
python app.py
```

Open <http://localhost:7860>. Browsers allow device GPS only on `localhost` or HTTPS.

For AI summaries and voice notes, also run `pip install -r requirements-ai.txt`. The first use downloads the models.

### Develop

```bash
pip install -r requirements-dev.txt
playwright install chromium
ruff check . && ruff format --check .
pytest
python -m benchmarks.bench_navigation   # also bench_planning, bench_retrieval
```

### Deploy to a Hugging Face Space

Set the repository variable `HF_SPACE` (`user/space-name`) and the secret `HF_TOKEN` with write access. Every push to `main` then updates the Space. The deploy replaces all files in the Space.

### Rebuild the offline map

`scripts/build_basemap.py` cuts the area around the example routes out of a daily Protomaps build. Add a GPX file to `trailhead/data/routes/` and run it again to cover more.

## Limits

- **Not a safety device.** It does not call for help, detect falls or warn about weather.
- The first-aid guide has not been reviewed by a medical professional.
- The showcase runs on a server. If you turn on GPS, your positions are sent to that server to be computed. They are kept in memory for your session and not stored. Uploaded files are deleted after about an hour.
- Uploading a GPX file sends its area to OpenStreetMap's Overpass service to find water and shelter, and its points to Open-Meteo if it has no elevation.
- It has not been tested on a real hike.
- The bundled example is a short loop, so the stage planner shows one day. Upload a longer GPX file to see it split a trek.
- The offline map covers the example route only.

## Next

1. Record real walks against a measured reference, and tune the filter on them
2. A clinician's review of the first-aid guide
3. The Android and web app: downloadable maps, background tracking, live guidance

Details are in the [roadmap](docs/ROADMAP.md) and [future scope](docs/RESEARCH.md#future-scope).

## Credits

Places © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL. The bundled offline map is an extract of [Protomaps](https://protomaps.com) made from OpenStreetMap data, under the same licence. Elevation by [Open-Meteo](https://open-meteo.com/), CC BY 4.0, from the Copernicus DEM. Third-party browser code is listed in [VENDORED.md](trailhead/ui/static/VENDORED.md).

Code is under the [MIT licence](LICENSE).
