import { DARK, type Flavor, LIGHT, layers } from '@protomaps/basemaps';
import type { LayerSpecification, StyleSpecification } from 'maplibre-gl';
import type { Pack } from './pack';

export const PACK_SOURCE = 'pack';

const LIGHT_FLAVOR: Flavor = {
  ...LIGHT,
  background: '#e4e7df',
  earth: '#eef0e8',
  park_a: '#d3e2c8',
  park_b: '#c3d8b6',
  wood_a: '#cfdfc4',
  wood_b: '#bfd4b2',
  scrub_a: '#dbe5cd',
  scrub_b: '#cfdcbf',
  water: '#9cc7dc',
};

const DARK_FLAVOR: Flavor = {
  ...DARK,
  background: '#12181a',
  earth: '#182022',
  park_a: '#1b2c23',
  park_b: '#1b2c23',
  wood_a: '#1b2c23',
  wood_b: '#1b2c23',
  scrub_a: '#1c2a24',
  scrub_b: '#1c2a24',
  water: '#1d3b4d',
};

/** Footpaths, which a road-oriented style barely shows but a walker needs most. */
const paths = (dark: boolean): LayerSpecification => ({
  id: 'footpaths',
  type: 'line',
  source: PACK_SOURCE,
  'source-layer': 'roads',
  filter: ['==', ['get', 'kind'], 'path'],
  minzoom: 12,
  layout: { 'line-cap': 'butt', 'line-join': 'round' },
  paint: {
    'line-color': dark ? '#c9a27a' : '#8a4b1f',
    'line-width': ['interpolate', ['linear'], ['zoom'], 12, 0.7, 16, 2],
    'line-dasharray': [3, 1.5],
  },
});

/** No `glyphs` URL: MapLibre then draws labels with the device's own fonts, offline. */
export function mapStyle(pack: Pack | null, dark: boolean): StyleSpecification {
  const flavor = dark ? DARK_FLAVOR : LIGHT_FLAVOR;
  const background: LayerSpecification = {
    id: 'empty',
    type: 'background',
    paint: { 'background-color': flavor.background },
  };
  if (!pack) return { version: 8, sources: {}, layers: [background] };

  const base = layers(PACK_SOURCE, flavor, { lang: 'en' });
  const firstLabel = base.findIndex((layer) => layer.type === 'symbol');
  return {
    version: 8,
    sprite: new URL(`sprites/${dark ? 'dark' : 'light'}`, document.baseURI).href,
    sources: {
      [PACK_SOURCE]: {
        type: 'vector',
        url: `pmtiles://${pack.id}`,
        attribution:
          '<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap contributors</a>, Protomaps',
      },
    },
    layers: [...base.slice(0, firstLabel), paths(dark), ...base.slice(firstLabel)],
  };
}
