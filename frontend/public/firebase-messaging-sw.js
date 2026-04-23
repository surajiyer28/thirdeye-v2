/* eslint-env serviceworker */
/* global importScripts, firebase, self */
// Firebase Messaging service worker for web push.
//
// Config is loaded from /firebase-config.js (see firebase-config.js in this
// same directory) at SW install time. If the companion file is empty because
// the user has not filled in EXPO_PUBLIC_FIREBASE_* yet, the SW installs
// cleanly and does nothing — matching the backend's "push disabled" posture.

importScripts(
  "https://www.gstatic.com/firebasejs/10.12.2/firebase-app-compat.js"
);
importScripts(
  "https://www.gstatic.com/firebasejs/10.12.2/firebase-messaging-compat.js"
);
try {
  importScripts("/firebase-config.js");
} catch (e) {
  // firebase-config.js missing — treat as "push disabled".
  console.warn("[sw] firebase-config.js missing:", e);
}

const cfg = (self && self.__FIREBASE_CONFIG__) || {};
if (cfg.apiKey && cfg.projectId && cfg.messagingSenderId && cfg.appId) {
  firebase.initializeApp(cfg);
  const messaging = firebase.messaging();
  messaging.onBackgroundMessage((payload) => {
    const notif = (payload && payload.notification) || {};
    const title = notif.title || "Third Eye";
    const body = notif.body || "";
    self.registration.showNotification(title, {
      body,
      icon: "/favicon.ico",
      data: payload.data || {},
    });
  });
} else {
  console.warn("[sw] Firebase config incomplete — push disabled");
}
