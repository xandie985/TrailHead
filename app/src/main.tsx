import { registerSW } from 'virtual:pwa-register';
import { App as AndroidApp } from '@capacitor/app';
import { render } from 'preact';
import { isNative } from './platform/files';
import { start } from './state';
import { App } from './ui/App';
import './ui/app.css';

// On Android the files are inside the APK. In a browser, the service worker stores them.
if (!isNative()) registerSW({ immediate: true });
// Android's Back would otherwise always leave the app.
else {
  void AndroidApp.addListener('backButton', ({ canGoBack }) => {
    if (canGoBack) history.back();
    else void AndroidApp.exitApp();
  });
}
render(<App />, document.getElementById('app')!);
void start();
