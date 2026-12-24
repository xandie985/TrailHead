/** Elevation smoothing and climb totals. See section 2 of spec/algorithms.md. */

export const SMOOTHING_WINDOW_M = 50;
/** Smallest reversal that ends a climb or descent. */
export const GAIN_THRESHOLD_M = 3;

function requireFinite(values: readonly number[], name: string): void {
  for (const value of values) {
    if (!Number.isFinite(value)) throw new RangeError(`${name} contains NaN or infinite values`);
  }
}

/**
 * Mean elevation over a `windowM` length of trail centred on each sample. The profile is
 * piecewise linear and integrated exactly; the window shrinks symmetrically near both ends.
 */
export function smoothElevations(
  distM: readonly number[],
  eleM: readonly number[],
  windowM = SMOOTHING_WINDOW_M,
): number[] {
  requireFinite(distM, 'distM');
  requireFinite(eleM, 'eleM');
  const n = distM.length;
  if (n !== eleM.length) throw new RangeError('distM and eleM must have the same length');
  for (let i = 1; i < n; i++) {
    if (distM[i]! < distM[i - 1]!) throw new RangeError('distM must be non-decreasing');
  }
  if (windowM <= 0 || n < 3) return eleM.slice();

  // Duplicate distances (a stationary logger) become one node with their mean elevation.
  const nodes = new Float64Array(n);
  const nodeEle = new Float64Array(n);
  const nodeOf = new Int32Array(n);
  let count = 0;
  let sum = 0;
  let samples = 0;
  for (let i = 0; i < n; i++) {
    sum += eleM[i]!;
    samples++;
    nodeOf[i] = count;
    if (i === n - 1 || distM[i + 1] !== distM[i]) {
      nodes[count] = distM[i]!;
      nodeEle[count] = sum / samples;
      count++;
      sum = 0;
      samples = 0;
    }
  }
  if (count < 2) return eleM.slice();

  const area = new Float64Array(count);
  const slopes = new Float64Array(count - 1);
  for (let i = 0; i < count - 1; i++) {
    const width = nodes[i + 1]! - nodes[i]!;
    slopes[i] = (nodeEle[i + 1]! - nodeEle[i]!) / width;
    area[i + 1] = area[i]! + (width * (nodeEle[i]! + nodeEle[i + 1]!)) / 2;
  }

  const integral = (x: number): number => {
    // The last node at or before x, limited to the start of a segment.
    let low = 0;
    let high = count - 2;
    while (low < high) {
      const mid = (low + high + 1) >> 1;
      if (nodes[mid]! <= x) low = mid;
      else high = mid - 1;
    }
    const t = x - nodes[low]!;
    return area[low]! + nodeEle[low]! * t + (slopes[low]! * t * t) / 2;
  };

  const first = nodes[0]!;
  const last = nodes[count - 1]!;
  return distM.map((d, i) => {
    const half = Math.min(windowM / 2, d - first, last - d);
    if (!(half > 1e-9)) return nodeEle[nodeOf[i]!]!;
    const lo = d - half;
    const hi = d + half;
    return (integral(hi) - integral(lo)) / (hi - lo);
  });
}

/** Total ascent and descent in metres, ignoring reversals smaller than `GAIN_THRESHOLD_M`. */
export function gainLoss(eleM: readonly number[]): { gainM: number; lossM: number } {
  requireFinite(eleM, 'eleM');
  let gainM = 0;
  let lossM = 0;
  if (eleM.length === 0) return { gainM, lossM };

  let pivot = eleM[0]!;
  let low = pivot;
  let high = pivot;
  let extreme = pivot;
  let direction = 0; // 1 climbing, -1 descending, 0 not yet known
  for (let i = 1; i < eleM.length; i++) {
    const value = eleM[i]!;
    if (direction === 0) {
      low = Math.min(low, value);
      high = Math.max(high, value);
      if (value - low >= GAIN_THRESHOLD_M && value > low) {
        direction = 1;
        pivot = low;
        extreme = value;
      } else if (high - value >= GAIN_THRESHOLD_M && value < high) {
        direction = -1;
        pivot = high;
        extreme = value;
      }
    } else if ((value - extreme) * direction >= 0) {
      extreme = value;
    } else if ((extreme - value) * direction >= GAIN_THRESHOLD_M) {
      if (direction > 0) gainM += extreme - pivot;
      else lossM += pivot - extreme;
      direction = -direction;
      pivot = extreme;
      extreme = value;
    }
  }
  if (direction > 0) gainM += extreme - pivot;
  else if (direction < 0) lossM += pivot - extreme;
  return { gainM, lossM };
}
