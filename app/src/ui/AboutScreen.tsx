import { version } from '../../package.json';

const LIBRARIES = [
  ['MapLibre GL JS', 'BSD-3-Clause'],
  ['Protomaps Basemaps and PMTiles', 'BSD-3-Clause'],
  ['Capacitor', 'MIT'],
  ['Capacitor Community SQLite', 'MIT'],
  ['SQLite Wasm', 'Apache-2.0'],
  ['Preact', 'MIT'],
  ['Tangrams map icons', 'MIT'],
  ['Outfit and Share Tech Mono fonts', 'OFL-1.1'],
] as const;

export function AboutScreen() {
  return (
    <main class="page prose">
      <h1>About Trailhead</h1>
      <p>
        A free, open-source trail computer. Version {version}, an early preview: it imports and
        shows routes, and does not guide you on the trail yet.
      </p>
      <p class="warning">
        Not a safety device. Carry a paper map, and know how to call for help where you walk.
      </p>
      <h2>Your data</h2>
      <p>
        Your treks are stored on this device only. There is no account, no tracking and no server
        that receives them. Removing the app, or clearing this site's data in a browser, deletes
        them, so export what you want to keep.
      </p>
      <h2>Map data</h2>
      <p>
        ©{' '}
        <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">
          OpenStreetMap contributors
        </a>
        , available under the Open Database License. Map tiles by{' '}
        <a href="https://protomaps.com" target="_blank" rel="noopener">
          Protomaps
        </a>
        . Heights in the example route come from{' '}
        <a href="https://open-meteo.com" target="_blank" rel="noopener">
          Open-Meteo
        </a>{' '}
        (Copernicus DEM, CC BY 4.0).
      </p>
      <h2>Software</h2>
      <p>
        <a href="https://github.com/xandie985/TrailHead" target="_blank" rel="noopener">
          Source code
        </a>{' '}
        under the MIT licence. Built with:
      </p>
      <ul>
        {LIBRARIES.map(([name, licence]) => (
          <li key={name}>
            {name} ({licence})
          </li>
        ))}
      </ul>
    </main>
  );
}
