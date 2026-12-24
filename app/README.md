# Trailhead app

The Android and web version of Trailhead: one TypeScript codebase, offline by design, no account and no server.

This is an early preview (milestone A0 in the [roadmap](../docs/ROADMAP.md)). It opens a map, imports and exports GPX, and shows a route with its statistics, profile and places. It does **not** record or guide a walk yet.

## Run it

Needs Node 24 or newer.

```bash
cd app
npm ci
npm run dev        # development server
npm run build      # production build in dist/
npm run preview    # serve that build on http://localhost:4173, with offline support
```

## Get the Android app

Each run of the [App workflow](https://github.com/xandie985/TrailHead/actions/workflows/app.yml) attaches `trailhead-debug-apk`. Download it (you must be signed in to GitHub), unzip it, and open the APK on a phone with Android 8 or newer. Android asks you to allow installs from that source. It is a debug build, so uninstall it before you install one from another run.

To build it yourself you need JDK 21 and the Android SDK:

```bash
npm run android:apk    # writes android/app/build/outputs/apk/debug/app-debug.apk
```

## Test it

```bash
npm run check          # Biome and the TypeScript compiler
npm test               # unit tests and the golden fixtures
npm run build && npm run test:browser
npm run test:android   # installed APK in airplane mode; erases the app's data on that device
```

## How it is built

| Path | What it does |
|---|---|
| `src/core/` | The algorithms in [`spec/algorithms.md`](../spec/algorithms.md): statistics, walking time, matching, off-route alerts, GPS filter, day stages, first-aid search. No browser or Android code. Both this and the Python version must pass `spec/fixtures/` |
| `src/data/` | GPX files and the SQLite database |
| `src/map/` | MapLibre, the map style and offline map packs |
| `src/ui/` | Screens, in Preact |
| `android/` | The Capacitor Android project |

Choices that are not obvious from the code:

- **One SQL, three databases.** Android uses its own SQLite through a plugin, the browser uses SQLite Wasm in a worker, and the tests use Node's. The browser version allows one open tab at a time.
- **A map pack is loaded whole and its SHA-256 checked before use.** A damaged pack gives an error instead of blank tiles. Large regions will need the pack on disk with ranged reads (A1).
- **Map labels use the device's fonts**, so no font files are downloaded.
- **Android cloud backup is off**, because the app says treks stay on the device.

Stage planning, navigation, the GPS filter and first aid are in `src/core/` and tested, but no screen uses them yet.
