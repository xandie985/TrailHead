/**
 * Splits a route into day stages that end where one can sleep, by dynamic programming over the
 * candidate overnight stops. See section 7 of spec/algorithms.md.
 */
import { gainLoss } from './elevation';
import { shortNumber } from './format';
import { EXIT_TYPES, SLEEP_TYPES, WATER_TYPES } from './taxonomy';
import { RouteTimer, type WalkingModel } from './timing';
import type { Poi, Route } from './types';

export const BIVOUAC_STEP_S = 900;
export const EPS_S = 1e-6;
export const SPLIT_STOP_TOLERANCE_M = 50;

export interface StageConfig {
  readonly targetHours: number;
  readonly maxHours: number;
  readonly paceFactor: number;
  readonly model: WalkingModel;
  readonly stopTypes: readonly string[];
  readonly stopOffsetM: number;
  readonly dryWarningM: number;
}

export const STAGE_DEFAULTS: StageConfig = {
  targetHours: 6,
  maxHours: 8,
  paceFactor: 1,
  model: 'tobler',
  stopTypes: [...SLEEP_TYPES].sort(),
  stopOffsetM: 500,
  dryWarningM: 8000,
};

export interface Stage {
  readonly index: number;
  readonly startM: number;
  readonly endM: number;
  /** Known overnight stop at the end, if any. */
  readonly endPoi: Poi | null;
  readonly distanceM: number;
  readonly gainM: number;
  readonly lossM: number;
  readonly timeS: number;
  readonly water: readonly Poi[];
  readonly bailouts: readonly Poi[];
  /** Longest stretch without water, counting from the stage start and to its end. */
  readonly longestDryM: number;
  readonly latlngs: readonly (readonly [lat: number, lon: number])[];
}

export interface StagePlan {
  readonly stages: readonly Stage[];
  /** True when every day is within the maximum and ends at a known stop or the finish. */
  readonly feasible: boolean;
  readonly warnings: readonly string[];
}

export interface StageNode {
  readonly distM: number;
  readonly timeS: number;
  readonly poi: Poi | null;
  readonly bivouac: boolean;
}

interface Pass {
  readonly distM: number;
  readonly poi: Poi;
}

/** Every time the route goes by a matching POI, in order along the route. */
function passes(route: Route, types: ReadonlySet<string>, offsetM: number): Pass[] {
  const found: Pass[] = [];
  for (const poi of route.pois) {
    if (!types.has(poi.type) || !(poi.offsetM <= offsetM)) continue;
    for (const distM of poi.passesM.length ? poi.passesM : [poi.distM]) {
      found.push({ distM, poi });
    }
  }
  return found.sort(
    (a, b) =>
      a.distM - b.distM ||
      a.poi.offsetM - b.poi.offsetM ||
      (a.poi.id < b.poi.id ? -1 : a.poi.id > b.poi.id ? 1 : 0),
  );
}

const node = (distM: number, timeS: number, poi: Poi | null, bivouac = false): StageNode => ({
  distM,
  timeS,
  poi,
  bivouac,
});

/** Start, one node per distinct stop location, finish. */
function stopNodes(route: Route, timer: RouteTimer, config: StageConfig): StageNode[] {
  const length = route.points[route.points.length - 1]!.distM;
  const nodes = [node(0, 0, null)];
  let endPoi: Poi | null = null;
  for (const { distM, poi } of passes(route, new Set(config.stopTypes), config.stopOffsetM)) {
    if (distM >= length - 1) {
      if (endPoi === null || poi.offsetM < endPoi.offsetM) endPoi = poi;
    } else if (distM - nodes[nodes.length - 1]!.distM >= 1) {
      nodes.push(node(distM, timer.timeAt(distM), poi));
    }
  }
  nodes.push(node(length, timer.totalS, endPoi));
  return nodes;
}

/** Linear interpolation over non-decreasing `xs`, held constant beyond the ends. */
function interp(x: number, xs: ArrayLike<number>, ys: ArrayLike<number>): number {
  let low = 0;
  let high = xs.length;
  // The first index with xs[i] > x.
  while (low < high) {
    const mid = (low + high) >> 1;
    if (xs[mid]! <= x) low = mid + 1;
    else high = mid;
  }
  if (low === 0) return ys[0]!;
  if (low === xs.length) return ys[xs.length - 1]!;
  const i = low - 1;
  return ys[i]! + ((x - xs[i]!) * (ys[low]! - ys[i]!)) / (xs[low]! - xs[i]!);
}

/** Inserts bivouac candidates into gaps no single day can cover. */
function addBivouacs(nodes: StageNode[], timer: RouteTimer, maxS: number): StageNode[] {
  const stepS = Math.min(BIVOUAC_STEP_S, maxS / 4);
  const result = [nodes[0]!];
  for (let i = 1; i < nodes.length; i++) {
    const before = nodes[i - 1]!;
    const after = nodes[i]!;
    const gapS = after.timeS - before.timeS;
    if (gapS > maxS + EPS_S) {
      const count = Math.ceil(gapS / stepS);
      for (let k = 1; k < count; k++) {
        const timeS = before.timeS + k * (gapS / count);
        result.push(node(interp(timeS, timer.cumulativeS, timer.distM), timeS, null, true));
      }
    }
    result.push(after);
  }
  return result;
}

/** Cheapest path from the first to the last node; cost is (bivouacs, squared deviation). */
export function bestSplit(nodes: readonly StageNode[], targetS: number, maxS: number): StageNode[] {
  const bivouacs = [0];
  const costs = [0];
  const previous = [0];
  for (let j = 1; j < nodes.length; j++) {
    const end = nodes[j]!;
    let choice = -1;
    let count = 0;
    let cost = 0;
    for (let i = j - 1; i >= 0; i--) {
      const dayS = end.timeS - nodes[i]!.timeS;
      if (dayS > maxS + EPS_S) break;
      const n = bivouacs[i]! + (end.bivouac ? 1 : 0);
      const c = costs[i]! + (dayS - targetS) ** 2;
      if (choice < 0 || n < count || (n === count && c < cost)) {
        choice = i;
        count = n;
        cost = c;
      }
    }
    if (choice < 0) throw new RangeError('maxHours is shorter than a single step of the route');
    bivouacs.push(count);
    costs.push(cost);
    previous.push(choice);
  }

  let at = nodes.length - 1;
  const path = [nodes[at]!];
  while (at > 0) {
    at = previous[at]!;
    path.push(nodes[at]!);
  }
  return path.reverse();
}

/** Coordinates of the route's points, shared by all stages of one plan. */
interface Profile {
  readonly lats: readonly number[];
  readonly lons: readonly number[];
}

function buildStage(
  index: number,
  route: Route,
  timer: RouteTimer,
  config: StageConfig,
  { lats, lons }: Profile,
  start: StageNode,
  end: StageNode,
): Stage {
  const a = start.distM;
  const b = end.distM;
  const ele = [interp(a, timer.distM, timer.eleM)];
  const latlngs: [number, number][] = [];
  const addLatLng = (distM: number) => {
    latlngs.push([interp(distM, timer.distM, lats), interp(distM, timer.distM, lons)]);
  };
  addLatLng(a);
  for (let i = 0; i < timer.distM.length; i++) {
    const distM = timer.distM[i]!;
    if (distM > a && distM < b) {
      ele.push(timer.eleM[i]!);
      addLatLng(distM);
    }
  }
  ele.push(interp(b, timer.distM, timer.eleM));
  addLatLng(b);
  const { gainM, lossM } = gainLoss(ele);

  const onStage = (types: ReadonlySet<string>): Pass[] =>
    passes(route, types, config.stopOffsetM).filter((p) => a <= p.distM && p.distM <= b);
  const distinct = (found: Pass[]): Poi[] => [...new Set(found.map((p) => p.poi))];

  const water = onStage(WATER_TYPES);
  let longestDryM = 0;
  let mark = a;
  for (const { distM } of water) {
    longestDryM = Math.max(longestDryM, distM - mark);
    mark = distM;
  }
  longestDryM = Math.max(longestDryM, b - mark);

  return {
    index,
    startM: a,
    endM: b,
    endPoi: end.poi,
    distanceM: b - a,
    gainM,
    lossM,
    timeS: end.timeS - start.timeS,
    water: distinct(water),
    bailouts: distinct(onStage(EXIT_TYPES)),
    longestDryM,
    latlngs,
  };
}

function assemble(
  route: Route,
  timer: RouteTimer,
  config: StageConfig,
  nodes: readonly StageNode[],
): StagePlan {
  const profile: Profile = {
    lats: route.points.map((p) => p.lat),
    lons: route.points.map((p) => p.lon),
  };
  const stages = nodes
    .slice(1)
    .map((end, i) => buildStage(i + 1, route, timer, config, profile, nodes[i]!, end));
  const warnings: string[] = [];
  let feasible = true;
  if (route.elevationSource === 'none') {
    warnings.push('No elevation data: times and climb ignore hills and are optimistic.');
  }
  for (const stage of stages) {
    if (stage.timeS > config.maxHours * 3600 + EPS_S) {
      feasible = false;
      warnings.push(
        `Stage ${stage.index} takes ${(stage.timeS / 3600).toFixed(1)} h, over the ` +
          `${shortNumber(config.maxHours)} h daily maximum.`,
      );
    }
    if (stage.index < stages.length && stage.endPoi === null) {
      feasible = false;
      warnings.push(
        `Stage ${stage.index} ends at km ${(stage.endM / 1000).toFixed(1)} with no known ` +
          'overnight stop: plan an unsupported bivouac and check that it is allowed.',
      );
    }
    if (stage.longestDryM > config.dryWarningM) {
      warnings.push(
        `Stage ${stage.index} has ${(stage.longestDryM / 1000).toFixed(1)} km without a ` +
          'known water source.',
      );
    }
  }
  return { stages, feasible, warnings };
}

function prepare(route: Route, overrides: Partial<StageConfig>) {
  const config: StageConfig = { ...STAGE_DEFAULTS, ...overrides };
  const { targetHours, maxHours } = config;
  if (!(0 < targetHours && targetHours <= maxHours) || !Number.isFinite(maxHours)) {
    throw new RangeError('need 0 < targetHours <= maxHours');
  }
  const last = route.points[route.points.length - 1];
  if (!last) throw new RangeError('cannot plan an empty route');
  const timer = new RouteTimer(route.points, config.model, config.paceFactor);
  return { config, timer, length: last.distM };
}

const emptyPlan = (): StagePlan => ({
  stages: [],
  feasible: true,
  warnings: ['The route has no length, so there is nothing to split.'],
});

/** Best day-by-day split of `route`. */
export function planStages(route: Route, overrides: Partial<StageConfig> = {}): StagePlan {
  const { config, timer, length } = prepare(route, overrides);
  if (length <= 0) return emptyPlan();
  const maxS = config.maxHours * 3600;
  const nodes = addBivouacs(stopNodes(route, timer, config), timer, maxS);
  return assemble(route, timer, config, bestSplit(nodes, config.targetHours * 3600, maxS));
}

/** Plan with user-chosen day boundaries (distances along the route, strictly inside it). */
export function stagesFromSplits(
  route: Route,
  splitsM: readonly number[],
  overrides: Partial<StageConfig> = {},
): StagePlan {
  const { config, timer, length } = prepare(route, overrides);
  const splits = [...new Set(splitsM)].sort((a, b) => a - b);
  if (!splits.every((d) => 0 < d && d < length)) {
    throw new RangeError('split distances must lie strictly between the start and the finish');
  }
  if (length <= 0) return emptyPlan();

  const stops = passes(route, new Set(config.stopTypes), config.stopOffsetM);
  const splitNode = (distM: number): StageNode => {
    let poi: Poi | null = null;
    let closest = Number.POSITIVE_INFINITY;
    for (const stop of stops) {
      const away = Math.abs(stop.distM - distM);
      if (away <= SPLIT_STOP_TOLERANCE_M && away < closest) {
        closest = away;
        poi = stop.poi;
      }
    }
    return node(distM, timer.timeAt(distM), poi);
  };

  const nodes = [node(0, 0, null), ...splits.map(splitNode), splitNode(length)];
  return assemble(route, timer, config, nodes);
}
