/**
 * Reads and writes GPX. Files are untrusted input. The rules match
 * trailhead/services/gpx_io.py: a place's type comes only from an explicit <type>, because
 * guessing "water" from a name could send someone to a source that is not there.
 */
import { haversineM } from '../core/geo';
import { cleanName, type LatLonEle, RouteError } from '../core/route';
import type { PoiInput, PoiSource, Route } from '../core/types';

export const MAX_GPX_BYTES = 10 * 1024 * 1024;
export const MAX_GPX_POINTS = 30_000;
export const MAX_WAYPOINTS = 500;
const SEGMENT_GAP_WARN_M = 100;

export interface ParsedGpx {
  readonly name: string;
  readonly points: readonly LatLonEle[];
  readonly waypoints: readonly PoiInput[];
  readonly warnings: readonly string[];
}

function decode(bytes: Uint8Array): string {
  const [first, second] = bytes;
  const utf16 =
    first === 0xff && second === 0xfe
      ? 'utf-16le'
      : first === 0xfe && second === 0xff
        ? 'utf-16be'
        : null;
  const head = new TextDecoder('latin1').decode(bytes.subarray(0, 200));
  const declared = /^\s*<\?xml[^>]*\sencoding\s*=\s*["']([\w.:-]+)["']/.exec(head)?.[1];
  try {
    return new TextDecoder(utf16 ?? declared ?? 'utf-8', { fatal: true }).decode(bytes);
  } catch {
    throw new RouteError('file is not valid XML: its text encoding could not be read');
  }
}

function parseXml(bytes: Uint8Array): Element {
  const text = decode(bytes);
  // Refused before parsing: a DTD is the only way in for entity-expansion attacks.
  if (text.includes('<!DOCTYPE')) {
    throw new RouteError('file contains a DTD or entity declaration, which is not allowed');
  }
  const root = new DOMParser().parseFromString(text, 'application/xml').documentElement;
  if (!root || root.ownerDocument.getElementsByTagName('parsererror').length > 0) {
    throw new RouteError('file is not valid XML');
  }
  if (root.localName !== 'gpx') throw new RouteError('file is not a GPX document');
  return root;
}

/** Direct children by local name, so GPX 1.0, 1.1 and prefixed files read the same. */
const children = (parent: Element, name: string): Element[] =>
  Array.from(parent.children).filter((child) => child.localName === name);

const childText = (parent: Element, name: string): string =>
  children(parent, name)[0]?.textContent ?? '';

// Each digit can match in one place only, so a hostile megabyte of digits cannot stall the app.
const NUMBER = /^[+-]?(\d+(\.\d*)?|\.\d+)(e[+-]?\d+)?$/i;

function toNumber(text: string | null, what: string): number {
  const trimmed = text?.trim() ?? '';
  if (!NUMBER.test(trimmed)) throw new RouteError(`missing or non-numeric ${what}`);
  const value = Number(trimmed);
  if (!Number.isFinite(value)) throw new RouteError(`non-finite ${what}`);
  return value;
}

function readPoint(element: Element): LatLonEle {
  const lat = toNumber(element.getAttribute('lat'), 'latitude');
  const lon = toNumber(element.getAttribute('lon'), 'longitude');
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180) {
    throw new RouteError(`coordinates out of range: ${lat}, ${lon}`);
  }
  const ele = childText(element, 'ele').trim();
  return [lat, lon, ele ? toNumber(ele, 'elevation') : null];
}

function readWaypoint(element: Element, index: number): PoiInput {
  const [lat, lon] = readPoint(element);
  const type = cleanName(childText(element, 'type'), 40)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');
  const source = childText(element, 'src').trim().toLowerCase();
  return {
    id: `gpx-${index}`,
    lat,
    lon,
    type: type || 'waypoint',
    name: cleanName(childText(element, 'name')) || 'Waypoint',
    source: source === 'osm' || source === 'user' ? (source as PoiSource) : 'gpx',
  };
}

const readSegments = (parents: Element[], pointTag: string): LatLonEle[][] =>
  parents.map((parent) => children(parent, pointTag).map(readPoint)).filter((s) => s.length > 0);

export function parseGpx(bytes: Uint8Array): ParsedGpx {
  if (bytes.length > MAX_GPX_BYTES) {
    throw new RouteError(`file is larger than the ${MAX_GPX_BYTES / 1024 ** 2} MB limit`);
  }
  const root = parseXml(bytes);
  let used = children(root, 'trk');
  let segments = readSegments(
    used.flatMap((track) => children(track, 'trkseg')),
    'trkpt',
  );
  if (segments.length === 0) {
    used = children(root, 'rte');
    segments = readSegments(used, 'rtept');
  }

  const wpts = children(root, 'wpt');
  const points = segments.flat();
  if (points.length + wpts.length > MAX_GPX_POINTS) {
    throw new RouteError(`file has more than ${MAX_GPX_POINTS} points`);
  }
  if (wpts.length > MAX_WAYPOINTS) {
    throw new RouteError(`file has more than ${MAX_WAYPOINTS} waypoints`);
  }
  if (points.length === 0) {
    const hint = wpts.length > 0 ? ' It only has waypoints, which are not a route.' : '';
    throw new RouteError(`no track or route found in the file.${hint}`);
  }

  const warnings: string[] = [];
  if (used.length > 1) {
    warnings.push(`The file holds ${used.length} tracks; they were joined in file order.`);
  }
  let widestGapM = 0;
  for (let i = 1; i < segments.length; i++) {
    const [lat1, lon1] = segments[i - 1]!.at(-1)!;
    const [lat2, lon2] = segments[i]![0]!;
    widestGapM = Math.max(widestGapM, haversineM(lat1, lon1, lat2, lon2));
  }
  if (widestGapM > SEGMENT_GAP_WARN_M) {
    warnings.push(
      `The track has gaps up to ${widestGapM.toFixed(0)} m; they are counted as straight lines.`,
    );
  }

  const metadata = children(root, 'metadata')[0];
  const name =
    (metadata && childText(metadata, 'name')) ||
    childText(root, 'name') ||
    used.map((track) => childText(track, 'name')).find(Boolean) ||
    '';
  return { name: cleanName(name), points, waypoints: wpts.map(readWaypoint), warnings };
}

const escapeXml = (text: string): string =>
  text.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!);

/** GPX 1.1 with the track and every place as a typed waypoint. */
export function routeToGpx(route: Route): string {
  const position = (p: { lat: number; lon: number }) =>
    `lat="${p.lat.toFixed(7)}" lon="${p.lon.toFixed(7)}"`;
  const name = `<name>${escapeXml(cleanName(route.name))}</name>`;
  const withElevation = route.elevationSource !== 'none';
  return [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<gpx version="1.1" creator="Trailhead" xmlns="http://www.topografix.com/GPX/1/1">',
    `<metadata>${name}</metadata>`,
    // The GPX schema fixes the order of the children: name, src, type.
    ...route.pois.map(
      (p) =>
        `<wpt ${position(p)}><name>${escapeXml(cleanName(p.name))}</name>` +
        `<src>${p.source}</src><type>${escapeXml(p.type)}</type></wpt>`,
    ),
    `<trk>${name}<trkseg>`,
    ...route.points.map((p) =>
      withElevation
        ? `<trkpt ${position(p)}><ele>${p.ele.toFixed(2)}</ele></trkpt>`
        : `<trkpt ${position(p)}/>`,
    ),
    '</trkseg></trk>',
    '</gpx>',
    '',
  ].join('\n');
}
