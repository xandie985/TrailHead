/** Shared data types. Units are SI: metres, seconds, and degrees for coordinates. */

export type PoiSource = 'osm' | 'gpx' | 'user';
export type ElevationSource = 'gpx' | 'dem' | 'none';

export interface TrackPoint {
  readonly lat: number;
  readonly lon: number;
  /** 0 when the route has no elevation: check `Route.elevationSource` before showing it. */
  readonly ele: number;
  /** Distance along the route from its start. */
  readonly distM: number;
}

export interface PoiInput {
  readonly id: string;
  readonly lat: number;
  readonly lon: number;
  readonly type: string;
  readonly name: string;
  readonly source: PoiSource;
}

export interface Poi extends PoiInput {
  /** Perpendicular distance from the route. */
  readonly offsetM: number;
  /** Distance along the route of the closest point. */
  readonly distM: number;
  /** Every place the route goes by, when there is more than one; empty otherwise. */
  readonly passesM: readonly number[];
}

export interface Checkpoint {
  readonly name: string;
  readonly lat: number;
  readonly lon: number;
  readonly ele: number;
  readonly distM: number;
}

export interface RouteStats {
  readonly distanceM: number;
  readonly gainM: number;
  readonly lossM: number;
  readonly minEleM: number;
  readonly maxEleM: number;
  readonly movingTimeS: number;
}

export interface Route {
  readonly name: string;
  readonly points: readonly TrackPoint[];
  readonly checkpoints: readonly Checkpoint[];
  readonly pois: readonly Poi[];
  readonly stats: RouteStats;
  readonly elevationSource: ElevationSource;
  /** Problems the user should know about, such as missing elevation. */
  readonly warnings: readonly string[];
}
