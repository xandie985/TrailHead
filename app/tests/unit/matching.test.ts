import { describe, expect, it } from 'vitest';
import {
  AMBIGUITY_COST,
  BACKWARD_FACTOR,
  DEFAULT_SIGMA_M,
  HEADING_WEIGHT,
  MAX_SIGMA_M,
  MIN_SIGMA_M,
  PASS_GAP_M,
  PASS_SLACK_M,
  RouteMatcher,
  TRANSITION_BETA_M,
  TRANSITION_CAP,
} from '../../src/core/matching';
import type { TrackPoint } from '../../src/core/types';
import { goldenSuite } from './golden';

type Row = [lat: number, lon: number, ele: number, distM: number];

interface Query {
  lat: number;
  lon: number;
  prev_dist_m?: number | null;
  heading_deg?: number | null;
  accuracy_m?: number | null;
}

const matcherFor = (rows: Row[]): RouteMatcher =>
  new RouteMatcher(rows.map(([lat, lon, ele, distM]) => ({ lat, lon, ele, distM })));

const options = (q: Query) => ({
  prevDistM: q.prev_dist_m,
  headingDeg: q.heading_deg,
  accuracyM: q.accuracy_m,
});

goldenSuite(
  'matching',
  {
    DEFAULT_SIGMA_M,
    MIN_SIGMA_M,
    MAX_SIGMA_M,
    TRANSITION_BETA_M,
    BACKWARD_FACTOR,
    TRANSITION_CAP,
    HEADING_WEIGHT,
    AMBIGUITY_COST,
    PASS_GAP_M,
    PASS_SLACK_M,
  },
  {
    match: (input: { points: Row[]; queries: Query[] }) => {
      const matcher = matcherFor(input.points);
      return { matches: input.queries.map((q) => matcher.match(q.lat, q.lon, options(q))) };
    },
    passes: (input: { points: Row[]; places: [number, number][] }) => {
      const matcher = matcherFor(input.points);
      return { distM: input.places.map((place) => matcher.passes(...place)) };
    },
    match_track: (input: { points: Row[]; queries: Query[] }) => {
      const matcher = matcherFor(input.points);
      let prevDistM: number | null = null;
      const matches = input.queries.map((q) => {
        const match = matcher.match(q.lat, q.lon, { ...options(q), prevDistM });
        prevDistM = match.distM;
        return match;
      });
      return { matches };
    },
  },
);

describe('matching input', () => {
  const point: TrackPoint = { lat: 46, lon: 11, ele: 5, distM: 0 };

  it('treats a one-point route as that point twice', () => {
    const match = new RouteMatcher([point]).match(46.001, 11, null);
    expect(match).toMatchObject({ distM: 0, ele: 5, segmentIndex: 0, ambiguous: false });
    expect(new RouteMatcher([point]).passes(46, 11)).toEqual([0]);
  });

  it('rejects bad arguments', () => {
    const matcher = new RouteMatcher([point]);
    expect(() => new RouteMatcher([])).toThrow('at least one point');
    expect(() => new RouteMatcher([{ ...point, lat: Number.NaN }])).toThrow('finite');
    expect(() => matcher.match(Number.NaN, 11)).toThrow('finite');
    expect(() => matcher.match(46, 11, { prevDistM: Number.NaN })).toThrow('prevDistM');
    expect(() => matcher.passes(46, Number.POSITIVE_INFINITY)).toThrow('finite');
  });
});
