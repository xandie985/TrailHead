/** Walking-time models and a distance-indexed route timer. See section 3 of spec/algorithms.md. */
import { smoothElevations } from './elevation';
import { clamp, degrees } from './geo';
import type { TrackPoint } from './types';

export type WalkingModel = 'tobler' | 'naismith' | 'langmuir';

export const FLAT_SPEED_MPS = 5 / 3.6;
export const ASCENT_S_PER_M = 3600 / 600;
export const LANGMUIR_S_PER_M = 600 / 300;
export const OFF_PATH_FACTOR = 0.6;
/** Steeper than 45 degrees on a walking track is almost always elevation noise. */
export const MAX_ABS_SLOPE = 1;

// Calibration: windows of at least this much predicted walking, at least this many windows.
export const WINDOW_S = 120;
export const MIN_WINDOWS = 3;
export const PACE_BOUNDS: readonly [low: number, high: number] = [0.5, 2];

const MODELS: readonly string[] = ['tobler', 'naismith', 'langmuir'];

/** Tobler (1993) walking speed for a slope given as rise over run. */
export function toblerSpeedMps(slope: number, offPath = false): number {
  if (!Number.isFinite(slope)) throw new RangeError('slope must be finite');
  const s = clamp(slope, -MAX_ABS_SLOPE, MAX_ABS_SLOPE);
  const speed = (6 * Math.exp(-3.5 * Math.abs(s + 0.05))) / 3.6;
  return offPath ? speed * OFF_PATH_FACTOR : speed;
}

/** Time for one leg of roughly constant slope. A zero-length leg takes no time. */
export function legTimeS(distM: number, gainM: number, lossM: number, model: WalkingModel): number {
  if (!MODELS.includes(model)) throw new RangeError(`unknown time model: '${model}'`);
  for (const value of [distM, gainM, lossM]) {
    if (!Number.isFinite(value) || value < 0) {
      throw new RangeError('distance, gain and loss must be finite and non-negative');
    }
  }
  if (distM === 0) return 0;
  const gain = Math.min(gainM, MAX_ABS_SLOPE * distM);
  const loss = Math.min(lossM, MAX_ABS_SLOPE * distM);

  if (model === 'tobler') return distM / toblerSpeedMps((gain - loss) / distM);

  let timeS = distM / FLAT_SPEED_MPS + gain * ASCENT_S_PER_M;
  if (model === 'langmuir') {
    const angle = degrees(Math.atan(loss / distM));
    if (angle > 12) timeS += loss * LANGMUIR_S_PER_M;
    else if (angle >= 5) timeS -= loss * LANGMUIR_S_PER_M;
  }
  return timeS;
}

/** Cumulative predicted time along a route. A `paceFactor` above 1 is slower than the model. */
export class RouteTimer {
  readonly distM: readonly number[];
  /** Smoothed elevations. */
  readonly eleM: readonly number[];
  readonly cumulativeS: readonly number[];
  readonly paceFactor: number;

  constructor(points: readonly TrackPoint[], model: WalkingModel = 'tobler', paceFactor = 1) {
    if (points.length === 0) throw new RangeError('cannot time an empty route');
    if (!Number.isFinite(paceFactor) || paceFactor <= 0) {
      throw new RangeError('paceFactor must be positive');
    }
    this.paceFactor = paceFactor;
    const dist = points.map((p) => p.distM);
    const ele = smoothElevations(
      dist,
      points.map((p) => p.ele),
    );
    const cumulative = [0];
    for (let i = 1; i < dist.length; i++) {
      const rise = ele[i]! - ele[i - 1]!;
      const leg = legTimeS(dist[i]! - dist[i - 1]!, Math.max(rise, 0), Math.max(-rise, 0), model);
      cumulative.push(cumulative[i - 1]! + leg * paceFactor);
    }
    this.distM = dist;
    this.eleM = ele;
    this.cumulativeS = cumulative;
  }

  get totalS(): number {
    return this.cumulativeS[this.cumulativeS.length - 1]!;
  }

  /** Predicted time from the start to `distM`, clamped to the route. */
  timeAt(distM: number): number {
    if (Number.isNaN(distM)) throw new RangeError('distM is NaN');
    const xs = this.distM;
    const ys = this.cumulativeS;
    // Find the number of route distances at or before distM.
    let low = 0;
    let high = xs.length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (xs[mid]! <= distM) low = mid + 1;
      else high = mid;
    }
    if (low === 0) return ys[0]!;
    const i = low - 1;
    if (i === xs.length - 1 || xs[i] === distM) return ys[i]!;
    const slope = (ys[i + 1]! - ys[i]!) / (xs[i + 1]! - xs[i]!);
    return slope * (distM - xs[i]!) + ys[i]!;
  }

  /** Time still needed from `fromM` to `toM`; 0 if the target is already passed. */
  etaS(fromM: number, toM: number): number {
    return Math.max(0, this.timeAt(toM) - this.timeAt(fromM));
  }
}

/**
 * Pace factor that fits the walker, from `[distM, timeS]` samples in time order: the median
 * observed/predicted ratio over windows, so that a lunch stop or a GPS jump does not dominate.
 */
export function calibratePace(
  observed: readonly (readonly [distM: number, timeS: number])[],
  timer: RouteTimer,
): number {
  const ratios: number[] = [];
  let start = observed[0];
  if (start) {
    for (let i = 1; i < observed.length; i++) {
      const sample = observed[i]!;
      const predicted = timer.timeAt(sample[0]) - timer.timeAt(start[0]);
      if (predicted < 0 || sample[1] < start[1]) {
        start = sample; // walked back or clock reset: restart
      } else if (predicted >= WINDOW_S) {
        ratios.push((sample[1] - start[1]) / predicted);
        start = sample;
      }
    }
  }
  if (ratios.length < MIN_WINDOWS) return timer.paceFactor;
  ratios.sort((a, b) => a - b);
  const mid = ratios.length >> 1;
  const median = ratios.length % 2 ? ratios[mid]! : (ratios[mid - 1]! + ratios[mid]!) / 2;
  return clamp(median * timer.paceFactor, ...PACE_BOUNDS);
}
