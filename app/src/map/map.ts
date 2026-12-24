/** MapLibre set up for offline use: tiles come from the verified pack, never from the network. */
import type { FeatureCollection, GeoJSON } from 'geojson';
import * as maplibregl from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import { PMTiles, Protocol } from 'pmtiles';
import { describe } from '../core/taxonomy';
import type { Route } from '../core/types';
import { BlobSource, type Pack } from './pack';
import { mapStyle } from './style';

maplibregl.setWorkerUrl(workerUrl);
const protocol = new Protocol();
maplibregl.addProtocol('pmtiles', protocol.tile);

const darkMode = matchMedia('(prefers-color-scheme: dark)');
const EMPTY: FeatureCollection = { type: 'FeatureCollection', features: [] };

export function createMap(container: HTMLElement, pack: Pack | null): maplibregl.Map {
  if (pack) protocol.add(new PMTiles(new BlobSource(pack.id, pack.data)));
  const map = new maplibregl.Map({
    container,
    style: mapStyle(pack, darkMode.matches),
    maxZoom: 18,
    dragRotate: false,
    pitchWithRotate: false,
    attributionControl: { compact: true },
  });
  map.touchZoomRotate.disableRotation();
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
  map.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-left');
  return map;
}

function boundsOf(route: Route): maplibregl.LngLatBounds {
  const bounds = new maplibregl.LngLatBounds();
  for (const { lon, lat } of route.points) bounds.extend([lon, lat]);
  return bounds;
}

function markerElement(className: string, text: string, label: string): HTMLElement {
  const element = document.createElement('button');
  element.type = 'button';
  element.className = `map-pin ${className}`;
  element.textContent = text;
  element.setAttribute('aria-label', label);
  // A key press also makes a button click. MapLibre would open the popup on one and close it on
  // the other.
  element.addEventListener('keypress', (event) => event.stopImmediatePropagation());
  return element;
}

export interface RouteMap {
  /** Marks a position on the route, or removes the mark. */
  showPosition(position: { lat: number; lon: number } | null): void;
  destroy(): void;
}

export function showRoute(container: HTMLElement, pack: Pack | null, route: Route): RouteMap {
  const map = createMap(container, pack);
  const bounds = boundsOf(route);
  map.fitBounds(bounds, {
    padding: { top: 40, bottom: 48, left: 32, right: 76 },
    animate: false,
    maxZoom: 16,
  });

  let marked: GeoJSON = EMPTY;
  const drawRoute = () => {
    const line = {
      type: 'Feature',
      properties: {},
      geometry: { type: 'LineString', coordinates: route.points.map((p) => [p.lon, p.lat]) },
    } as const;
    map.addSource('route', { type: 'geojson', data: line });
    map.addSource('position', { type: 'geojson', data: marked });
    const round = { 'line-cap': 'round', 'line-join': 'round' } as const;
    map.addLayer({
      id: 'route-casing',
      type: 'line',
      source: 'route',
      layout: round,
      paint: { 'line-color': darkMode.matches ? '#0b1113' : '#ffffff', 'line-width': 8 },
    });
    map.addLayer({
      id: 'route-line',
      type: 'line',
      source: 'route',
      layout: round,
      paint: { 'line-color': darkMode.matches ? '#ffb020' : '#d2430b', 'line-width': 4 },
    });
    map.addLayer({
      id: 'position',
      type: 'circle',
      source: 'position',
      paint: {
        'circle-radius': 8,
        'circle-color': '#0b63ce',
        'circle-stroke-color': '#ffffff',
        'circle-stroke-width': 3,
      },
    });
  };
  // Runs again whenever the colour scheme replaces the style, which drops added layers.
  map.on('style.load', drawRoute);
  const restyle = () => map.setStyle(mapStyle(pack, darkMode.matches), { diff: false });
  darkMode.addEventListener('change', restyle);

  const pin = (lat: number, lon: number, element: HTMLElement, text: string) =>
    new maplibregl.Marker({ element })
      .setLngLat([lon, lat])
      .setPopup(new maplibregl.Popup({ offset: 16, closeButton: false }).setText(text))
      .addTo(map);
  for (const poi of route.pois) {
    const { icon, label, category } = describe(poi.type);
    const text = `${poi.name}, ${label.toLowerCase()}`;
    pin(poi.lat, poi.lon, markerElement(`pin-${category}`, icon, text), text);
  }
  const first = route.points[0]!;
  const last = route.points.at(-1)!;
  pin(last.lat, last.lon, markerElement('pin-end', 'F', 'Finish'), 'Finish');
  pin(first.lat, first.lon, markerElement('pin-start', 'S', 'Start'), 'Start');

  return {
    showPosition(position) {
      marked = position
        ? {
            type: 'Feature',
            properties: {},
            geometry: { type: 'Point', coordinates: [position.lon, position.lat] },
          }
        : EMPTY;
      void map.getSource<maplibregl.GeoJSONSource>('position')?.setData(marked);
    },
    destroy() {
      darkMode.removeEventListener('change', restyle);
      map.remove();
    },
  };
}
