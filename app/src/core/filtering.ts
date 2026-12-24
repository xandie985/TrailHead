/**
 * Cleans a noisy GPS trace: accuracy, speed and innovation gates, a constant-velocity Kalman
 * filter, an optional Rauch-Tung-Striebel smoother and a stationary clamp. See section 6 of
 * spec/algorithms.md.
 */
import { haversineM, LocalProjection } from './geo';

export interface Fix {
  readonly tS: number;
  readonly lat: number;
  readonly lon: number;
  readonly ele: number | null;
  /** Reported horizontal accuracy radius, null if the device gave none. */
  readonly accuracyM: number | null;
}

export interface FilterConfig {
  readonly maxAccuracyM: number;
  readonly defaultAccuracyM: number;
  /** Per-axis standard deviation as a fraction of the reported accuracy radius. */
  readonly accuracyToSigma: number;
  readonly minSigmaM: number;
  readonly maxSpeedMps: number;
  /** 99.9th percentile of chi-square with 2 degrees of freedom. */
  readonly gateChi2: number;
  /** Process noise: how quickly a walker changes velocity. */
  readonly accelStdMps2: number;
  /** After this many spikes in a row, believe the receiver and start afresh. */
  readonly maxRejects: number;
  readonly maxGapS: number;
  readonly stopRadiusM: number;
  readonly stopMinS: number;
}

export const FILTER_DEFAULTS: FilterConfig = {
  maxAccuracyM: 50,
  defaultAccuracyM: 10,
  accuracyToSigma: 0.5,
  minSigmaM: 3,
  maxSpeedMps: 6,
  gateChi2: 13.8,
  accelStdMps2: 0.2,
  maxRejects: 5,
  maxGapS: 60,
  stopRadiusM: 8,
  stopMinS: 45,
};

const INITIAL_VELOCITY_VAR = 4;

export type RejectReason = 'invalid' | 'time' | 'accuracy' | 'speed' | 'innovation';

export interface FilterResult {
  readonly points: Fix[];
  /** (input index, reason), sorted by index. */
  readonly rejected: [index: number, reason: RejectReason][];
  readonly rawDistanceM: number;
  readonly filteredDistanceM: number;
}

type Xy = [x: number, y: number];

/** Position and velocity, each in x and y. */
interface State {
  readonly px: number;
  readonly py: number;
  readonly vx: number;
  readonly vy: number;
}

/** 2x2 matrix [[a, b], [c, d]]; both axes share one covariance. */
interface Mat {
  readonly a: number;
  readonly b: number;
  readonly c: number;
  readonly d: number;
}

interface Prediction {
  readonly state: State;
  readonly cov: Mat;
  readonly dt: number;
}

/** A forward Kalman pass over one gap-free run of fixes. */
interface Track {
  readonly indices: number[];
  readonly times: number[];
  lastZ: Xy;
  readonly states: State[];
  readonly covs: Mat[];
  /** predicted[k] is the prediction into step k + 1. */
  readonly predicted: Prediction[];
}

function startTrack(index: number, tS: number, z: Xy, variance: number): Track {
  return {
    indices: [index],
    times: [tS],
    lastZ: z,
    states: [{ px: z[0], py: z[1], vx: 0, vy: 0 }],
    covs: [{ a: variance, b: 0, c: 0, d: INITIAL_VELOCITY_VAR }],
    predicted: [],
  };
}

function predict(track: Track, tS: number, accelStd: number): Prediction {
  const dt = tS - track.times[track.times.length - 1]!;
  const s = track.states[track.states.length - 1]!;
  const p = track.covs[track.covs.length - 1]!;
  const q = accelStd ** 2;
  // F P with F = [[1, dt], [0, 1]], then times F transposed.
  const a = p.a + dt * p.c;
  const b = p.b + dt * p.d;
  return {
    state: { px: s.px + dt * s.vx, py: s.py + dt * s.vy, vx: s.vx, vy: s.vy },
    cov: {
      a: a + b * dt + q * (dt ** 3 / 3),
      b: b + q * (dt ** 2 / 2),
      c: p.c + p.d * dt + q * (dt ** 2 / 2),
      d: p.d + q * dt,
    },
    dt,
  };
}

function accept(
  track: Track,
  index: number,
  tS: number,
  z: Xy,
  variance: number,
  prediction: Prediction,
): void {
  const { state, cov } = prediction;
  const s = cov.a + variance;
  const k0 = cov.a / s;
  const k1 = cov.c / s;
  const nx = z[0] - state.px;
  const ny = z[1] - state.py;
  track.indices.push(index);
  track.times.push(tS);
  track.lastZ = z;
  track.predicted.push(prediction);
  track.states.push({
    px: state.px + k0 * nx,
    py: state.py + k0 * ny,
    vx: state.vx + k1 * nx,
    vy: state.vy + k1 * ny,
  });
  track.covs.push({
    a: cov.a - k0 * cov.a,
    b: cov.b - k0 * cov.b,
    c: cov.c - k1 * cov.a,
    d: cov.d - k1 * cov.b,
  });
}

/** The smoothed state P F' inv(P-) applied to how far the next step moved from its prediction. */
function smoothStep(state: State, cov: Mat, next: State, prediction: Prediction): State {
  const { dt, cov: m, state: predicted } = prediction;
  // P F transposed
  const a = cov.a + cov.b * dt;
  const b = cov.b;
  const c = cov.c + cov.d * dt;
  const d = cov.d;
  const det = m.a * m.d - m.b * m.c;
  const g = {
    a: (a * m.d - b * m.c) / det,
    b: (b * m.a - a * m.b) / det,
    c: (c * m.d - d * m.c) / det,
    d: (d * m.a - c * m.b) / det,
  };
  const dpx = next.px - predicted.px;
  const dpy = next.py - predicted.py;
  const dvx = next.vx - predicted.vx;
  const dvy = next.vy - predicted.vy;
  return {
    px: state.px + g.a * dpx + g.b * dvx,
    py: state.py + g.a * dpy + g.b * dvy,
    vx: state.vx + g.c * dpx + g.d * dvx,
    vy: state.vy + g.c * dpy + g.d * dvy,
  };
}

function positions(track: Track, smooth: boolean): Xy[] {
  const states = track.states.slice();
  if (smooth) {
    for (let k = states.length - 2; k >= 0; k--) {
      states[k] = smoothStep(states[k]!, track.covs[k]!, states[k + 1]!, track.predicted[k]!);
    }
  }
  return states.map((s): Xy => [s.px, s.py]);
}

/** Collapses each stop to its centre so a resting hiker does not accumulate distance. */
export function clampStops(
  times: readonly number[],
  xy: readonly (readonly [number, number])[],
  config: FilterConfig = FILTER_DEFAULTS,
): Xy[] {
  const out = xy.map(([x, y]): Xy => [x, y]);
  let start = 0;
  while (start < xy.length) {
    let [totalX, totalY] = xy[start]!;
    let end = start + 1;
    while (end < xy.length) {
      const [x, y] = xy[end]!;
      const n = end - start;
      if (!(Math.hypot(x - totalX / n, y - totalY / n) <= config.stopRadiusM)) break;
      totalX += x;
      totalY += y;
      end++;
    }
    if (times[end - 1]! - times[start]! >= config.stopMinS) {
      const n = end - start;
      for (let i = start; i < end; i++) out[i] = [totalX / n, totalY / n];
      start = end;
    } else {
      start++;
    }
  }
  return out;
}

const isFiniteFix = (f: Fix): boolean =>
  Number.isFinite(f.tS) && Number.isFinite(f.lat) && Number.isFinite(f.lon);

/** Sum of great-circle steps between consecutive fixes. */
export function trackDistanceM(fixes: readonly Fix[]): number {
  let total = 0;
  for (let i = 1; i < fixes.length; i++) {
    const a = fixes[i - 1]!;
    const b = fixes[i]!;
    total += haversineM(a.lat, a.lon, b.lat, b.lon);
  }
  return total;
}

// Speed allows for measurement noise, so jitter at 1 Hz is not mistaken for sprinting.
function gate(
  track: Track,
  z: Xy,
  variance: number,
  prediction: Prediction,
  config: FilterConfig,
): 'speed' | 'innovation' | null {
  const jump = Math.hypot(z[0] - track.lastZ[0], z[1] - track.lastZ[1]) - 2 * Math.sqrt(variance);
  if (jump / prediction.dt > config.maxSpeedMps) return 'speed';
  const nx = z[0] - prediction.state.px;
  const ny = z[1] - prediction.state.py;
  if ((nx * nx + ny * ny) / (prediction.cov.a + variance) > config.gateChi2) return 'innovation';
  return null;
}

function forwardPass(
  fixes: readonly Fix[],
  projection: LocalProjection,
  config: FilterConfig,
): { tracks: Track[]; rejected: FilterResult['rejected'] } {
  const tracks: Track[] = [];
  const rejected: FilterResult['rejected'] = [];
  let spikes = 0;
  for (const [index, fix] of fixes.entries()) {
    if (!isFiniteFix(fix)) {
      rejected.push([index, 'invalid']);
      continue;
    }
    const accuracy =
      fix.accuracyM !== null && Number.isFinite(fix.accuracyM)
        ? fix.accuracyM
        : config.defaultAccuracyM;
    if (accuracy > config.maxAccuracyM) {
      rejected.push([index, 'accuracy']);
      continue;
    }
    const variance = Math.max(accuracy * config.accuracyToSigma, config.minSigmaM) ** 2;
    const z = projection.toXy(fix.lat, fix.lon);
    const track = tracks[tracks.length - 1];
    const lastS = track?.times[track.times.length - 1];
    if (lastS !== undefined && fix.tS <= lastS) {
      rejected.push([index, 'time']);
      continue;
    }
    if (track === undefined || fix.tS - lastS! > config.maxGapS) {
      tracks.push(startTrack(index, fix.tS, z, variance));
      spikes = 0;
      continue;
    }

    const prediction = predict(track, fix.tS, config.accelStdMps2);
    const reason = gate(track, z, variance, prediction, config);
    if (reason === null) {
      accept(track, index, fix.tS, z, variance, prediction);
      spikes = 0;
    } else if (spikes < config.maxRejects) {
      rejected.push([index, reason]);
      spikes++;
    } else {
      // The receiver insists. A lone first fix that everything disagrees with was the spike.
      if (track.indices.length === 1) {
        rejected.push([track.indices[0]!, reason]);
        tracks.pop();
      }
      tracks.push(startTrack(index, fix.tS, z, variance));
      spikes = 0;
    }
  }
  return { tracks, rejected };
}

/**
 * Rejects bad fixes and estimates positions for the rest. `smooth` uses future fixes (post-hike
 * statistics); without it the filter is causal, except for the stationary clamp.
 */
export function filterTrack(
  fixes: readonly Fix[],
  options: { smooth?: boolean; config?: Partial<FilterConfig> } = {},
): FilterResult {
  const { smooth = true } = options;
  const config: FilterConfig = { ...FILTER_DEFAULTS, ...options.config };
  const finite = fixes.filter(isFiniteFix);
  const rawDistanceM = trackDistanceM(finite);
  const first = finite[0];
  if (!first) {
    const rejected = fixes.map((_, i): [number, RejectReason] => [i, 'invalid']);
    return { points: [], rejected, rawDistanceM, filteredDistanceM: 0 };
  }
  const projection = new LocalProjection(first.lat, first.lon);

  const { tracks, rejected } = forwardPass(fixes, projection, config);
  const points: Fix[] = [];
  for (const track of tracks) {
    const xy = clampStops(track.times, positions(track, smooth), config);
    for (const [i, index] of track.indices.entries()) {
      const [lat, lon] = projection.toLatLon(...xy[i]!);
      points.push({ ...fixes[index]!, lat, lon });
    }
  }
  rejected.sort((a, b) => a[0] - b[0]);
  return { points, rejected, rawDistanceM, filteredDistanceM: trackDistanceM(points) };
}
