import type { CapacitorConfig } from '@capacitor/cli';

const config: CapacitorConfig = {
  appId: 'io.github.xandie985.trailhead',
  appName: 'Trailhead',
  webDir: 'dist',
  // Light icons on the status bar, because the app's header behind it is dark.
  plugins: { SystemBars: { style: 'DARK' } },
};

export default config;
