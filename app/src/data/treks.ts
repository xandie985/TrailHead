/** Stores and loads treks. Statistics are kept for the list; a full route is always rebuilt. */
import { buildRoute, type LatLonEle } from '../core/route';
import type { PoiInput, Route } from '../core/types';
import type { Database, Statement } from './database';
import { type ParsedGpx, parseGpx } from './gpx';

export type TrekOrigin = 'example' | 'import';

export interface TrekSummary {
  readonly id: string;
  readonly name: string;
  readonly origin: TrekOrigin;
  readonly createdAt: number;
  readonly distanceM: number;
  /** null when the file had no elevation. */
  readonly gainM: number | null;
  readonly lossM: number | null;
  readonly movingTimeS: number;
}

export interface Imported {
  readonly id: string;
  /** The same file was imported before; that trek is kept and nothing is added. */
  readonly alreadySaved: boolean;
}

const POINTS_PER_CHUNK = 5000;

const SUMMARY_COLUMNS = `id, name, origin, created_at AS createdAt, distance_m AS distanceM,
  gain_m AS gainM, loss_m AS lossM, moving_time_s AS movingTimeS`;

export async function sha256Hex(bytes: BufferSource): Promise<string> {
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  return Array.from(digest, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

const routeOf = (parsed: ParsedGpx, name: string): Route =>
  buildRoute(name, parsed.points, parsed.waypoints, { warnings: parsed.warnings });

export class TrekStore {
  constructor(private readonly db: Database) {}

  list(): Promise<TrekSummary[]> {
    return this.db.all(`SELECT ${SUMMARY_COLUMNS} FROM treks ORDER BY created_at DESC, id`);
  }

  /** Throws RouteError, whose message can be shown, if the file is not a usable route. */
  async importGpx(
    bytes: Uint8Array<ArrayBuffer>,
    fileName: string,
    origin: TrekOrigin = 'import',
  ): Promise<Imported> {
    const parsed = parseGpx(bytes);
    const fallback = fileName.replace(/\.[^.]*$/, '');
    const route = routeOf(parsed, parsed.name || fallback);
    const hash = await sha256Hex(bytes);
    const [existing] = await this.db.all<{ id: string }>(
      'SELECT id FROM treks WHERE content_hash = ?',
      [hash],
    );
    if (existing) return { id: existing.id, alreadySaved: true };

    const id = crypto.randomUUID();
    const { stats } = route;
    const hasElevation = route.elevationSource !== 'none';
    const statements: Statement[] = [
      {
        sql: `INSERT INTO treks (id, name, origin, content_hash, created_at, distance_m, gain_m,
                loss_m, moving_time_s, import_notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
        params: [
          id,
          route.name,
          origin,
          hash,
          Date.now(),
          stats.distanceM,
          hasElevation ? stats.gainM : null,
          hasElevation ? stats.lossM : null,
          stats.movingTimeS,
          JSON.stringify(parsed.warnings),
        ],
      },
    ];
    for (let start = 0; start < parsed.points.length; start += POINTS_PER_CHUNK) {
      statements.push({
        sql: 'INSERT INTO route_chunks (trek_id, seq, points) VALUES (?, ?, ?)',
        params: [
          id,
          start / POINTS_PER_CHUNK,
          JSON.stringify(parsed.points.slice(start, start + POINTS_PER_CHUNK)),
        ],
      });
    }
    for (const [seq, w] of parsed.waypoints.entries()) {
      statements.push({
        sql: `INSERT INTO waypoints (id, trek_id, seq, lat, lon, type, name, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
        params: [w.id, id, seq, w.lat, w.lon, w.type, w.name, w.source],
      });
    }
    await this.db.batch(statements);
    return { id, alreadySaved: false };
  }

  async load(id: string): Promise<Route | null> {
    const [trek] = await this.db.all<{ name: string; notes: string }>(
      'SELECT name, import_notes AS notes FROM treks WHERE id = ?',
      [id],
    );
    if (!trek) return null;
    const [chunks, waypoints] = await Promise.all([
      this.db.all<{ points: string }>(
        'SELECT points FROM route_chunks WHERE trek_id = ? ORDER BY seq',
        [id],
      ),
      this.db.all<PoiInput>(
        'SELECT id, lat, lon, type, name, source FROM waypoints WHERE trek_id = ? ORDER BY seq',
        [id],
      ),
    ]);
    const points = chunks.flatMap((chunk) => JSON.parse(chunk.points) as LatLonEle[]);
    return buildRoute(trek.name, points, waypoints, {
      warnings: JSON.parse(trek.notes) as string[],
    });
  }

  async remove(id: string): Promise<void> {
    await this.db.batch([{ sql: 'DELETE FROM treks WHERE id = ?', params: [id] }]);
  }

  async wasSeeded(): Promise<boolean> {
    return (await this.db.all("SELECT 1 FROM meta WHERE key = 'example-added'")).length > 0;
  }

  /** Remembered separately, so that deleting the example does not bring it back. */
  async markSeeded(): Promise<void> {
    await this.db.batch([{ sql: "INSERT OR REPLACE INTO meta VALUES ('example-added', '1')" }]);
  }
}
