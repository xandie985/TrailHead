/** Polyline simplification, Douglas & Peucker (1973), iterative so long tracks cannot overflow. */
import { LocalProjection } from './geo';

/**
 * Ascending indices of the points to keep; dropped points lie within `toleranceM`. Distances
 * are to the chord segment, not the infinite line, so out-and-back tracks keep their turnaround.
 */
export function douglasPeucker(
  points: readonly { readonly lat: number; readonly lon: number }[],
  toleranceM: number,
): number[] {
  if (!(Number.isFinite(toleranceM) && toleranceM >= 0)) {
    throw new RangeError('toleranceM must be a finite number >= 0');
  }
  const n = points.length;
  if (n <= 2) return points.map((_, i) => i);
  let latSum = 0;
  for (const { lat, lon } of points) {
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
      throw new RangeError('coordinates must be finite');
    }
    latSum += lat;
  }
  const projection = new LocalProjection(latSum / n, points[0]!.lon);
  const x = new Float64Array(n);
  const y = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    [x[i], y[i]] = projection.toXy(points[i]!.lat, points[i]!.lon);
  }

  const keep = new Uint8Array(n);
  keep[0] = 1;
  keep[n - 1] = 1;
  const spans: [first: number, last: number][] = [[0, n - 1]];
  for (let span = spans.pop(); span; span = spans.pop()) {
    const [first, last] = span;
    const dx = x[last]! - x[first]!;
    const dy = y[last]! - y[first]!;
    const lengthSq = dx * dx + dy * dy;
    let worst = -1;
    let worstDistance = toleranceM;
    for (let i = first + 1; i < last; i++) {
      const rx = x[i]! - x[first]!;
      const ry = y[i]! - y[first]!;
      const t = lengthSq > 0 ? Math.min(Math.max((rx * dx + ry * dy) / lengthSq, 0), 1) : 0;
      const distance = Math.hypot(rx - t * dx, ry - t * dy);
      if (distance > worstDistance) {
        worst = i;
        worstDistance = distance;
      }
    }
    if (worst >= 0) {
      keep[worst] = 1;
      spans.push([first, worst], [worst, last]);
    }
  }
  const kept: number[] = [];
  for (let i = 0; i < n; i++) if (keep[i]) kept.push(i);
  return kept;
}
