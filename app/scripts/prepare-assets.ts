/** Copies the files the app shares with the showcase, so the repository holds one copy of each. */
import { cpSync, mkdirSync, rmSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../../', import.meta.url));
const showcase = `${root}trailhead/`;
const target = `${root}app/public/`;

const COPIES = [
  ['ui/static/basemap', 'packs/trento'],
  ['ui/static/fonts', 'fonts'],
  ['data/routes', 'examples'],
] as const;

for (const [from, to] of COPIES) {
  rmSync(target + to, { recursive: true, force: true });
  mkdirSync(target + to, { recursive: true });
  cpSync(showcase + from, target + to, { recursive: true });
}
