/** Off-route detection with hysteresis and dwell time. See section 5 of spec/algorithms.md. */
import { bearingDeg, compassPoint, haversineM } from './geo';

export const OFF_ROUTE_ENTER_M = 50;
export const OFF_ROUTE_EXIT_M = 30;
export const OFF_ROUTE_DWELL_S = 15;
/** Accuracy up to this is normal; anything worse widens the entry threshold by the excess. */
export const NOMINAL_ACCURACY_M = 10;
/** A fix less accurate than this multiple of enterM says nothing and is ignored. */
export const UNUSABLE_ACCURACY_FACTOR = 2;
/** Silence longer than this restarts the dwell timer: there was no evidence in between. */
export const MAX_GAP_S = 60;

export type OffRouteStatus = 'on_route' | 'suspect' | 'off_route';

export interface OffRouteState {
  readonly status: OffRouteStatus;
  readonly offsetM: number;
  /** Time the current excursion began, null while on route. */
  readonly sinceS: number | null;
  readonly changed: boolean;
}

/** Straight line back to the route; it ignores terrain. */
export interface ReturnGuidance {
  readonly distanceM: number;
  readonly bearingDeg: number;
  readonly compass: string;
}

/**
 * on_route -> suspect (beyond enterM) -> off_route (still beyond after dwellS). Only coming back
 * within exitM cancels an excursion, so noise around enterM cannot flap.
 */
export class OffRouteDetector {
  private status: OffRouteStatus = 'on_route';
  private sinceS: number | null = null;
  private lastS: number | null = null;

  constructor(
    readonly enterM = OFF_ROUTE_ENTER_M,
    readonly exitM = OFF_ROUTE_EXIT_M,
    readonly dwellS = OFF_ROUTE_DWELL_S,
  ) {
    if (!(0 <= exitM && exitM <= enterM) || dwellS < 0) {
      throw new RangeError('need 0 <= exitM <= enterM and dwellS >= 0');
    }
  }

  /** Feed one matched fix. Times must not go backwards. */
  update(tS: number, offsetM: number, accuracyM: number | null = null): OffRouteState {
    if (!Number.isFinite(tS) || !Number.isFinite(offsetM)) {
      throw new RangeError('tS and offsetM must be finite');
    }
    if (this.lastS !== null && tS < this.lastS) throw new RangeError('tS went backwards');
    const previous = this.status;
    const accuracy =
      accuracyM !== null && Number.isFinite(accuracyM) ? accuracyM : NOMINAL_ACCURACY_M;
    if (accuracy <= UNUSABLE_ACCURACY_FACTOR * this.enterM) this.advance(tS, offsetM, accuracy);
    return {
      status: this.status,
      offsetM,
      sinceS: this.sinceS,
      changed: this.status !== previous,
    };
  }

  private advance(tS: number, offsetM: number, accuracyM: number): void {
    const gap = this.lastS !== null && tS - this.lastS > MAX_GAP_S;
    this.lastS = tS;
    if (offsetM <= this.exitM) {
      this.status = 'on_route';
      this.sinceS = null;
      return;
    }
    if (this.status === 'off_route') return;
    if (this.status === 'suspect' && gap) {
      this.status = 'on_route';
      this.sinceS = null;
    }
    if (offsetM > this.enterM + Math.max(0, accuracyM - NOMINAL_ACCURACY_M)) {
      if (this.status === 'on_route') {
        this.status = 'suspect';
        this.sinceS = tS;
      }
      if (tS - this.sinceS! >= this.dwellS) this.status = 'off_route';
    }
  }
}

/** Direction from the current position to the matched point on the route. */
export function returnGuidance(
  lat: number,
  lon: number,
  match: { readonly lat: number; readonly lon: number },
): ReturnGuidance {
  const bearing = bearingDeg(lat, lon, match.lat, match.lon);
  return {
    distanceM: haversineM(lat, lon, match.lat, match.lon),
    bearingDeg: bearing,
    compass: compassPoint(bearing),
  };
}
