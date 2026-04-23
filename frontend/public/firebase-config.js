/* eslint-env serviceworker */
/* global self */
//
// Firebase web config for the messaging service worker.
//
// The service worker runs OUTSIDE the Expo bundle, so it cannot read the
// EXPO_PUBLIC_FIREBASE_* env vars the rest of the app uses. Paste the same
// values here before deploying. These keys are client-side and considered
// non-secret by Firebase (security comes from API key restrictions + Auth),
// but we still keep this file uncommitted unless you're shipping a build.
//
// Mirror: the same values go into frontend/.env as EXPO_PUBLIC_FIREBASE_*
// so the main-thread getToken() call and the background SW agree on the
// project.
self.__FIREBASE_CONFIG__ = {
  apiKey: "",
  authDomain: "",
  projectId: "",
  storageBucket: "",
  messagingSenderId: "",
  appId: "",
};
