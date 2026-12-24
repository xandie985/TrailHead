# Research foundations

Trailhead makes claims about distance, climb, time, position and first aid, and each of these is easy to get wrong in a way that looks precise. This document records what the literature, vendor documentation and incident reporting say about those problems, which ideas the code uses, where it departs from them, and what is left to do. The research mostly pushed the design toward being modest: treat GPS and elevation as noisy measurements, keep the raw value next to the processed one, say when there is no answer, and label estimates as estimates.

Status labels describe the Python showcase in this repository. **Implemented** means the behaviour exists in the named module. **Partly** means a simpler form exists, or it is not wired into every path. **Planned** means it is on the [roadmap](ROADMAP.md) (Track A is the future mobile app) and not built. **Rejected** means it was considered and not used. Each reference ends with how much of it was read: **full**, **partial**, **abstract** or **metadata only**. A metadata-only entry is an attribution of an idea, not a claim about the contents. Paths are relative to `trailhead/`.

## Summary

| Idea | Source | Status | Where in code | Changed or left out |
|---|---|---|---|---|
| GPS noise inflates distance | [1] | Implemented | `core/filtering.py`, `ui/tab_lab.py` | Demonstrated on synthetic noise; loaded GPX statistics are not filtered |
| Kalman filter and RTS smoother | [5] [6] | Partly | `core/filtering.py` | Used in the lab demo, not in live navigation; constants set by hand |
| HMM map matching | [7] [8] | Partly | `core/matching.py` | Online greedy step, no Viterbi; matches one route, not a road network |
| Off-route hysteresis | design choice | Implemented | `core/offroute.py` | Return guidance is a straight-line bearing |
| Line simplification | [11] | Implemented | `core/simplify.py` | Distance to the chord segment, not the infinite line |
| Smoothed, thresholded climb | [12] [13] | Implemented | `core/elevation.py` | Distance window instead of point window; own constants |
| Terrain elevation lookup | [14] [15] [17] | Implemented | `services/elevation_api.py` | 90 m DEM via a web API, not an on-device DEM |
| Tobler, Naismith, Langmuir | [18] [19] [20] | Implemented | `core/timing.py` | No rests or fatigue; Tobler is the default |
| Personal pace from own track | [21] [22] | Partly | `core/timing.py`, `core/navigator.py` | One multiplier, not a fitted slope curve |
| Stage planning by dynamic programming | [24] | Implemented | `core/stages.py` | Last day penalised like the others |
| Orienteering and trip design models | [25] [26] | Planned | none | No attraction scores or time windows |
| Vector basemap in one file | [28] [29] | Yes, for the example area | `ui/static/map.js`, `services/readiness.py`, `scripts/build_basemap.py` | 2.9 MB for about 14 km² up to zoom 15 |
| No prefetch from OSM public tiles | [27] | Implemented | `ui/static/map.js` | Public tiles are only viewed online, with attribution; nothing is downloaded in advance |
| Local-first data, CRDT sync | [30] [31] | Planned | `storage/session.py` | Per-session memory with JSON export only |
| Adaptive location sampling | [32]-[34] | Planned | `ui/static/map.js` | Fixed high-accuracy watch, at most one fix per second |
| BM25 with abstention | [35] [36] [38] | Implemented | `ai/retrieval.py` | Own thresholds and synonym list; no dense retrieval |
| Extractive answers, optional generation | [37] [40] [41] | Implemented | `ai/guide.py`, `ai/llm.py` | Generation is opt-in and shown above the guide text |
| Condition reports with expiry and provenance | [46] [47] [48] | Planned | none | Track A |

## 1. GPS error and recorded distance

**Finding.** When fixes are frequent, random position error makes the summed path length systematically too long; how much depends on how strongly successive errors are correlated, and strongly correlated errors largely cancel [1]. Phone accuracy varies with hardware and surroundings. An older study of assisted GPS phones reported static outdoor median horizontal errors of 5.0 to 8.5 m [2]; an urban study of an iPhone 6 reported 7 to 13 m average [3]; at 15 forest sites, results differed greatly even between identical phones, and the best dual-frequency device reached 4.56 m DRMS [4].

**For Trailhead.** Summing raw fixes is wrong by construction, and no single accuracy figure can be assumed. The old cited studies are static or urban, so none of them gives the error of a moving walker on a mountain path.

**What we did.** `filter_track` reports raw and filtered distance side by side. The lab tab shows the effect on a known path with synthetic error and a rest stop.

**Limitation.** The error model in the filter is white noise, while real error is correlated in time. It removes jitter and spikes, not slow drift. Results on simulated noise say how the method behaves, not how accurate it is outdoors.

**Measured** (synthetic noise over the bundled 3.5 km route, 5-minute rest, 10 seeds, mean; `python -m benchmarks.bench_navigation`):

| Method | Distance error, open sky | Distance error, poor signal | RMSE, open / poor | Metres "walked" at rest, open / poor |
|---|---|---|---|---|
| Raw fixes | +341 % | +1107 % | 11.6 / 23.1 m | 1342 / 4045 |
| Outlier gates only | +173 % | +599 % | 5.9 / 15.1 m | 844 / 2280 |
| Forward Kalman (usable live) | +13 % | +69 % | 5.7 / 14.7 m | 14 / 443 |
| Kalman + RTS (after the hike) | -3 % | +3 % | 5.3 / 12.6 m | 7 / 98 |

Two caveats. On noise-free input the smoother cuts corners and reads 4.5 % short. Most of the gain in RMSE comes from rejecting outliers, not from the Kalman filter; the filter's benefit is in distance.

## 2. Filtering and map matching

**Finding.** The Kalman filter gives a recursive estimate under linear-Gaussian assumptions [5], and the Rauch-Tung-Striebel pass improves past estimates using later data [6]. Newson and Krumm cast map matching as a hidden Markov model: a Gaussian emission on the distance from fix to road, an exponential transition on the gap between straight-line and route distance, decoded with Viterbi; their test data was 1 Hz driving data [7]. Valhalla's Meili documents the same model and notes that transitions need shortest-path computations [8]. OSRM offers a match service that takes GPS precision as a per-point radius [9]. Probabilistic matching has also been adapted to sparse smartphone data [10]. Douglas-Peucker reduces the points in a line [11].

**For Trailhead.** A hiker follows one planned route, so the hard part is not choosing among streets. It is choosing where along the route the walker is when the route loops or doubles back.

**What we did.** The filter is a constant-velocity Kalman filter with an accuracy gate, a speed gate, an innovation gate, a restart after repeated rejections, a clamp for stationary periods and an optional RTS pass. The matcher projects each fix onto route segments, scores offset, along-route jump (backward jumps cost more) and optionally heading, and flags ambiguity.

**Limitation.** The matcher is not Newson-Krumm: it commits greedily from the previous distance instead of decoding a sequence, and its transition term is along-route jump, not the route-versus-great-circle difference. A wrong early choice can persist, and without history the earliest pass wins. Live navigation feeds raw fixes and their reported accuracy to the matcher, not filtered ones.

**Measured** (one noisy fix per 5 s, 10 seeds):

| Method | Mean progress error, loop | Mean progress error, out-and-back |
|---|---|---|
| Nearest vertex (first prototype) | 208 m | 603 m |
| Segment + continuity | 6.8 m | 5.9 m |
| Segment + continuity + heading | 5.4 m | 5.1 m |

On the loop, the old method jumped by up to 88 % of the route. With 10,000 route points a match takes about 0.4 ms, against 6 ms before (one machine).

Off-route alerts add hysteresis: beyond 50 m (widened by poor accuracy) for 15 s before alarming, back within 30 m to clear.

**Measured** (10 seeds): with open sky the plain threshold raised 18.6 false alarms per walk and the state machine none; with poor signal, 72.5 against 1.4. Neither missed the real detour. The price is delay: about 15 s instead of 1 s.

## 3. Elevation

**Finding.** Total climb depends on the source of heights and on processing. Strava describes using barometer data when present, otherwise a basemap lookup, then smoothing and a threshold, and warns that coarse DEMs can inflate totals in mountains [12]. A cycling study found devices consistent within a brand but differing by up to 3% between two brands, with one vendor's elevation correction raising total gain by 5 to 10% [13]. Copernicus GLO-30 is a surface model (it includes vegetation and buildings) with stated absolute vertical accuracy under 4 m at 90% confidence [14]. It outperformed other global 1-second DEMs in high-relief test areas [15]; SRTM is the older baseline [16]. The API used here serves the 90 m product, GLO-90 [17].

**For Trailhead.** There is no true "gain" figure to recover from noisy heights. The goal is a number that does not change much when the same walk is sampled differently.

**What we did.** Heights are averaged over a 50 m distance window by exact piecewise-linear integration, then climb is accumulated with a 3 m hysteresis, so a long gentle rise counts in full. Missing elevation is reported as missing, not zero.

**Limitation.** The window and threshold are our choices, not calibrated against surveyed climbs. Short real undulations are removed. A 90 m surface model can misstate narrow ridges and gorges.

**Measured** (`python -m benchmarks.bench_planning`): resampling the same profile at six densities moved the old method's ascent by 9.0 % and the new one's by 1.3 %. This measures stability only; there is no surveyed ground truth.

## 4. Walking time

**Finding.** Naismith's 1892 rule is about one hour per 3 miles plus one hour per 2000 ft of ascent, and Langmuir later added descent corrections [19] [20]. Tobler's function makes speed an exponential of slope, fastest on a slight descent [18]. Campbell et al. note that the older functions rest on very small or secondary data, that Tobler's was fitted to 1950 data without reported fit statistics, and that Langmuir's correction has an implausible jump at -12 degrees; from 421,247 hikes, jogs and runs they built percentile models that show wide variation between people [21]. A follow-up on nearly 2,000 AllTrails hikes reports that its median model beat existing slope functions on independent test data [22]. A UK study of almost 88,000 km of tracks found lower error than established functions by adding walking slope, hill slope, terrain type and obstruction [23].

**For Trailhead.** A single predicted duration hides large individual variation, so the walker's own pace matters more than the choice of textbook curve.

**What we did.** All three rules are selectable. During navigation, the median ratio of observed to predicted time over recent windows becomes a pace factor, bounded to 0.5 to 2.0.

**Limitation.** No rests, fatigue, load, weather or terrain class (an off-path factor exists in the functions but routes carry no surface data). The formulae for Naismith and Langmuir were taken from the secondary account in [21]; the originals were not read.

**Measured:** for the bundled route the models give 1.31 h (Naismith), 1.43 h (Langmuir) and 1.92 h (Tobler). There is no ground truth, so this only shows how far the models disagree.

## 5. Multi-day stages

**Finding.** Knuth and Plass choose line breaks by optimising a penalty over the whole paragraph instead of filling one line at a time [24]. Choosing which places to visit under a time budget is the orienteering problem [25], and tourist trip design extends it [26].

**For Trailhead.** Splitting a fixed route at huts is the line-breaking shape: ordered breakpoints and a cost per segment. It is not orienteering, because the route is already chosen.

**What we did.** Dynamic programming over sleep places near the route minimises first the number of unsheltered nights, then the squared deviation from a target day, under a maximum day length. The plan also lists water, bail-out points and the longest dry stretch.

**Limitation.** The walk from route to hut is not added to the day. Hut capacity, opening season and booking are unknown.

**Measured** (200 synthetic flat routes, target 6 h, maximum 8 h): mean cost 8.2 h² for dynamic programming, 10.1 for the greedy stop nearest the target and 11.0 for the greedy farthest stop. The greedy plans were worse on 51 and 73 of the 200 routes and never better. The test suite also checks the planner against brute force on 150 small instances.

## 6. Offline maps and local data

**Finding.** The OpenStreetMap Foundation's tile policy does not permit offline use or bulk prefetch from its public servers [27]. PMTiles is a single-file tile archive read with HTTP range requests, and can be drawn by MapLibre or Leaflet [28] [29]. Local-first software keeps the primary copy on the user's device [30]; CRDTs let replicas merge without coordination [31].

**What we did.** The showcase vendors Leaflet and protomaps-leaflet, so map code needs no CDN, and `services/readiness.py` checks a bundled PMTiles file by checksum and route coverage. Without a covering file the user can ask for public OpenStreetMap tiles online, with attribution and no prefetch. MapLibre is reserved for Track A.

**Limitation.** The showcase is a server-side Gradio app: each GPS fix travels to Python. It demonstrates offline preparation but does not work without a connection to its server. Terrain and place lookups for uploaded routes are online calls. The offline map covers only the example route; elsewhere the map shows the route alone unless the visitor asks for online tiles.

## 7. Battery-aware location

**Finding.** EnTracked schedules position updates from estimated error and movement [32]. RAPS turns GPS on less often using cues such as the accelerometer and reported more than 3.8 times longer phone lifetime than always-on GPS in an urban setting [33]. Android's guidance is to request the longest interval and lowest accuracy that work, and to batch updates; background access is limited since API 26 [34].

**What we did.** Nothing adaptive. A browser page cannot schedule the GPS radio or run reliably in the background.

**Limitation.** No battery claim is made. This is Track A work, and the RAPS figure comes from a different setting and era.

## 8. Retrieval and safe first aid

**Finding.** BM25 is a long-standing lexical ranking function [35]; across the BEIR benchmark it was a robust baseline that dense retrievers often failed to beat zero-shot [36]. Retrieval-augmented generation grounds a generator in retrieved text [37]. A system may refuse to answer to trade coverage for risk [38], a topic surveyed for language models [39]. In a preregistered study of 1,298 people, models alone identified conditions in 94.9% of cases, but people using them did so in under 34.5%, no better than the control group [40]. Wilderness Medical Society guidelines cover heat illness, frostbite and hypothermia [41]-[43].

**For Trailhead.** A good model score is not evidence that a stressed person gets a good answer. On a safety question, a visible source and an honest refusal are worth more than fluency.

**What we did.** BM25 over a small bundled guide whose sections list their sources, with hand-written lay-phrase synonyms and an abstention rule on score and query coverage. Emergency phrases trigger a "call 112" line independently of retrieval. A local model (default `gemma-1.1-2b-it`, family report [44]) runs only when the user ticks the summary box, is labelled as AI-generated, and never replaces the guide text. Voice notes use Whisper through whisper.cpp when installed [45].

**Limitation.** The guide has not been reviewed by a medical professional. An automated fact-check opened every cited page and compared the text with it; the differences it found were corrected. That is not a substitute for a clinician. Keyword rules miss phrasings and over-trigger on negations. The benchmark queries were written by the project, so they are not real user queries. We found no reviewed study we could rely on for medical question answering by models of this size on a device.

**Measured** (test split: 64 answerable and 16 off-topic queries; 95 % bootstrap intervals; `python -m benchmarks.bench_retrieval`):

| System | Right section first | Wrong section first | Answered an off-topic query |
|---|---|---|---|
| Keyword overlap (first prototype) | 0.53 [0.41, 0.66] | 0.47 | 0.88 |
| BM25 | 0.56 [0.44, 0.67] | 0.05 | 0.00 |
| BM25 + synonyms | 0.72 [0.61, 0.83] | 0.05 | 0.00 |
| As shipped (BM25 + synonyms, thresholds in `ai/retrieval.py`) | 0.72 | 0.03 | 0.06 |

The main gain is the drop in wrong answers: when the new system fails, it says so. All queries were written by the project, and test totals were visible during tuning, so treat these numbers as optimistic.

## 9. Crowdsourced map and trail data

**Finding.** In London and England, OpenStreetMap positions were on average about 6 m from Ordnance Survey, with about 80% motorway overlap [46]; that says nothing about mountain paths. Quality assessment of volunteered geographic information is a field of its own [47]. Alberta Parks reported many rescue incidents caused by unreliable information from a crowdsourced app (AllTrails said its listings were current) [48].

**What we did.** OpenStreetMap places come with attribution, and user waypoints stay private to the session. Readiness says when no water or shelter is mapped instead of implying there is none.

**Limitation.** No freshness, confidence or condition information. A mapped spring may be dry.

## 10. What causes hiking incidents

**Finding.** In nine years of Austrian Alps fall accidents (5,368 accidents, 5,665 victims), 75.3% fell while descending, 80.9% were on a marked trail or small path, and 5.8% died [49]. A follow-up of 405 victims reports a mean age near 56 and frequent defective vision [50]. In England and Wales, mountain rescue callouts reached 3,842 in 2024; the organisation's chief executive said it was hard to give a definitive reason for the rise among younger people, while noting that navigation apps are not always suitable [51] (news, not causal evidence).

**For Trailhead.** Staying on the route does not remove the main hazard in [49], which is falling on a trail, often downhill. An app can help with timing, turnaround decisions, alerting and passing on a position; it cannot prevent a slip.

**What we did.** An SOS panel with coordinates, spoken off-route alerts, and time estimates.

**Limitation.** No fall detection, no message sending, no daylight or weather warnings. Trailhead is not a safety device.

## 11. Small models on the device

**Finding.** Weights can be stored in 4 bits, either after training [52] or with quantisation in the training loop [53], and models can be designed or trained for phone budgets [54] [55]. Weights can also be streamed from flash storage to save memory [56]. A model's reply can be forced into a given shape during decoding [57].

**What we did.** Compared five small models on the first-aid questions, constraining the choice of section with a grammar. See [LOCAL_MODELS.md](LOCAL_MODELS.md). We used published quantised files and did no quantisation or training ourselves.

**Limitation.** Measured on a cloud processor, not a phone.

## Future scope

Effort: S (days), M (one to three weeks), L (a month or more).

| Rank | Idea (roadmap track) | Source | Expected benefit | Effort | How we would evaluate it |
|---|---|---|---|---|---|
| 1 | Record real tracks with a measured reference and tune the filter (S0, A2) | [1] [4] | Replaces synthetic evidence; fitted constants | M | Distance error and stationary drift on held-out walks against roadmap targets (proposed, not met or measured in the field) |
| 2 | Clinician review of the guide; openly licensed source text (S2, A6) | [40]-[43] | Largest reduction in harm risk | M | Reviewer sign-off per section; independently written query set |
| 3 | Viterbi over a sliding window, filtered fixes into navigation (S1) | [7] | Recovers from wrong early matches | M | Same loop and out-and-back benchmark, plus alert delay |
| 4 | On-device position, adaptive sampling, foreground service (A2) | [32]-[34] | Works offline, screen off | L | Battery per hour and alert latency on named phones |
| 5 | Offline basemap packs and on-device DEM (A1) | [14] [28] | Real offline use | L | Airplane-mode end-to-end test; pack size |
| 6 | Slope-speed curve fitted to the user, with a range (A5) | [21]-[23] | Honest arrival windows | M | Time error on the user's later hikes vs Tobler and Naismith |
| 7 | Condition reports with expiry and provenance (A4) | [30] [31] [47] [48] | Fewer stale facts | L | Merge tests across devices; share of reports expired correctly |
| 8 | Offline routing and optional-peak selection (A3) | [25] [26] | Detours and reroutes | L | Route validity against OSM; solution gap vs exact solver on small cases |
| 9 | Hybrid lexical and dense retrieval, only if it wins (A6) | [36] | Handles unseen phrasing | M | False-answer rate must not rise at equal recall |

## Questions this raises

1. **Why BM25 and not embeddings?** The corpus is small, BM25 is a strong zero-shot baseline [36], it needs no model download, and a match can be explained by its words. Paraphrase is its weakness, partly patched by a synonym list. No embedding comparison has been run here.
2. **Why a Kalman filter and not a particle filter?** One walker, roughly Gaussian position error and no multi-path hypothesis to track in the filter itself; route ambiguity is handled by the matcher. A particle filter would be worth revisiting if matching and filtering were fused.
3. **Why extractive by default?** A small model can drop or invent a step, and people do not automatically benefit from capable models [40]. The guide text is checkable.
4. **Why dynamic programming and not greedy for stages?** Greedy commits to a long first day and can leave a poor last one. Dynamic programming is optimal for this cost, over the candidate stops given.
5. **Why not Viterbi?** Navigation needs an answer per fix and the search space is one route. A greedy step with continuity is simple and testable; windowed decoding is future work.
6. **Why two thresholds and a dwell for off-route?** One threshold chatters when error is near the limit. The price is a later alarm.
7. **Why can two apps report different climb for the same walk?** Different height sources, smoothing and thresholds [12] [13]. Trailhead states its method rather than claiming to be correct.
8. **Why not cache OpenStreetMap tiles for offline use?** The policy forbids it [27].
9. **Why no CRDTs yet?** There is one user and no sync. They become relevant with shared condition reports.
10. **What would you not claim?** Field accuracy, battery life, medical validation, or full offline operation in this showcase.

## References

1. Ranacher, Brunauer, Trutschnig, Van der Spek, Reich. "Why GPS makes distances bigger than they are." IJGIS 30(2):316-333, 2016. https://doi.org/10.1080/13658816.2015.1086924 (partial)
2. Zandbergen, Barbeau. "Positional accuracy of assisted GPS data from high-sensitivity GPS-enabled mobile phones." J. Navigation 64(3):381-399, 2011. https://doi.org/10.1017/S0373463311000051 (abstract)
3. Merry, Bettinger. "Smartphone GPS accuracy study in an urban environment." PLoS ONE 14(7):e0219890, 2019. https://doi.org/10.1371/journal.pone.0219890 (abstract)
4. Purfürst. "Evaluation of static autonomous GNSS positioning accuracy using single-, dual-, and tri-frequency smartphones in forest canopy environments." Sensors 22(3):1289, 2022. https://doi.org/10.3390/s22031289 (abstract)
5. Kalman. "A new approach to linear filtering and prediction problems." J. Basic Engineering, 1960. https://doi.org/10.1115/1.3662552 (metadata only)
6. Rauch, Tung, Striebel. "Maximum likelihood estimates of linear dynamic systems." AIAA Journal, 1965. https://doi.org/10.2514/3.3166 (metadata only)
7. Newson, Krumm. "Hidden Markov map matching through noise and sparseness." ACM SIGSPATIAL GIS 2009, 336-343. https://doi.org/10.1145/1653771.1653818 (partial)
8. Valhalla documentation. "Meili: map matching in a programmer's perspective." https://valhalla.github.io/valhalla/contributing/architecture/meili/algorithms/ (full)
9. OSRM API documentation v5.24.0, match service. https://project-osrm.org/docs/v5.24.0/api/ (partial)
10. Bierlaire, Chen, Newman. "A probabilistic map matching method for smartphone GPS data." Transportation Research Part C, 2013. https://doi.org/10.1016/j.trc.2012.08.001 (metadata only)
11. Douglas, Peucker. "Algorithms for the reduction of the number of points required to represent a digitized line or its caricature." Cartographica 10(2):112-122, 1973. https://doi.org/10.3138/FM57-6770-U75U-7727 (abstract)
12. Strava Help Center. "Elevation." https://support.strava.com/en-us/articles/15401909-elevation (full)
13. Menaspà, Impellizzeri, Haakonssen, Martin, Abbiss. "Consistency of commercial devices for measuring elevation gain." Int. J. Sports Physiology and Performance 9(5):884-886, 2014. https://doi.org/10.1123/ijspp.2013-0232 (abstract)
14. Copernicus Data Space Ecosystem. "Copernicus DEM." https://dataspace.copernicus.eu/explore-data/data-collections/copernicus-contributing-missions/collections-description/COP-DEM (full)
15. Guth, Geoffroy. "LiDAR point cloud and ICESat-2 evaluation of 1 second global digital elevation models: Copernicus wins." Transactions in GIS 25(5):2245-2261, 2021. https://doi.org/10.1111/tgis.12825 (abstract)
16. Farr et al. "The Shuttle Radar Topography Mission." Reviews of Geophysics, 2007. https://doi.org/10.1029/2005RG000183 (metadata only)
17. Open-Meteo. "Elevation API." https://open-meteo.com/en/docs/elevation-api (full)
18. Tobler. "Three presentations on geographical analysis and modeling." NCGIA Technical Report 93-1, 1993. https://escholarship.org/uc/item/05r820mz (metadata only)
19. Langmuir. "Mountaincraft and Leadership." 1984. No link; cited through [21] (metadata only)
20. Naismith. Walking-time rule, 1892. No link; original not read, cited through [21] (metadata only)
21. Campbell, Dennison, Butler, Page. "Using crowdsourced fitness tracker data to model the relationship between slope and travel rates." Applied Geography 106:93-107, 2019. https://doi.org/10.1016/j.apgeog.2019.03.008 (partial; manuscript https://par.nsf.gov/servlets/purl/10097294)
22. Campbell, Dennison, Thompson. "Predicting the variability in pedestrian travel rates and times using crowdsourced GPS data." Computers, Environment and Urban Systems 97:101866, 2022. https://doi.org/10.1016/j.compenvurbsys.2022.101866 (abstract)
23. Wood, Mackaness, Simpson, Armstrong. "Improved prediction of hiking speeds using a data driven approach." PLoS ONE 18(12):e0295848, 2023. https://doi.org/10.1371/journal.pone.0295848 (abstract)
24. Knuth, Plass. "Breaking paragraphs into lines." Software: Practice and Experience 11(11):1119-1184, 1981. https://doi.org/10.1002/spe.4380111102 (abstract)
25. Vansteenwegen, Souffriau, Van Oudheusden. "The orienteering problem: a survey." European J. Operational Research 209(1):1-10, 2011. https://doi.org/10.1016/j.ejor.2010.03.045 (metadata only)
26. Gavalas, Konstantopoulos, Mastakas, Pantziou. "A survey on algorithmic approaches for solving tourist trip design problems." J. Heuristics 20(3):291-328, 2014. https://doi.org/10.1007/s10732-014-9242-5 (metadata only)
27. OpenStreetMap Foundation. "Tile usage policy." https://operations.osmfoundation.org/policies/tiles/ (full)
28. Protomaps. "PMTiles concepts." https://docs.protomaps.com/pmtiles/ (full)
29. protomaps-leaflet, vendored version and licence in [VENDORED.md](../trailhead/ui/static/VENDORED.md) (full)
30. Kleppmann, Wiggins, Van Hardenberg, McGranaghan. "Local-first software: you own your data, in spite of the cloud." Onward! 2019, 154-178. https://doi.org/10.1145/3359591.3359737 (abstract)
31. Shapiro, Preguiça, Baquero, Zawirski. "Conflict-free replicated data types." SSS 2011. https://doi.org/10.1007/978-3-642-24550-3_29 (metadata only)
32. Kjærgaard, Langdal, Godsk, Toftkjær. "EnTracked: energy-efficient robust position tracking for mobile devices." MobiSys 2009, 221-234. https://doi.org/10.1145/1555816.1555839 (abstract)
33. Paek, Kim, Govindan. "Energy-efficient rate-adaptive GPS-based positioning for smartphones." MobiSys 2010, 299-314. https://doi.org/10.1145/1814433.1814463 (abstract)
34. Android Developers. "About background location and battery life." https://developer.android.com/develop/sensors-and-location/location/battery (full)
35. Robertson, Zaragoza. "The probabilistic relevance framework: BM25 and beyond." Foundations and Trends in Information Retrieval, 2009. https://doi.org/10.1561/1500000019 (metadata only)
36. Thakur, Reimers, Rücklé, Srivastava, Gurevych. "BEIR: a heterogenous benchmark for zero-shot evaluation of information retrieval models." 2021. https://arxiv.org/abs/2104.08663 (abstract)
37. Lewis et al. "Retrieval-augmented generation for knowledge-intensive NLP tasks." NeurIPS 2020. https://arxiv.org/abs/2005.11401 (abstract)
38. Geifman, El-Yaniv. "Selective classification for deep neural networks." NeurIPS 2017. https://arxiv.org/abs/1705.08500 (abstract)
39. Wen, Yao, Feng, Xu, Tsvetkov, Howe, Wang. "Know your limits: a survey of abstention in large language models." TACL 13:529-556, 2025. https://doi.org/10.1162/tacl_a_00754 (abstract)
40. Bean et al. "Reliability of LLMs as medical assistants for the general public: a randomized preregistered study." Nature Medicine 32(2):609-615, 2026. https://doi.org/10.1038/s41591-025-04074-y (abstract)
41. Eifling et al. Wilderness Medical Society guidelines for heat illness, 2024 update. Wilderness & Environmental Medicine. https://doi.org/10.1177/10806032241227924 (metadata only)
42. McIntosh et al. Wilderness Medical Society guidelines for frostbite, 2024 update. https://doi.org/10.1177/10806032231222359 (metadata only)
43. Dow et al. Wilderness Medical Society guidelines for accidental hypothermia, 2019 update. https://doi.org/10.1016/j.wem.2019.10.002 (metadata only)
44. Google. "Gemma 4 E2B, quantisation-aware GGUF" (model card). https://huggingface.co/google/gemma-4-E2B-it-qat-q4_0-gguf (metadata only)
45. Radford et al. "Robust speech recognition via large-scale weak supervision." ICML 2023. https://arxiv.org/abs/2212.04356 (metadata only)
46. Haklay. "How good is volunteered geographical information? A comparative study of OpenStreetMap and Ordnance Survey datasets." Environment and Planning B 37(4):682-703, 2010. https://doi.org/10.1068/b35097 (abstract)
47. Senaratne, Mobasheri, Ali, Capineri, Haklay. "A review of volunteered geographic information quality assessment methods." IJGIS, 2017. https://doi.org/10.1080/13658816.2016.1189556 (metadata only)
48. Lee, J. "K-Country hikers led astray by trail apps, Alberta Parks warns." Rocky Mountain Outlook, 2022. https://www.rmoutlook.com/kananaskis-country/k-country-hikers-led-astray-by-trail-apps-alberta-parks-warns-5974713 (full)
49. Faulhaber et al. "Fall-related accidents among hikers in the Austrian Alps: a 9-year retrospective study." BMJ Open Sport & Exercise Medicine 3(1):e000304, 2017. https://doi.org/10.1136/bmjsem-2017-000304 (abstract)
50. Faulhaber et al. "Characteristics of victims of fall-related accidents during mountain hiking." Int. J. Environmental Research and Public Health 17(3):1115, 2020. https://doi.org/10.3390/ijerph17031115 (partial)
51. The Guardian. "Social media and map apps blamed for record rise in mountain rescue callouts." 2025. https://www.theguardian.com/world/2025/apr/16/record-high-british-mountain-rescue-callouts-social-media-map-apps (full)
52. Frantar, Ashkboos, Hoefler, Alistarh. "GPTQ: accurate post-training quantization for generative pre-trained transformers." ICLR 2023. https://arxiv.org/abs/2210.17323 (metadata only)
53. Jacob et al. "Quantization and training of neural networks for efficient integer-arithmetic-only inference." CVPR 2018. https://arxiv.org/abs/1712.05877 (metadata only)
54. Liu et al. "MobileLLM: optimizing sub-billion parameter language models for on-device use cases." ICML 2024. https://arxiv.org/abs/2402.14905 (metadata only)
55. Abdin et al. "Phi-3 technical report: a highly capable language model locally on your phone." 2024. https://arxiv.org/abs/2404.14219 (metadata only)
56. Alizadeh et al. "LLM in a flash: efficient large language model inference with limited memory." ACL 2024. https://arxiv.org/abs/2312.11514 (metadata only)
57. Willard, Louf. "Efficient guided generation for large language models." 2023. https://arxiv.org/abs/2307.09702 (metadata only)
