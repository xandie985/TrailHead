import { describe, expect, it } from 'vitest';
import { clampStops, FILTER_DEFAULTS, type Fix, filterTrack } from '../../src/core/filtering';
import { goldenSuite } from './golden';

type Row = [t: number | null, lat: number | null, lon: number | null, accuracy: number | null];

const toFix = ([t, lat, lon, accuracyM]: Row): Fix => ({
  tS: t ?? Number.NaN,
  lat: lat ?? Number.NaN,
  lon: lon ?? Number.NaN,
  ele: null,
  accuracyM,
});

const c = FILTER_DEFAULTS;

goldenSuite(
  'filtering',
  {
    max_accuracy_m: c.maxAccuracyM,
    default_accuracy_m: c.defaultAccuracyM,
    accuracy_to_sigma: c.accuracyToSigma,
    min_sigma_m: c.minSigmaM,
    max_speed_mps: c.maxSpeedMps,
    gate_chi2: c.gateChi2,
    accel_std_mps2: c.accelStdMps2,
    max_rejects: c.maxRejects,
    max_gap_s: c.maxGapS,
    stop_radius_m: c.stopRadiusM,
    stop_min_s: c.stopMinS,
  },
  {
    filter_track: ({ fixes, smooth }: { fixes: Row[]; smooth: boolean }) => {
      const result = filterTrack(fixes.map(toFix), { smooth });
      return { ...result, points: result.points.map(({ tS, lat, lon }) => ({ tS, lat, lon })) };
    },
    clamp_stops: (input: { times_s: number[]; xy_m: [number, number][] }) => ({
      xyM: clampStops(input.times_s, input.xy_m),
    }),
  },
);

describe('filterTrack beyond the fixtures', () => {
  const walk = (n: number): Fix[] =>
    Array.from({ length: n }, (_, k) => ({
      tS: k,
      lat: 46 + (1.2 * k) / 111_195,
      lon: 11,
      ele: 500,
      accuracyM: 10,
    }));

  it('keeps elevation and does not modify its input', () => {
    const fixes = walk(20);
    const copy = structuredClone(fixes);
    expect(filterTrack(fixes).points[5]!.ele).toBe(500);
    expect(fixes).toEqual(copy);
  });

  it('accepts a partial config', () => {
    const result = filterTrack(walk(3), { config: { maxAccuracyM: 5 } });
    expect(result.rejected.map(([, reason]) => reason)).toEqual([
      'accuracy',
      'accuracy',
      'accuracy',
    ]);
  });

  it('handles 30,000 points', () => {
    expect(filterTrack(walk(30_000)).points).toHaveLength(30_000);
  });
});
