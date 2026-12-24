import { describe, expect, it } from 'vitest';
import { RouteMatcher } from '../../src/core/matching';
import {
  MAX_GAP_S,
  NOMINAL_ACCURACY_M,
  OFF_ROUTE_DWELL_S,
  OFF_ROUTE_ENTER_M,
  OFF_ROUTE_EXIT_M,
  OffRouteDetector,
  returnGuidance,
  UNUSABLE_ACCURACY_FACTOR,
} from '../../src/core/offroute';
import { goldenSuite } from './golden';

type Row = [lat: number, lon: number, ele: number, distM: number];

goldenSuite(
  'offroute',
  {
    OFF_ROUTE_ENTER_M,
    OFF_ROUTE_EXIT_M,
    OFF_ROUTE_DWELL_S,
    NOMINAL_ACCURACY_M,
    UNUSABLE_ACCURACY_FACTOR,
    MAX_GAP_S,
  },
  {
    off_route: ({ updates }: { updates: [number, number, number | null][] }) => {
      const detector = new OffRouteDetector();
      return { states: updates.map((u) => detector.update(...u)) };
    },
    return_guidance: ({ points, position }: { points: Row[]; position: [number, number] }) => {
      const matcher = new RouteMatcher(
        points.map(([lat, lon, ele, distM]) => ({ lat, lon, ele, distM })),
      );
      return returnGuidance(...position, matcher.match(...position));
    },
  },
);

describe('OffRouteDetector input checks', () => {
  it('rejects bad thresholds', () => {
    expect(() => new OffRouteDetector(30, 50)).toThrow(RangeError);
    expect(() => new OffRouteDetector(50, -1)).toThrow(RangeError);
    expect(() => new OffRouteDetector(50, 30, -1)).toThrow(RangeError);
  });

  it('rejects non-finite values and time going backwards', () => {
    const detector = new OffRouteDetector();
    detector.update(10, 0);
    expect(() => detector.update(9, 0)).toThrow(RangeError);
    expect(() => detector.update(11, Number.NaN)).toThrow(RangeError);
    expect(() => detector.update(Number.POSITIVE_INFINITY, 0)).toThrow(RangeError);
  });
});
