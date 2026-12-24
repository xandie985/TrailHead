/** Match a position to a route. See section 4 of spec/algorithms.md. */
import { LocalProjection, radians } from './geo';
import type { TrackPoint } from './types';

export const DEFAULT_SIGMA_M = 10;
export const MIN_SIGMA_M = 5;
export const MAX_SIGMA_M = 100;
export const TRANSITION_BETA_M = 30;
// Strong asymmetry: with a mild one, the matcher can slide back down the outbound leg after an
// out-and-back turnaround and never recover.
export const BACKWARD_FACTOR = 8;
export const TRANSITION_CAP = 12;
export const HEADING_WEIGHT = 4;
/** Candidates within this cost of each other cannot be told apart by position. */
export const AMBIGUITY_COST = 2;
/** Near-equal candidates further apart than this along the route are separate passes. */
export const PASS_GAP_M = 50;
/** A place counts as passed again where the route comes this much further away than at nearest. */
export const PASS_SLACK_M = 30;

export interface RouteMatch {
  /** Distance along the route. */
  readonly distM: number;
  /** Distance from the queried position to the route. */
  readonly offsetM: number;
  readonly lat: number;
  readonly lon: number;
  readonly ele: number;
  readonly segmentIndex: number;
  /** Another pass of the route is about as close to the position. */
  readonly ambiguous: boolean;
}

export interface MatchOptions {
  /** `distM` of the previous match; without it the earliest of equally good passes wins. */
  readonly prevDistM?: number | null | undefined;
  /** Pass only when moving: a stationary GPS heading is noise. */
  readonly headingDeg?: number | null | undefined;
  readonly accuracyM?: number | null | undefined;
}

export class RouteMatcher {
  private readonly projection: LocalProjection;
  private readonly count: number;
  // Per segment: start, vector, inverse squared length (0 if none), bearing, distance and height.
  private readonly ax: Float64Array;
  private readonly ay: Float64Array;
  private readonly dx: Float64Array;
  private readonly dy: Float64Array;
  private readonly invLengthSq: Float64Array;
  private readonly bearing: Float64Array;
  private readonly dist: Float64Array;
  private readonly ddist: Float64Array;
  private readonly ele: Float64Array;
  private readonly dele: Float64Array;
  // Filled by `project` for the latest query.
  private readonly t: Float64Array;
  private readonly offset: Float64Array;
  private readonly along: Float64Array;
  private readonly cost: Float64Array;

  constructor(points: readonly TrackPoint[]) {
    if (points.length === 0) throw new RangeError('a route needs at least one point');
    let latSum = 0;
    for (const p of points) {
      if (!Number.isFinite(p.lat) || !Number.isFinite(p.lon) || !Number.isFinite(p.distM)) {
        throw new RangeError('route coordinates and distances must be finite');
      }
      latSum += p.lat;
    }
    this.projection = new LocalProjection(latSum / points.length, points[0]!.lon);

    // A one-point route is that point twice.
    const count = Math.max(points.length - 1, 1);
    const array = () => new Float64Array(count);
    this.count = count;
    this.ax = array();
    this.ay = array();
    this.dx = array();
    this.dy = array();
    this.invLengthSq = array();
    this.bearing = array();
    this.dist = array();
    this.ddist = array();
    this.ele = array();
    this.dele = array();
    this.t = array();
    this.offset = array();
    this.along = array();
    this.cost = array();

    let a = points[0]!;
    let [x, y] = this.projection.toXy(a.lat, a.lon);
    for (let i = 0; i < count; i++) {
      const b = points[i + 1] ?? a;
      const [bx, by] = this.projection.toXy(b.lat, b.lon);
      const dx = bx - x;
      const dy = by - y;
      const lengthSq = dx * dx + dy * dy;
      this.ax[i] = x;
      this.ay[i] = y;
      this.dx[i] = dx;
      this.dy[i] = dy;
      this.invLengthSq[i] = lengthSq > 0 ? 1 / Math.max(lengthSq, 1e-12) : 0;
      this.bearing[i] = Math.atan2(dx, dy);
      this.dist[i] = a.distM;
      this.ddist[i] = b.distM - a.distM;
      this.ele[i] = a.ele;
      this.dele[i] = b.ele - a.ele;
      a = b;
      x = bx;
      y = by;
    }
  }

  match(lat: number, lon: number, options?: MatchOptions | null): RouteMatch {
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
      throw new RangeError('position must be finite');
    }
    const prev = options?.prevDistM ?? null;
    if (prev !== null && !Number.isFinite(prev)) {
      throw new RangeError('prevDistM must be finite or null');
    }
    const headingDeg = options?.headingDeg ?? null;
    const heading = headingDeg !== null && Number.isFinite(headingDeg) ? radians(headingDeg) : null;
    const sigma = sigmaM(options?.accuracyM);
    this.project(lat, lon);
    const { count, offset, along, cost } = this;

    let minCost = Number.POSITIVE_INFINITY;
    let best = 0;
    let bestTotal = Number.POSITIVE_INFINITY;
    for (let i = 0; i < count; i++) {
      let c = 0.5 * (offset[i]! / sigma) ** 2;
      if (heading !== null) {
        const turn = this.invLengthSq[i]! > 0 ? 1 - Math.cos(this.bearing[i]! - heading) : 1;
        c += 0.5 * HEADING_WEIGHT * turn;
      }
      cost[i] = c;
      if (c < minCost) minCost = c;
      if (prev !== null) {
        const total = c + transitionCost(along[i]! - prev);
        if (total < bestTotal) {
          bestTotal = total;
          best = i;
        }
      }
    }
    if (prev === null) best = this.earliestBest(minCost + AMBIGUITY_COST);

    const t = this.t[best]!;
    const [matchLat, matchLon] = this.projection.toLatLon(
      this.ax[best]! + t * this.dx[best]!,
      this.ay[best]! + t * this.dy[best]!,
    );
    return {
      distM: along[best]!,
      offsetM: offset[best]!,
      lat: matchLat,
      lon: matchLon,
      ele: this.ele[best]! + t * this.dele[best]!,
      segmentIndex: best,
      // The largest offset whose emission cost is within AMBIGUITY_COST of the chosen one.
      ambiguous: this.hasRival(
        best,
        Math.sqrt(offset[best]! ** 2 + 2 * AMBIGUITY_COST * sigma ** 2),
      ),
    };
  }

  /** Distances along the route at which it goes by a fixed place, in order. */
  passes(lat: number, lon: number): number[] {
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
      throw new RangeError('position must be finite');
    }
    this.project(lat, lon);
    const { count, offset, along } = this;
    let nearest = Number.POSITIVE_INFINITY;
    for (let i = 0; i < count; i++) if (offset[i]! < nearest) nearest = offset[i]!;

    const found: number[] = [];
    let previous = -1;
    let best = -1;
    for (let i = 0; i < count; i++) {
      if (offset[i]! > nearest + PASS_SLACK_M) continue;
      // Neighbouring segments are one pass however long they are.
      if (previous >= 0 && i - previous > 1 && along[i]! - along[previous]! > PASS_GAP_M) {
        found.push(along[best]!);
        best = i;
      } else if (best < 0 || offset[i]! < offset[best]!) {
        best = i;
      }
      previous = i;
    }
    found.push(along[best]!);
    return found;
  }

  /** Per segment: position on it (0 to 1), offset from it, and distance along the route. */
  private project(lat: number, lon: number): void {
    const [qx, qy] = this.projection.toXy(lat, lon);
    for (let i = 0; i < this.count; i++) {
      const rx = qx - this.ax[i]!;
      const ry = qy - this.ay[i]!;
      const dx = this.dx[i]!;
      const dy = this.dy[i]!;
      const t = Math.min(Math.max((rx * dx + ry * dy) * this.invLengthSq[i]!, 0), 1);
      this.t[i] = t;
      this.offset[i] = Math.hypot(rx - t * dx, ry - t * dy);
      this.along[i] = this.dist[i]! + t * this.ddist[i]!;
    }
  }

  /** The cheapest segment of the first pass among those costing at most `limit`. */
  private earliestBest(limit: number): number {
    const { count, along, cost } = this;
    let best = -1;
    let previous = -1;
    for (let i = 0; i < count; i++) {
      if (cost[i]! > limit) continue;
      if (previous >= 0 && along[i]! - along[previous]! > PASS_GAP_M) break;
      if (best < 0 || cost[i]! < cost[best]!) best = i;
      previous = i;
    }
    return best;
  }

  /** Whether some pass within `limit` of the position lies wholly away from the chosen one. */
  private hasRival(best: number, limit: number): boolean {
    const { count, offset, along } = this;
    let previous = -1;
    let apart = false;
    for (let i = 0; i < count; i++) {
      if (offset[i]! > limit) continue;
      const far = Math.abs(along[i]! - along[best]!) > PASS_GAP_M;
      if (previous >= 0 && along[i]! - along[previous]! > PASS_GAP_M) {
        if (apart) return true;
        apart = far;
      } else {
        apart = previous < 0 ? far : apart && far;
      }
      previous = i;
    }
    return apart;
  }
}

function sigmaM(accuracyM: number | null | undefined): number {
  if (accuracyM === null || accuracyM === undefined || !Number.isFinite(accuracyM)) {
    return DEFAULT_SIGMA_M;
  }
  return Math.min(Math.max(accuracyM, MIN_SIGMA_M), MAX_SIGMA_M);
}

function transitionCost(deltaM: number): number {
  const penalised = (deltaM >= 0 ? deltaM : -BACKWARD_FACTOR * deltaM) / TRANSITION_BETA_M;
  // The small uncapped term breaks ties between capped candidates towards the nearer one.
  return Math.min(penalised, TRANSITION_CAP) + 1e-4 * penalised;
}
