# Algorithm specification

This describes what the Python code does, so that a TypeScript/Android port can reproduce it.
The Python code in `trailhead/` is the reference implementation. Where this text and the code
disagree, the code wins and this text should be fixed.

## Conventions and golden fixtures

Units are metres, seconds and degrees unless stated. Latitude and longitude are WGS84 degrees,
treated as positions on a sphere. All arithmetic is IEEE double.

`spec/fixtures/*.json` hold inputs and expected outputs. Regenerate with
`python -m spec.generate_fixtures`; check with `pytest tests/test_golden.py`.

Each file has `area`, `tolerances`, `constants` (current values of the constants below),
`shared` (data used by several cases) and `cases`, each `{name, function, input, expected}`.
The `function` names and their adapters are in `EVALUATORS` in `spec/generate_fixtures.py`.

Comparison: strings, booleans, integers and nulls are exact; object keys and array lengths are
exact; floats are compared by absolute difference, chosen by the key that holds them (array
elements inherit the key):

| Key | Tolerance |
| --- | --- |
| `lat`, `lon`, `latlon`, `latlngs` | 1e-8 degrees |
| ends in `_m` | 1e-3 m |
| ends in `_s` | 1e-3 s |
| ends in `_deg` | 1e-6 degrees |
| anything else | 1e-6 |

Inputs that sit exactly on a threshold (for example accuracy 50.0) are deliberate. A port must
use the same comparison operator (`<` or `<=`) and must not round or re-derive inputs.

A track point is `[lat, lon, ele, dist_m]`, `dist_m` being the distance along the route.

`mod(a, n)` below is the non-negative remainder (Python `%`). JavaScript `%` keeps the sign of
`a`, so use `((a % n) + n) % n`.

## 1. Geometry (`core/geo.py`)

Constant: `EARTH_RADIUS_M = 6371008.8`.

### Haversine distance

Inputs two points in degrees; output metres. With `phi` = latitude and `lam` = longitude in
radians:

```
h = sin((phi2-phi1)/2)^2 + cos(phi1) cos(phi2) sin((lam2-lam1)/2)^2
d = 2 R asin(min(1, sqrt(h)))
```

### Bearing and compass point

Initial great-circle bearing from point 1 to point 2, degrees clockwise from north:

```
east  = sin(dlam) cos(phi2)
north = cos(phi1) sin(phi2) - sin(phi1) cos(phi2) cos(dlam)
bearing = mod(mod(degrees(atan2(east, north)), 360), 360)
```

The second `mod` turns a result of 360.0 (from a tiny negative angle) into 0. Identical points
give 0. Compass point: `names[floor(mod(bearing, 360) / 22.5 + 0.5) mod 16]` with names
N, NNE, NE, ENE, E, ESE, SE, SSE, S, SSW, SW, WSW, W, WNW, NW, NNW.

### Local projection

Equirectangular, x east and y north in metres from an origin `(lat0, lon0)`:

```
ky = R * pi / 180
kx = ky * cos(radians(lat0))
x = (mod(lon - lon0 + 180, 360) - 180) * kx
y = (lat - lat0) * ky
lat = lat0 + y / ky
lon = mod(lon0 + x / kx + 180, 360) - 180
```

Intended for spans under about 50 km; not checked. A pole origin is not handled.

## 2. GPX statistics (`core/elevation.py`, `services/gpx_io.py`)

| Constant | Value | Defined in |
| --- | --- | --- |
| `SMOOTHING_WINDOW_M` | 50 | `core/elevation.py` |
| `GAIN_THRESHOLD_M` | 3 | `core/elevation.py` |
| `MIN_ELE_M`, `MAX_ELE_M` | -500, 9500 | `services/gpx_io.py` |
| `MAX_ROUTE_M` | 1000000 | `services/gpx_io.py` |
| `CHECKPOINT_INTERVAL_M` | 1000 | `config.py` |

### Elevation smoothing

Inputs: non-decreasing distances and finite elevations of equal length; window `W`. Output:
one elevation per input sample. Unequal lengths, decreasing distance or non-finite values are
errors. Return the input unchanged if `W <= 0`, there are fewer than 3 samples, or there is
only one distinct distance.

1. Nodes are the distinct distances, ascending. A node's elevation is the mean of all samples
   at that distance.
2. The profile is linear between nodes. `I(x)` is its exact integral from the first node to
   `x`: trapezium area up to the node at or before `x` (use the last segment for the final
   node), plus `e_i t + slope_i t^2 / 2` with `t = x - node_i`.
3. For a sample at distance `d`: `half = min(W/2, d - first, last - d)`. If `half > 1e-9` the
   result is `(I(d+half) - I(d-half)) / (2 half)` (the code divides by `hi - lo`). Otherwise it
   is the node elevation at `d`.

So the first and last samples keep their value unless that distance is repeated, in which case
they get the mean.

### Gain and loss

Input: elevations (already smoothed). Output `(gain_m, loss_m)`, both positive. Empty input
gives `(0, 0)`. `T` is the threshold.

State: `direction = 0`, `pivot = low = high = extreme = ele[0]`. For each later value `v`:

- While `direction == 0`: update `low` and `high`. If `v - low >= T` and `v > low`, set
  `direction = +1`, `pivot = low`, `extreme = v`. Else if `high - v >= T` and `v < high`, set
  `direction = -1`, `pivot = high`, `extreme = v`.
- Else if `(v - extreme) * direction >= 0`: `extreme = v`.
- Else if `(extreme - v) * direction >= T`: add `extreme - pivot` to gain (if climbing) or
  `pivot - extreme` to loss (if descending); then `direction = -direction`, `pivot = extreme`,
  `extreme = v`.

At the end add the unfinished leg `extreme - pivot` to gain or loss according to `direction`.
A reversal of exactly `T` counts.

### Building a route (`build_route`)

Inputs: `(lat, lon, ele or null)` list and waypoints. Fewer than 2 points, latitude outside
+-90, longitude outside +-180, a longitude step over 180 (the
antimeridian), non-finite values, or total length over `MAX_ROUTE_M` are errors
(fixtures record `{"error": true}`).

1. `dist_m` is the running sum of haversine distances, starting at 0.
2. An elevation outside `[MIN_ELE_M, MAX_ELE_M]` counts as missing.
3. If some are known: interpolate missing ones linearly by distance between known neighbours
   (if two neighbours share a distance, use the first); leading and trailing gaps take the
   nearest known value. Warning: `Elevation was interpolated for N points.`
4. If none are known: `elevation_source = "none"`, all elevations 0.0, warning
   `No elevation data: heights, climb and descent are not available.` Do not show heights.
5. Points keep these unsmoothed elevations. Statistics use the smoothed profile: gain, loss,
   minimum, maximum. `distance_m` is the last `dist_m`.
6. `moving_time_s` is the total of the route timer (section 3) with model `tobler`, pace 1,
   applied to the points (it smooths the raw elevations itself, once). With no elevation this
   is flat walking.
7. Each waypoint gets `dist_m` and `offset_m` from the matcher (section 4) with no previous
   position, heading or accuracy. It also gets `passes_m`, every distance at which the route goes
   by it (section 4), when there is more than one. Waypoints are stably sorted by `dist_m`.

Checkpoints: `Start` at the first point; for `k = 1, 2, ...` while
`k*interval < total - 0.1*interval`, a mark named `km X` (`X` = `k*interval/1000` in shortest
form) with lat, lon and ele linearly interpolated between the first point with
`dist_m >= k*interval` and the one before; then `End` at the last point.

XML parsing, elevation lookup and OpenStreetMap queries are not part of this specification.

## 3. Walking time (`core/timing.py`)

| Constant | Value |
| --- | --- |
| `FLAT_SPEED_MPS` | 5 / 3.6 |
| `ASCENT_S_PER_M` | 3600 / 600 = 6 |
| `LANGMUIR_S_PER_M` | 600 / 300 = 2 |
| `OFF_PATH_FACTOR` | 0.6 |
| `MAX_ABS_SLOPE` | 1.0 (45 degrees) |
| `_WINDOW_S`, `_MIN_WINDOWS`, `_PACE_BOUNDS` | 120, 3, (0.5, 2.0) |

### Tobler speed

Input slope as rise over run; non-finite is an error. Output m/s:

```
s = clamp(slope, -MAX_ABS_SLOPE, MAX_ABS_SLOPE)
v = 6 exp(-3.5 |s + 0.05|) / 3.6          (times OFF_PATH_FACTOR if off path)
```

The off-path factor is not used by the route timer or leg times.

### Leg time

Inputs distance `d`, gain, loss (all finite and non-negative) and model. Output seconds.
`d == 0` gives 0. First cap: `g = min(gain, MAX_ABS_SLOPE*d)`, `l = min(loss, MAX_ABS_SLOPE*d)`.

- `tobler`: `d / v((g - l) / d)`.
- `naismith`: `d / FLAT_SPEED_MPS + g * ASCENT_S_PER_M`.
- `langmuir`: Naismith, then with `a = degrees(atan(l / d))`: if `a > 12` add
  `l * LANGMUIR_S_PER_M`; else if `a >= 5` subtract it; else nothing.

### Route timer

Inputs: track points, model (default `tobler`), pace factor `p > 0` (above 1 is slower). An
empty route or unknown model is an error. Smooth the point elevations (section 2); each segment
is a leg with its distance and the rise or fall between its smoothed ends; multiply each leg
time by `p`; `cumulative_s` is the running sum starting at 0.

- `time_at(x)`: linear interpolation of `cumulative_s` over `dist_m`, clamped to the end values.
  NaN is an error.
- `eta(a, b) = max(0, time_at(b) - time_at(a))`.

### Pace calibration

Input `(dist_m, t_s)` samples in time order. Start a window at the first sample. For each later
sample, `pred = time_at(dist) - time_at(window_dist)`. If `pred < 0` or `t < window_t`, restart
the window here. Else if `pred >= _WINDOW_S`, record `(t - window_t) / pred` and restart here.
With fewer than `_MIN_WINDOWS` ratios return the timer's pace factor. Otherwise return
`median(ratios) * p`, clamped to `_PACE_BOUNDS`. The median of an even count is the mean of the
middle two.

## 4. Route matching (`core/matching.py`)

| Constant | Value | Meaning |
| --- | --- | --- |
| `DEFAULT_SIGMA_M` | 10 | position noise when accuracy is unknown |
| `MIN_SIGMA_M`, `MAX_SIGMA_M` | 5, 100 | clamp for reported accuracy |
| `TRANSITION_BETA_M` | 30 | along-route jump scale |
| `BACKWARD_FACTOR` | 8 | backwards penalty multiplier |
| `TRANSITION_CAP` | 12 | largest transition cost (before the tie term) |
| `HEADING_WEIGHT` | 4 | |
| `AMBIGUITY_COST` | 2 | cost difference treated as indistinguishable |
| `PASS_GAP_M` | 50 | along-route gap that separates two passes |
| `PASS_SLACK_M` | 30 | how much further off than the nearest pass still counts as a pass |

Inputs: route points; query `lat, lon`, optional `prev_dist_m`, `heading_deg`, `accuracy_m`.
An empty route, non-finite position or non-finite `prev_dist_m` is an error. A one-point route
is treated as that point twice.

Setup: project all points with origin (mean of all latitudes, first longitude).

For each segment `i` with start `a`, vector `v`, and query point `q`:

```
t      = clamp(dot(q - a, v) / |v|^2, 0, 1)      (t = 0 if |v| = 0)
offset = |q - a - t v|
along  = dist_i + t (dist_{i+1} - dist_i)
cost   = 0.5 (offset / sigma)^2
sigma  = DEFAULT_SIGMA_M if accuracy is null or non-finite, else clamp(accuracy, MIN, MAX)
```

The code uses `1 / max(|v|^2, 1e-12)` as the inverse length.

Heading term, only when a finite heading is given: `cost += 0.5 * HEADING_WEIGHT * turn`, where
`turn = 1 - cos(atan2(vx, vy) - radians(heading))` (0 to 2), or 1 for a zero-length segment.
Callers should pass a heading only when moving.

A "pass grouping" of a set of segments, in index order, starts a new group wherever `along`
differs from the previous member of the set by more than `PASS_GAP_M`.

Choice:

- Without `prev_dist_m`: take segments with `cost <= min_cost + AMBIGUITY_COST`, group them,
  and in the first group (earliest on the route) take the lowest cost, first index on ties.
  So the start of a loop matches 0, not the full length.
- With `prev_dist_m`: take the lowest `cost + T`, first index on ties, where
  `delta = along - prev`, `u = delta / BETA` if `delta >= 0` else `BACKWARD_FACTOR * -delta / BETA`,
  and `T = min(u, TRANSITION_CAP) + 1e-4 u`.

This is a greedy step from the previous match, not Viterbi decoding.

Ambiguity: rivals are the segments with
`offset <= sqrt(best_offset^2 + 2 * AMBIGUITY_COST * sigma^2)` (heading and transition are
ignored here). Group them. `ambiguous` is true if any group has all its `along` values more
than `PASS_GAP_M` from the chosen `along`.

Output: `dist_m` (= `along`), `offset_m`, matched `lat, lon` (unprojected `a + t v`), `ele`
(linear between the segment ends), `segment_index`, `ambiguous`.

Passes of a fixed place: take the segments with `offset <= min_offset + PASS_SLACK_M`, in index
order. Start a new group where the index is not consecutive and `along` grows by more than
`PASS_GAP_M`. Each group gives the `along` of its smallest offset (first on ties). An
out-and-back gives two distances for a spring beside the path.

At a vertex shared by two segments the costs are equal up to rounding, so `segment_index` may
differ between implementations; the fixtures avoid such queries.

## 5. Off-route state machine (`core/offroute.py`)

| Constant | Value | Defined in |
| --- | --- | --- |
| `OFF_ROUTE_ENTER_M` | 50 | `config.py` |
| `OFF_ROUTE_EXIT_M` | 30 | `config.py` |
| `OFF_ROUTE_DWELL_S` | 15 | `config.py` |
| `NOMINAL_ACCURACY_M` | 10 | `core/offroute.py` |
| `UNUSABLE_ACCURACY_FACTOR` | 2 | `core/offroute.py` |
| `MAX_GAP_S` | 60 | `core/offroute.py` |

Construction requires `0 <= exit <= enter` and `dwell >= 0`. State: `status` (`on_route`,
`suspect`, `off_route`), `since_s` (null when on route), `last_s`.

Input per update: `t_s`, `offset_m`, optional `accuracy_m`. Non-finite time or offset, or
`t_s < last_s`, is an error. Output: `status`, `offset_m`, `since_s`, `changed` (status differs
from before this update).

1. `acc = accuracy_m`, or 10 (`NOMINAL_ACCURACY_M`) if null or non-finite.
2. If `acc > UNUSABLE_ACCURACY_FACTOR * enter` (100), ignore the fix: no state change, `last_s`
   not updated. The time-order check is therefore only against the last used fix.
3. `gap = last_s exists and t_s - last_s > MAX_GAP_S`; `last_s = t_s`.
4. If `offset <= exit`: `on_route`, `since = null`. Stop.
5. If `off_route`: stop (only step 4 leaves this state).
6. If `suspect` and `gap`: `on_route`, `since = null`.
7. If `offset > enter + max(0, acc - NOMINAL_ACCURACY_M)`: if `on_route`, become `suspect` with
   `since = t_s`; then if `t_s - since >= dwell`, become `off_route`.

A suspect between the two distances stays suspect and is promoted only by a later fix that is
beyond the entry distance.

Return guidance: haversine distance, bearing and compass point from the position to the matched
route point (matched without history). It ignores terrain.

## 6. GPS filtering (`core/filtering.py`)

| Constant (`FilterConfig`) | Value |
| --- | --- |
| `max_accuracy_m` | 50 |
| `default_accuracy_m` | 10 |
| `accuracy_to_sigma` | 0.5 |
| `min_sigma_m` | 3 |
| `max_speed_mps` | 6 |
| `gate_chi2` | 13.8 |
| `accel_std_mps2` | 0.2 |
| `max_rejects` | 5 |
| `max_gap_s` | 60 |
| `stop_radius_m` | 8 |
| `stop_min_s` | 45 |
| initial velocity variance (literal in `_Track`) | 4.0 (m/s)^2 |

Inputs: fixes `(t_s, lat, lon, ele, accuracy_m)`; `smooth` flag. Fixture fixes are
`[t, lat, lon, accuracy]`, where a null `t`, `lat` or `lon` means NaN. Outputs: accepted fixes
with replaced positions, `rejected` as `(input index, reason)` sorted by index,
`raw_distance_m` (haversine sum over all finite fixes, including ones rejected later) and
`filtered_distance_m` (haversine sum over output points, including across gaps). No finite fix:
all rejected as `invalid`, distances 0.

Projection origin: the first finite fix, even if later rejected.

### Forward pass

A track is a gap-free run with state rows `[position; velocity]`, columns x and y, and one 2x2
covariance `P` shared by both axes. For each fix in order:

1. Non-finite `t`, `lat` or `lon`: reject `invalid`.
2. `acc` = accuracy, or default if null or non-finite. `acc > max_accuracy_m`: reject
   `accuracy`.
3. `r = max(acc * accuracy_to_sigma, min_sigma_m)^2`; `z` = projected position.
4. If there is a track and `t <= t_last` (last accepted fix): reject `time`.
5. If there is no track or `t - t_last > max_gap_s`: start a new track with this fix
   (`state = [z; 0]`, `P = diag(r, 4.0)`); reset the spike count. No gating.
6. Predict with `dt = t - t_last`, `F = [[1, dt], [0, 1]]`,
   `Q = a^2 [[dt^3/3, dt^2/2], [dt^2/2, dt]]`, `a = accel_std_mps2`:
   `x- = F x`, `P- = F P F^T + Q`.
7. Speed gate: `(|z - z_last| - 2 sqrt(r)) / dt > max_speed_mps` rejects as `speed`, where
   `z_last` is the last accepted measurement (not the estimate).
8. Innovation gate: `nu = z - x-[position]`; `|nu|^2 / (P-[0][0] + r) > gate_chi2` rejects as
   `innovation`.
9. Accepted: `K = P-[:,0] / (P-[0][0] + r)`; `x = x- + outer(K, nu)`;
   `P = P- - outer(K, P-[0])`; reset the spike count.
10. Rejected by step 7 or 8: if the spike count is below `max_rejects`, record it and increment.
    Otherwise start a new track with this fix (accepted) and reset the count; if the previous
    track held only its first fix, discard that track and record its fix with the current
    reason.

Rejections in steps 1, 2 and 4 do not change the spike count.

### RTS smoother (when `smooth` is true)

Per track, backwards from the second last state; `x-`, `P-`, `F` are the prediction into
step `k+1`:

```
G = P_k F^T inverse(P-_{k+1})
xs_k = x_k + G (xs_{k+1} - x-_{k+1})
```

Without smoothing the filtered positions are used.

### Stop clamp (both modes, per track)

On the positions from the previous step, `start = 0`. Grow `end` from `start+1` while the next
position is within `stop_radius_m` (inclusive) of the mean of positions `start..end-1`. If
`t[end-1] - t[start] >= stop_min_s`, set all of `start..end-1` to their mean and continue at
`end`; otherwise continue at `start+1`. The mean moves while the group grows, so an early
member can end up further than the radius from the final centre. Fixture function
`clamp_stops` tests this step alone.

Unproject the positions; all other fields of each fix are unchanged.

## 7. Stage splitting (`core/stages.py`)

| Constant | Value |
| --- | --- |
| `target_hours`, `max_hours`, `pace_factor`, `model` | 6, 8, 1.0, `tobler` |
| `stop_types` | alpine_hut, camp_site, shelter, wilderness_hut |
| `stop_offset_m` | 500 |
| `dry_warning_m` | 8000 |
| `_BIVOUAC_STEP_S` | 900 |
| `_EPS_S` | 1e-6 |
| `_SPLIT_STOP_TOLERANCE_M` | 50 |
| water types (`core/taxonomy.py`) | drinking_water, fountain, spring, water_point |
| exit types (`core/taxonomy.py`) | bus_stop, parking, phone |

Inputs: route (points, POIs with `id, type, dist_m, offset_m`, elevation flag) and config.
Requires `0 < target_hours <= max_hours`, finite. An empty route is an error; a route of length
0 gives no stages, `feasible = true` and the warning
`The route has no length, so there is nothing to split.`

Times come from the route timer (section 3) with the configured model and pace.
`max_s = max_hours*3600`, `target_s = target_hours*3600`.

### Candidates

POIs of a stop type with `offset_m <= stop_offset_m`, sorted by `(dist_m, offset_m, id)`.
A POI with `passes_m` takes part once per pass, with that distance as its `dist_m`; this holds
for stops, water and exits, but `water` and `bailouts` list each POI once.
Nodes are: the start (0, no POI); then in order each POI with `dist_m < length - 1` and at least
1 m after the previous node (so the first of near-duplicates wins, and a POI within 1 m of the
start is skipped); then the finish, whose POI is the one with `dist_m >= length - 1` and the
smallest offset (first on ties), if any.

### Bivouacs

`step = min(_BIVOUAC_STEP_S, max_s/4)`. For each adjacent pair whose time gap is over
`max_s + _EPS_S`: `n = ceil(gap/step)`; add `n-1` nodes evenly spaced in time strictly inside
the gap (`t0 + k*gap/n`), with `dist_m` interpolated from `cumulative_s` to `dist_m`.

### Cost and tie-breaks

Dynamic programming over nodes in order. For node `j`, scan predecessors `i = j-1` down to 0,
stopping at the first with `time_j - time_i > max_s + _EPS_S`. Cost is the pair
`(bivouac count, sum of (day_s - target_s)^2)`, compared lexicographically; `j` adds 1 to the
count if it is a bivouac. The last day is penalised like any other. Replace the choice only on
a strictly smaller pair, so ties keep the largest `i`. If no predecessor fits, it is an error.

Equal-length days in a different order have costs that differ only by rounding, so which of
them wins is not stable across implementations. The fixtures avoid this except in `best_split`
cases, whose node times are integers.

### Stage output

For stage `a..b` (distances): gain and loss from the profile `[ele(a), smoothed ele of route
points strictly inside, ele(b)]`, using section 2; `latlngs` are the interpolated positions at
`a`, the inner route points, and `b`; `time_s` is the difference of node times. `water` and
`bailouts` are water and exit POIs with `offset_m <= stop_offset_m` and `a <= dist_m <= b`,
sorted as above. `longest_dry_m` is the largest step in `[a, water dist..., b]`. `index` starts
at 1. A point that lies on a boundary to within rounding may or may not appear twice in
`latlngs`.

`feasible` is false if any stage has `time_s > max_s + _EPS_S` or any stage but the last ends
without a POI. Warnings, exact text (numbers to one decimal, `max_hours` in shortest `%g`
form), in this order:

1. `No elevation data: times and climb ignore hills and are optimistic.`
2. Per stage: `Stage N takes H h, over the M h daily maximum.`
3. Per stage: `Stage N ends at km K with no known overnight stop: plan an unsupported bivouac and check that it is allowed.`
4. Per stage: `Stage N has D km without a known water source.` (when `longest_dry_m > dry_warning_m`)

Items 2 to 4 are grouped by stage, not by kind.

### User splits (`stages_from_splits`)

Split distances are de-duplicated and sorted; each must be strictly between 0 and the length.
Each split takes the nearest stop POI within 50 m along the route (inclusive; first in sort
order on ties). The finish node gets a POI by the same rule. No bivouacs and no optimisation.

## 8. First-aid retrieval (`ai/retrieval.py`, `ai/guide.py`)

| Constant | Value |
| --- | --- |
| `K1`, `B` | 1.2, 0.75 |
| `MIN_SCORE` | 3.5 |
| `MIN_COVERAGE` | 0.1 |
| `FULL_MATCH_MIN_SCORE` | 3.0 |
| `RELATIVE_CUTOFF` | 0.5 |
| `TITLE_WEIGHT`, `RED_FLAG_WEIGHT` | 3, 2 |

The stop-word list, synonym table (pattern, expansion) and red-flag patterns are in
`fixtures/retrieval.json` under `constants`, generated from the source. A port should load or
copy them exactly. The guide text used by the fixtures is under `shared.sections`; the app
ships `trailhead/data/first_aid_guide.json`.

### Tokenising

- `normalise`: lower-case; delete `'` and U+2019; delete a `,` or `.` that follows a digit and
  precedes exactly three digits at a word boundary; collapse whitespace to single spaces and
  trim.
- `tokenize`: take maximal runs of `[a-z0-9]` from the normalised text (other letters, including
  accented ones, split words); drop stop words and one-character words; then stem.
- `stem`, in order:
  1. Longer than 4 and ends `ies`: replace with `y`. Else longer than 3, ends `s`, but not
     `ss`, `us` or `is`: drop the `s`.
  2. Try suffixes `ing` then `ed` (only `ing` if the word now ends `eed`). For the first suffix
     that matches with length over suffix length + 2: remove it; if the last two characters are
     equal and in `bdgmnprt`, remove one. Only one suffix is removed.
  3. Longer than 3 and ends `e`: drop it.
- `expand_query`: test every synonym pattern against the normalised query; append the
  expansions of those that match, in table order; tokenise the joined text; keep the first
  occurrence of each token.

The patterns use Python regex syntax, including lookbehind. `\b` and `\d` are Unicode-aware in
Python and ASCII by default in JavaScript.

### BM25

A document's tokens are the title tokens repeated 3 times, red-flag tokens (joined with
spaces) repeated twice, text tokens, and step tokens (joined). `len` is that count, `avg` its
mean, `N` the number of sections, `df` the sections containing a term.

```
idf(t)   = ln(1 + (N - df + 0.5) / (df + 0.5))
score(d) = sum over unique query tokens t in d of
           idf(t) * tf * (K1 + 1) / (tf + K1 * (1 - B + B * len / avg))
```

Query term frequency is ignored. Sort by score descending, then section order.

### Abstention

Coverage of the top section is the sum of `idf` of query tokens found in it divided by the sum
over all query tokens; a token in no section has `idf = ln(1 + (N + 0.5) / 0.5)`. A full match
is `coverage == 1.0` exactly (sum both in query-token order) and
`top_score >= min(FULL_MATCH_MIN_SCORE, min_score)`. It applies to a query of any length.

Return nothing if there are no tokens, `k < 1`, or it is not a full match and
(`top_score < MIN_SCORE` or `coverage < MIN_COVERAGE`). Otherwise return those of the best `k`
(default 3) sections with `score >= RELATIVE_CUTOFF * top_score`.

### Red flags

`is_red_flag(text)` is true if any red-flag pattern matches the normalised text (no stemming or
synonyms). It is independent of retrieval: the emergency line is shown even when retrieval
abstains. It favours false alarms; `no chest pain` matches.
