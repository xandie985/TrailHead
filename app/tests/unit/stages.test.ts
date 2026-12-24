import { describe, expect, it } from 'vitest';
import {
  BIVOUAC_STEP_S,
  bestSplit,
  EPS_S,
  planStages,
  SPLIT_STOP_TOLERANCE_M,
  STAGE_DEFAULTS,
  type StageConfig,
  type StageNode,
  type StagePlan,
  stagesFromSplits,
} from '../../src/core/stages';
import { EXIT_TYPES, WATER_TYPES } from '../../src/core/taxonomy';
import type { Poi, Route } from '../../src/core/types';
import { goldenSuite } from './golden';

interface RouteRow {
  points: [lat: number, lon: number, ele: number, distM: number][];
  pois: { id: string; type: string; dist_m: number; offset_m: number }[];
  has_elevation: boolean;
}

interface ConfigRow {
  target_hours?: number;
  max_hours?: number;
  pace_factor?: number;
  model?: StageConfig['model'];
}

interface PlanInput {
  route: string;
  config: ConfigRow;
  split_dists_m: number[];
}

type Shared = { routes: Record<string, RouteRow> };

function toRoute(row: RouteRow): Route {
  const points = row.points.map(([lat, lon, ele, distM]) => ({ lat, lon, ele, distM }));
  return {
    name: 'golden',
    points,
    checkpoints: [],
    pois: row.pois.map(
      (p): Poi => ({
        id: p.id,
        type: p.type,
        name: p.id,
        lat: 0,
        lon: 0,
        source: 'gpx',
        distM: p.dist_m,
        offsetM: p.offset_m,
        passesM: [],
      }),
    ),
    stats: {
      distanceM: points.at(-1)?.distM ?? 0,
      gainM: 0,
      lossM: 0,
      minEleM: 0,
      maxEleM: 0,
      movingTimeS: 0,
    },
    elevationSource: row.has_elevation ? 'gpx' : 'none',
    warnings: [],
  };
}

const toConfig = (c: ConfigRow): Partial<StageConfig> => ({
  ...(c.target_hours !== undefined && { targetHours: c.target_hours }),
  ...(c.max_hours !== undefined && { maxHours: c.max_hours }),
  ...(c.pace_factor !== undefined && { paceFactor: c.pace_factor }),
  ...(c.model !== undefined && { model: c.model }),
});

const toRow = (plan: StagePlan) => ({
  ...plan,
  stages: plan.stages.map((s) => ({
    ...s,
    endPoi: s.endPoi?.id ?? null,
    water: s.water.map((p) => p.id),
    bailouts: s.bailouts.map((p) => p.id),
  })),
});

const d = STAGE_DEFAULTS;

goldenSuite(
  'stages',
  {
    target_hours: d.targetHours,
    max_hours: d.maxHours,
    pace_factor: d.paceFactor,
    model: d.model,
    stop_types: d.stopTypes,
    stop_offset_m: d.stopOffsetM,
    dry_warning_m: d.dryWarningM,
    _BIVOUAC_STEP_S: BIVOUAC_STEP_S,
    _EPS_S: EPS_S,
    _SPLIT_STOP_TOLERANCE_M: SPLIT_STOP_TOLERANCE_M,
    WATER_TYPES: [...WATER_TYPES].sort(),
    EXIT_TYPES: [...EXIT_TYPES].sort(),
  },
  {
    plan_stages: ({ route, config }: PlanInput, { routes }: Shared) =>
      toRow(planStages(toRoute(routes[route]!), toConfig(config))),
    stages_from_splits: ({ route, config, split_dists_m }: PlanInput, { routes }: Shared) =>
      toRow(stagesFromSplits(toRoute(routes[route]!), split_dists_m, toConfig(config))),
    best_split: (input: { nodes: [number, boolean][]; target_s: number; max_s: number }) => {
      const nodes: StageNode[] = input.nodes.map(([timeS, bivouac]) => ({
        distM: 0,
        timeS,
        poi: null,
        bivouac,
      }));
      const path = bestSplit(nodes, input.target_s, input.max_s);
      return { path: path.map((n) => nodes.indexOf(n)) };
    },
  },
);

describe('stages beyond the fixtures', () => {
  const flat = (lengthM: number): Route =>
    toRoute({
      points: Array.from({ length: 101 }, (_, i) => [46, 11 + i * 0.001, 0, (lengthM * i) / 100]),
      pois: [],
      has_elevation: true,
    });

  it('rejects an invalid config', () => {
    const route = flat(1000);
    for (const config of [
      { targetHours: 0 },
      { targetHours: 9 },
      { maxHours: Number.POSITIVE_INFINITY },
      { targetHours: Number.NaN },
    ]) {
      expect(() => planStages(route, config)).toThrow(RangeError);
    }
  });

  it('rejects an empty route and splits outside the route', () => {
    expect(() => planStages({ ...flat(1000), points: [] })).toThrow(RangeError);
    for (const split of [0, 1000, -5, Number.NaN]) {
      expect(() => stagesFromSplits(flat(1000), [split])).toThrow(RangeError);
    }
  });
});
