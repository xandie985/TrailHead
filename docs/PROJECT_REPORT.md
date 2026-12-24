# Trailhead project report

State of the code on 2026-12-24, version 0.3.2. For the reasoning and measurements behind the algorithms see [RESEARCH.md](RESEARCH.md); for future work see [ROADMAP.md](ROADMAP.md).

## Status

| Area | State | Checked by |
|---|---|---|
| GPX loading, statistics, places, elevation lookup | Works | Tests. **Live calls to Overpass and Open-Meteo have not succeeded yet**: from the development machine, Overpass dropped every connection and Open-Meteo had no quota left for the shared address |
| Stage planner, walking-time models | Works | Tests, including brute-force comparison |
| Navigation: matching, off-route, arrival times, spoken alerts | Works in simulation | Tests and browser test |
| Navigation with a real phone's GPS | Built, **not tested outdoors** | Browser test with a faked position only |
| First-aid lookup | Works | Tests and benchmark. **No medical review** |
| Local language model, speech recognition | Built, optional. The language model was benchmarked on its own ([results](LOCAL_MODELS.md)); neither has been run inside the app | Tests with stand-ins, benchmark |
| Offline basemap | Works for the example route (2.9 MB); other areas show the route alone or online tiles | Browser tests |
| Journal and trek report | Works, for the visitor's session only | Tests and browser test |
| Hugging Face Space [`sxandie/TrailHead`](https://huggingface.co/spaces/sxandie/TrailHead) | Deployed by hand on 2026-12-24 | Loads with route, height profile and offline map; the other tabs were tested locally only |
| Android and web app ([`app/`](https://github.com/xandie985/TrailHead/tree/main/app)) | Foundations built: offline map, GPX import and export, route statistics. No recording or guidance yet | Unit, golden-fixture and browser tests; the APK is tested on an emulator in airplane mode. Also used without internet and on city trips on a Pixel 10, where the map ran at 120 frames per second. **Not tried on a low-end phone or on a hike** |

## Modules

| Path | Purpose |
|---|---|
| `app.py` | Entry point: web server on port 7860 or `PORT` |
| `trailhead/config.py` | Paths, limits and thresholds |
| `trailhead/core/geo.py`, `simplify.py` | Distances, projection, coordinate formats, line simplification |
| `trailhead/core/elevation.py`, `timing.py` | Ascent and descent, walking time, pace learning |
| `trailhead/core/matching.py`, `offroute.py`, `hud.py`, `navigator.py` | Position on the route, alerts, live state. `navigator.py` also holds the simulated hiker |
| `trailhead/core/filtering.py`, `synthetic.py` | GPS filter and smoother; synthetic noise for benchmarks and the lab |
| `trailhead/core/stages.py`, `taxonomy.py` | Day stages; place types |
| `trailhead/services/` | GPX reading and writing, Overpass, Open-Meteo, readiness check |
| `trailhead/ai/` | First-aid retrieval and answers, optional models, trek report |
| `trailhead/storage/session.py` | One visitor's places and journal |
| `trailhead/ui/` | Gradio tabs, HTML rendering, map script (`static/map.js`) |
| `site/` | Static project page for GitHub Pages, published by `pages.yml` once Pages is switched on |
| `spec/`, `benchmarks/`, `tests/` | Algorithm specification with fixtures, measurements, tests |

All distances are metres, times seconds and coordinates WGS84 degrees until they are displayed.

## Workflows

**Plan.** A GPX file is checked (size, point count, no document type declarations), then turned into a `Route`: distances, smoothed climb, checkpoints each kilometre and located places. Missing heights and nearby places are looked up online once and cached by file content. The planner splits the route into days.

**Walk.** The device's GPS or the simulated hiker feeds fixes to one `Navigator`. Each fix is matched to the route, checked for leaving it, and turned into distances, arrival times and at most one spoken cue. The simulator uses exactly the same path as live GPS.

**First aid.** A question is checked for emergency phrases, then searched in the guide. A match is quoted in full with its sources; no match is said plainly. If a language model is installed, the visitor can ask for a summary, shown above the quoted text and labelled as generated.

**Release.** Pushes and pull requests run lint and tests. A push to `main` also deploys to the Hugging Face Space, once `HF_SPACE` and `HF_TOKEN` are set.

## Defects found and fixed

Audit of the first prototype (commit `e1d217e`). The code it describes is in the git history.

| ID | Defect | Now |
|---|---|---|
| D1 | "Clear tagged waypoints" crashed | Rewritten and tested |
| D2 | Bundled map tiles were never served | Static files are served by the web server and tested |
| D3 | Without a model, chest pain, altitude headache and severe bleeding all got ankle-sprain advice marked "cited", from a guide section that does not exist | No canned answers: quoted text or a refusal |
| D4 | Progress could jump between 0 % and 100 % on a loop | Segment matching with continuity |
| D5 | Waypoint ids collided after deletions | Ids are never reused |
| D6 | Two files with the same name shared cached data | Cache keyed by content |
| D7 | Duplicated and dead interface code | One navigator for GPS and simulation |
| D8 | One slow AI request blocked everyone and could disable the model for good | Lock with timeout; the model rests after failures and recovers |
| D9 | A personal email address was sent to outside services | Project URL instead |
| D10 | Optional AI packages were required to install | Separate `requirements-ai.txt` |
| D11 | No tests or CI; 28 MB of images | Tests and CI; about 0.4 MB of images and a 2.9 MB map |
| D12 | Mixed units and scattered constants | SI units, constants in one place |
| D13 | Bulk download of OpenStreetMap tiles, against their policy | Removed |
| D14 | Visitors could read and delete each other's journal and positions | Storage per visitor, tested with two browsers |
| D15 | Place names were put into the page without escaping, so a GPX file could run a script | Escaped everywhere, tested |

### Found in review of the rebuild

Separate reviews of correctness, security and medical content, before release. Each fix has a regression test unless noted.

| Defect | Now |
|---|---|
| The map stayed blank on about one page load in ten, when its script arrived after the first calls | Calls wait in a queue until the script is ready |
| One long chat message (25 kB) froze the server for every visitor for 19 s | Questions are cut at 2,000 characters; pattern matching is bounded |
| A crafted 2.6 MB GPX file took over 80 s of CPU | Tighter limits on length, points and waypoints; the worst file tried takes about 10 s (measured by hand) |
| Uploads and downloads stayed on the server's disk | Downloads are built in the browser; uploads are deleted after about an hour |
| Gradio would fetch any web address given as a file | Refused before Gradio sees it |
| "Mark a place" always failed | Fixed |
| "Download my data" gave the previous version of the journal | Built at the moment of the click |
| Pause was sometimes undone by a timer tick already running | The timer is only ever started by Start walk or Take a wrong turn |
| One very inaccurate GPS fix could move the hiker to the other leg of an out-and-back for good | Such fixes no longer change progress |
| A spring passed twice on an out-and-back counted once | Every pass counts for water, exits and overnight stops |
| Journal entries after the first were saved but not shown | Plain tables instead of Gradio's |
| First-aid text: seven gaps or unclear sentences, such as cooling advice that contradicted the cited guideline | Corrected against the sources by an automated check. Still no medical review |

The old images remain in the git history, so a full clone is still about 29 MB.
