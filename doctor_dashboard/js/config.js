// App configuration. The only file to change when the FastAPI backend is ready.
//
// dataSource (the default is 'api'; the demo data is an explicit choice: open any page with ?data=mock, e.g.
// index.html?data=mock. The tab remembers it, ?data=api goes back, and this file stays untouched — see
// js/core/datasource.js):
//   'api'  — the FastAPI backend at apiBaseUrl (see js/data/http.js for the expected endpoints). The doctor signs in
//            on login.html (Firebase email + password, js/data/auth.js).
//   'mock' — local demo data (js/data/mock/sample-data.js). No server needed; works with Live Server. Every page,
//            the login page included, shows a "Demo data" tag.
// Backend data is kept for up to 30 seconds per browser tab (js/data/cache.js) so moving between pages is fast: data
//   changed in the Patient or Caregiver App can take up to 30 seconds to appear here. SOS calls are always read fresh,
//   and so are the Notifications page and the chat's refresh. The doctor's own changes show at once (every write
//   drops the copy), and signing out or another account drops it too.
// testMode: in demo mode only, loads the test patients (Sobhi, Soso, Fofo) from js/data/mock/demo-patients.js and
//   allows ?demo= scenarios. It has no effect with the backend.
import { chooseDataSource } from './core/datasource.js';

const tabStorage = () => { try { return globalThis.sessionStorage ?? null; } catch (e) { return null; } };

export const CONFIG = {
  dataSource: chooseDataSource({ search: globalThis.location?.search, storage: tabStorage() }),
  apiBaseUrl: 'http://127.0.0.1:8000/api/v1',
  // Web API key of the Firebase project (the same public key as the web app in patient_interface/lib/firebase_options.dart).
  // It only identifies the project for sign-in; it is not a secret.
  firebaseApiKey: 'AIzaSyBjUiltlltjutYGl_RydKn9ro001kVsao0',
  testMode: true,
  defaultLang: 'en',
};
