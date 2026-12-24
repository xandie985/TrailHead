import { describe, expect, it } from 'vitest';
import {
  buildRoute,
  CHECKPOINT_INTERVAL_M,
  checkpoints,
  cleanName,
  type LatLonEle,
  MAX_ELE_M,
  MAX_ROUTE_M,
  MIN_ELE_M,
  RouteError,
  routeBbox,
} from '../../src/core/route';
import type { PoiInput } from '../../src/core/types';
import { goldenSuite } from './golden';

goldenSuite(
  'gpx_stats',
  { MIN_ELE_M, MAX_ELE_M, MAX_ROUTE_M, CHECKPOINT_INTERVAL_M },
  {
    build_route: (input: { latlonele: LatLonEle[]; pois?: Omit<PoiInput, 'source'>[] }) => {
      try {
        const pois = (input.pois ?? []).map((p): PoiInput => ({ ...p, source: 'gpx' }));
        const route = buildRoute('golden', input.latlonele, pois);
        return {
          distM: route.points.map((p) => p.distM),
          eleM: route.points.map((p) => p.ele),
          stats: route.stats,
          elevationSource: route.elevationSource,
          warnings: route.warnings,
          checkpoints: route.checkpoints,
          pois: route.pois.map(({ id, distM, offsetM }) => ({ id, distM, offsetM })),
        };
      } catch (error) {
        if (error instanceof RouteError) return { error: true };
        throw error;
      }
    },
  },
);

const line: LatLonEle[] = [
  [46, 11, 100],
  [46.01, 11, 200],
];

describe('buildRoute', () => {
  it('explains what is wrong', () => {
    expect(() => buildRoute('x', [])).toThrow('a route needs at least two points');
    expect(() => buildRoute('x', [[91, 11, null], ...line])).toThrow(
      'coordinates out of range: 91, 11',
    );
    expect(() => buildRoute('x', [[46, 11, Number.NaN], ...line])).toThrow('non-finite elevation');
    expect(() =>
      buildRoute('x', [
        [0, 179.9, null],
        [0, -179.9, null],
      ]),
    ).toThrow('180° meridian');
    expect(() =>
      buildRoute('x', [
        [0, 0, null],
        [20, 0, null],
      ]),
    ).toThrow('longer than the 1000 km limit');
  });

  it('keeps the given source and warnings, and names a nameless route', () => {
    const route = buildRoute(' \n ', line, [], { elevationSource: 'dem', warnings: ['a'] });
    expect(route).toMatchObject({ name: 'Unnamed route', elevationSource: 'dem' });
    expect(route.warnings).toEqual(['a']);
  });

  it('handles a route of 30000 points', () => {
    const many = Array.from({ length: 30_000 }, (_, i): LatLonEle => [46 + i * 1e-5, 11, 100]);
    const route = buildRoute('long', many);
    expect(route.points).toHaveLength(30_000);
    expect(routeBbox(route.points)).toEqual([11, 46, 11, many[29_999]![0]]);
  });
});

describe('cleanName', () => {
  it('makes one line of plain text, counting code points', () => {
    expect(cleanName(' a\u0000b\r\n\tc\u0085d\ud800 ')).toBe('ab c d');
    expect(cleanName('⛰️🏔🏔', 3)).toBe('⛰️🏔');
    expect(cleanName('ab cd', 3)).toBe('ab');
    expect(cleanName('\ufeffa')).toBe('\ufeffa');
  });
});

describe('checkpoints', () => {
  const points = [
    { lat: 0, lon: 0, ele: 0, distM: 0 },
    { lat: 1, lon: 0, ele: 10, distM: 4000 },
  ];

  it('accepts no points and rejects a bad interval', () => {
    expect(checkpoints([])).toEqual([]);
    expect(() => checkpoints(points, 0)).toThrow('positive');
  });
});
