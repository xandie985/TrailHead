/** Assemble a Route from coordinates and waypoints. See section 2 of spec/algorithms.md. */
import { gainLoss, smoothElevations } from './elevation';
import { shortNumber } from './format';
import { haversineM, radians } from './geo';
import { RouteMatcher } from './matching';
import { RouteTimer } from './timing';
import type { Checkpoint, ElevationSource, Poi, PoiInput, Route, TrackPoint } from './types';

/** The message is safe to show to the user. */
export class RouteError extends Error {
  override name = 'RouteError';
}

/** Weeks of walking; bounds the work a file with jumping points can cause. */
export const MAX_ROUTE_M = 1_000_000;
export const MIN_ELE_M = -500;
export const MAX_ELE_M = 9500;
export const CHECKPOINT_INTERVAL_M = 1000;
const MAX_NAME_CHARS = 80;

export type LatLonEle = readonly [lat: number, lon: number, ele: number | null];

const UNPRINTABLE = /[\p{Cc}\p{Cs}\p{Cn}]/u;

// Python's str.isspace, which differs from \s on U+001C-001F, U+0085 and U+FEFF.
const isSpace = (ch: string): boolean =>
  (/\s/.test(ch) && ch !== '\ufeff') || ch === '\x85' || (ch >= '\x1c' && ch <= '\x1f');

/** Single-line plain text of bounded length, without control characters. */
export function cleanName(text: string, limit = MAX_NAME_CHARS): string {
  let kept = '';
  let read = 0;
  // Iteration and limits are by code point, as in Python.
  for (const ch of text) {
    if (read++ >= 10 * limit) break;
    if (isSpace(ch)) kept += ' ';
    else if (!UNPRINTABLE.test(ch)) kept += ch;
  }
  const joined = kept.split(' ').filter(Boolean).join(' ');
  return Array.from(joined).slice(0, limit).join('').replace(/ $/, '');
}

function checkPosition(lat: number, lon: number): void {
  if (!(Math.abs(lat) <= 90 && Math.abs(lon) <= 180)) {
    throw new RouteError(`coordinates out of range: ${lat}, ${lon}`);
  }
}

const interpolate = (x: number, x0: number, x1: number, y0: number, y1: number): number =>
  x1 <= x0 ? y0 : y0 + ((y1 - y0) * (x - x0)) / (x1 - x0);

/** Linear interpolation by distance; the ends take the nearest known value. */
function fillGaps(distM: readonly number[], eles: readonly (number | null)[]): number[] {
  const filled = new Array<number>(eles.length).fill(0);
  let previous = -1;
  for (let i = 0; i < eles.length; i++) {
    const ele = eles[i] ?? null;
    if (ele === null) continue;
    for (let j = previous + 1; j < i; j++) {
      filled[j] =
        previous < 0
          ? ele
          : interpolate(distM[j]!, distM[previous]!, distM[i]!, eles[previous]!, ele);
    }
    filled[i] = ele;
    previous = i;
  }
  for (let j = previous + 1; j < eles.length; j++) filled[j] = eles[previous]!;
  return filled;
}

/** [west, south, east, north] around the points, widened by `marginM`. */
export function routeBbox(
  points: readonly TrackPoint[],
  marginM = 0,
): [west: number, south: number, east: number, north: number] {
  if (points.length === 0) throw new RangeError('cannot bound an empty route');
  let west = Number.POSITIVE_INFINITY;
  let south = Number.POSITIVE_INFINITY;
  let east = Number.NEGATIVE_INFINITY;
  let north = Number.NEGATIVE_INFINITY;
  for (const { lat, lon } of points) {
    west = Math.min(west, lon);
    south = Math.min(south, lat);
    east = Math.max(east, lon);
    north = Math.max(north, lat);
  }
  const dlat = marginM / 111_320;
  const widest = Math.max(Math.abs(south), Math.abs(north));
  const dlon = dlat / Math.max(Math.cos(radians(widest)), 0.01);
  return [
    Math.max(west - dlon, -180),
    Math.max(south - dlat, -90),
    Math.min(east + dlon, 180),
    Math.min(north + dlat, 90),
  ];
}

/** Start, one mark every `intervalM` (interpolated on the segment), and End. */
export function checkpoints(
  points: readonly TrackPoint[],
  intervalM = CHECKPOINT_INTERVAL_M,
): Checkpoint[] {
  const first = points[0];
  if (!first) return [];
  if (intervalM <= 0) throw new RangeError('intervalM must be positive');

  const at = (name: string, { lat, lon, ele, distM }: TrackPoint): Checkpoint => ({
    name,
    lat,
    lon,
    ele,
    distM,
  });

  const marks = [at('Start', first)];
  const last = points[points.length - 1]!;
  let index = 1;
  // A mark within a tenth of an interval of the finish would only duplicate "End".
  for (let k = 1; k * intervalM < last.distM - 0.1 * intervalM; k++) {
    const target = k * intervalM;
    while (points[index]!.distM < target) index++;
    const a = points[index - 1]!;
    const b = points[index]!;
    const between = (from: number, to: number) => interpolate(target, a.distM, b.distM, from, to);
    marks.push({
      name: `km ${shortNumber(target / 1000)}`,
      lat: between(a.lat, b.lat),
      lon: between(a.lon, b.lon),
      ele: between(a.ele, b.ele),
      distM: target,
    });
  }
  marks.push(at('End', last));
  return marks;
}

function locatePois(points: readonly TrackPoint[], pois: readonly PoiInput[]): Poi[] {
  if (pois.length === 0) return [];
  const matcher = new RouteMatcher(points);
  const located = pois.map((poi): Poi => {
    const { distM, offsetM } = matcher.match(poi.lat, poi.lon);
    const passes = matcher.passes(poi.lat, poi.lon);
    return { ...poi, offsetM, distM, passesM: passes.length > 1 ? passes : [] };
  });
  return located.sort((a, b) => a.distM - b.distM);
}

/**
 * A route from coordinates whose elevation may be partly or wholly null. Without any elevation
 * the source is 'none' and `ele` is a 0 placeholder.
 */
export function buildRoute(
  name: string,
  latLonEle: readonly LatLonEle[],
  pois: readonly PoiInput[] = [],
  options: { elevationSource?: 'gpx' | 'dem'; warnings?: readonly string[] } = {},
): Route {
  if (latLonEle.length < 2) throw new RouteError('a route needs at least two points');
  for (const [lat, lon, ele] of latLonEle) {
    checkPosition(lat, lon);
    if (ele !== null && !Number.isFinite(ele)) throw new RouteError('non-finite elevation');
  }
  const distM = [0];
  for (let i = 1; i < latLonEle.length; i++) {
    const a = latLonEle[i - 1]!;
    const b = latLonEle[i]!;
    if (Math.abs(b[1] - a[1]) > 180) {
      throw new RouteError('routes that cross the 180° meridian are not supported');
    }
    distM.push(distM[i - 1]! + haversineM(a[0], a[1], b[0], b[1]));
  }
  const distanceM = distM[distM.length - 1]!;
  if (distanceM > MAX_ROUTE_M) {
    throw new RouteError(`route is longer than the ${(MAX_ROUTE_M / 1000).toFixed(0)} km limit`);
  }

  const warnings = [...(options.warnings ?? [])];
  const eles = latLonEle.map(([, , e]) =>
    e !== null && e >= MIN_ELE_M && e <= MAX_ELE_M ? e : null,
  );
  const known = eles.reduce<number>((n, e) => (e === null ? n : n + 1), 0);
  let elevationSource: ElevationSource = options.elevationSource ?? 'gpx';
  let filled: number[];
  if (known > 0) {
    if (known < eles.length) {
      warnings.push(`Elevation was interpolated for ${eles.length - known} points.`);
    }
    filled = fillGaps(distM, eles);
  } else {
    elevationSource = 'none';
    warnings.push('No elevation data: heights, climb and descent are not available.');
    filled = new Array<number>(eles.length).fill(0);
  }

  const points: TrackPoint[] = latLonEle.map(([lat, lon], i) => ({
    lat,
    lon,
    ele: filled[i]!,
    distM: distM[i]!,
  }));
  // Raw values stay on the points (so export is lossless); statistics use smoothed ones.
  const smooth = smoothElevations(distM, filled);
  let minEleM = Number.POSITIVE_INFINITY;
  let maxEleM = Number.NEGATIVE_INFINITY;
  for (const e of smooth) {
    minEleM = Math.min(minEleM, e);
    maxEleM = Math.max(maxEleM, e);
  }
  return {
    name: cleanName(name) || 'Unnamed route',
    points,
    checkpoints: checkpoints(points),
    pois: locatePois(points, pois),
    stats: {
      distanceM,
      ...gainLoss(smooth),
      minEleM,
      maxEleM,
      movingTimeS: new RouteTimer(points).totalS,
    },
    elevationSource,
    warnings,
  };
}
