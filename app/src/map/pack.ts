/**
 * Offline map packs: a PMTiles file and a manifest with its SHA-256.
 *
 * The whole file is read and verified before use. Reading parts of it over HTTP would be
 * cheaper, but Capacitor's Android file server does not honour byte ranges correctly, and an
 * offline map that fails halfway is the complaint this app exists to fix.
 */
import type { RangeResponse, Source } from 'pmtiles';
import type { TrackPoint } from '../core/types';
import type { Database } from '../data/database';
import { sha256Hex } from '../data/treks';

export interface PackManifest {
  readonly file: string;
  readonly sha256: string;
  /** west, south, east, north */
  readonly bbox: readonly [number, number, number, number];
  readonly minzoom: number;
  readonly maxzoom: number;
  readonly attribution: string;
  /** Date of the map data, YYYYMMDD. */
  readonly build: string;
}

export interface Pack {
  readonly id: string;
  readonly title: string;
  readonly manifest: PackManifest;
  readonly data: Blob;
}

export class PackError extends Error {}

const BUNDLED = { id: 'trento', title: 'Trento, Monte Celva', path: 'packs/trento/' };

async function read(path: string): Promise<Response> {
  const response = await fetch(path).catch(() => null);
  if (!response?.ok) throw new PackError(`The offline map is missing (${path}).`);
  return response;
}

export async function loadBundledPack(): Promise<Pack> {
  const manifest = (await (await read(`${BUNDLED.path}manifest.json`)).json()) as PackManifest;
  const bytes = await (await read(BUNDLED.path + manifest.file)).arrayBuffer();
  if ((await sha256Hex(bytes)) !== manifest.sha256) {
    throw new PackError('The offline map is damaged: its checksum does not match.');
  }
  return { id: BUNDLED.id, title: BUNDLED.title, manifest, data: new Blob([bytes]) };
}

export async function recordVerified(db: Database, pack: Pack): Promise<void> {
  await db.batch([
    {
      sql: 'INSERT OR REPLACE INTO packs (id, sha256, size_bytes, verified_at) VALUES (?, ?, ?, ?)',
      params: [pack.id, pack.manifest.sha256, pack.data.size, Date.now()],
    },
  ]);
}

export type Coverage = 'whole' | 'part' | 'none';

export function coverageOf(manifest: PackManifest, points: readonly TrackPoint[]): Coverage {
  const [west, south, east, north] = manifest.bbox;
  let inside = 0;
  for (const { lat, lon } of points) {
    if (lon >= west && lon <= east && lat >= south && lat <= north) inside++;
  }
  if (inside === 0) return 'none';
  return inside === points.length ? 'whole' : 'part';
}

export class BlobSource implements Source {
  constructor(
    private readonly key: string,
    private readonly data: Blob,
  ) {}

  getKey(): string {
    return this.key;
  }

  async getBytes(offset: number, length: number): Promise<RangeResponse> {
    return { data: await this.data.slice(offset, offset + length).arrayBuffer() };
  }
}
