/** Spherical geometry. See section 1 of spec/algorithms.md. */

export const EARTH_RADIUS_M = 6_371_008.8;

const RAD = Math.PI / 180;

export const radians = (deg: number): number => deg * RAD;
export const degrees = (rad: number): number => rad / RAD;

/** The non-negative remainder; `%` in JavaScript keeps the sign of `a`. */
export const mod = (a: number, n: number): number => ((a % n) + n) % n;

export const clamp = (value: number, low: number, high: number): number =>
  Math.min(Math.max(value, low), high);

export function haversineM(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const phi1 = radians(lat1);
  const phi2 = radians(lat2);
  const h =
    Math.sin((phi2 - phi1) / 2) ** 2 +
    Math.cos(phi1) * Math.cos(phi2) * Math.sin(radians(lon2 - lon1) / 2) ** 2;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Initial great-circle bearing in degrees clockwise from north, in [0, 360). */
export function bearingDeg(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const phi1 = radians(lat1);
  const phi2 = radians(lat2);
  const dlam = radians(lon2 - lon1);
  const east = Math.sin(dlam) * Math.cos(phi2);
  const north = Math.cos(phi1) * Math.sin(phi2) - Math.sin(phi1) * Math.cos(phi2) * Math.cos(dlam);
  // The second mod turns 360, which a tiny negative angle rounds to, into 0.
  return mod(mod(degrees(Math.atan2(east, north)), 360), 360);
}

const COMPASS = 'N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW'.split(' ');

export function compassPoint(bearing: number): string {
  return COMPASS[Math.floor(mod(bearing, 360) / 22.5 + 0.5) % 16]!;
}

/** Equirectangular metres around an origin, x east and y north. For spans under about 50 km. */
export class LocalProjection {
  private readonly kx: number;
  private readonly ky = EARTH_RADIUS_M * RAD;

  constructor(
    private readonly lat0: number,
    private readonly lon0: number,
  ) {
    this.kx = this.ky * Math.cos(radians(lat0));
  }

  toXy(lat: number, lon: number): [x: number, y: number] {
    return [(mod(lon - this.lon0 + 180, 360) - 180) * this.kx, (lat - this.lat0) * this.ky];
  }

  toLatLon(x: number, y: number): [lat: number, lon: number] {
    return [this.lat0 + y / this.ky, mod(this.lon0 + x / this.kx + 180, 360) - 180];
  }
}
