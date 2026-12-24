import { registerSW } from 'virtual:pwa-register';
import { render } from 'preact';
import { isNative } from './platform/files';
import { start } from './state';
import { App } from './ui/App';
import './ui/app.css';

// On Android the files are inside the APK. In a browser, the service worker stores them.
if (!isNative()) registerSW({ immediate: true });
render(<App />, document.getElementById('app')!);
void start();
