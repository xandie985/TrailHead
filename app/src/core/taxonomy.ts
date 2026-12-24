/** Point-of-interest types: labels, glyphs, colours and roles. `describe` never fails. */

export type Category = 'water' | 'sleep' | 'exit' | 'view' | 'hazard' | 'other';

export interface PoiType {
  readonly key: string;
  readonly label: string;
  readonly icon: string;
  readonly color: string;
  readonly category: Category;
}

const COLOR: Record<Category, string> = {
  water: '#1d6fb8',
  sleep: '#2e7d32',
  exit: '#c62828',
  view: '#6a4c93',
  hazard: '#ef6c00',
  other: '#616161',
};

const TABLE: readonly (readonly [key: string, label: string, icon: string, category: Category])[] =
  [
    ['drinking_water', 'Drinking water', '💧', 'water'],
    ['water_point', 'Water point', '🚰', 'water'],
    ['fountain', 'Fountain', '⛲', 'water'],
    ['spring', 'Spring (treat before drinking)', '💦', 'water'],
    ['alpine_hut', 'Alpine hut', '🏡', 'sleep'],
    ['wilderness_hut', 'Wilderness hut', '🛖', 'sleep'],
    ['camp_site', 'Camp site', '⛺', 'sleep'],
    ['shelter', 'Shelter', '☂', 'sleep'],
    ['bus_stop', 'Bus stop', '🚌', 'exit'],
    ['parking', 'Parking', '🅿', 'exit'],
    ['phone', 'Emergency phone', '📞', 'exit'],
    ['viewpoint', 'Viewpoint', '👁', 'view'],
    ['peak', 'Peak', '▲', 'view'],
    ['hazard', 'Hazard', '⚠', 'hazard'],
    ['other', 'Point of interest', '📍', 'other'],
  ];

const TYPES = new Map<string, PoiType>(
  TABLE.map(([key, label, icon, category]) => [
    key,
    { key, label, icon, category, color: COLOR[category] },
  ]),
);

const keysOf = (category: Category): ReadonlySet<string> =>
  new Set(TABLE.filter((row) => row[3] === category).map((row) => row[0]));

export const WATER_TYPES = keysOf('water');
export const SLEEP_TYPES = keysOf('sleep');
export const EXIT_TYPES = keysOf('exit');

export function describe(type: string): PoiType {
  const known = TYPES.get(type);
  if (known) return known;
  const other = TYPES.get('other')!;
  const text = type.replaceAll('_', ' ').trim().toLowerCase();
  const label =
    !text || text === 'unknown' ? other.label : text.charAt(0).toUpperCase() + text.slice(1);
  return { ...other, key: type, label };
}
