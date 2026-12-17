import { initializeApp } from "https://www.gstatic.com/firebasejs/13.5.1/firebase-app.js";
import { getAnalytics, isSupported as isAnalyticsSupported } from "https://www.gstatic.com/firebasejs/13.5.1/firebase-analytics.js";
import { getAuth } from "https://www.gstatic.com/firebasejs/13.5.1/firebase-auth.js";
import {
  initializeFirestore,
  persistentLocalCache,
  persistentMultipleTabManager,
} from "https://www.gstatic.com/firebasejs/13.5.1/firebase-firestore.js";
import { getStorage } from "https://www.gstatic.com/firebasejs/13.5.1/firebase-storage.js";

const firebaseConfig = {
  apiKey: "AIzaSyB97zf2UjOGOFURdWqoy4o_9lSRwfKaaEU",
  authDomain: "faithtrack-35c2c.firebaseapp.com",
  projectId: "faithtrack-35c2c",
  storageBucket: "faithtrack-35c2c.firebasestorage.app",
  messagingSenderId: "600381849425",
  appId: "1:600381849425:web:f1812947573df9ba911d70",
  measurementId: "G-LS9VW3NN36"
};

export const app = initializeApp(firebaseConfig);
export const auth = getAuth(app);
export const db = initializeFirestore(app, {
  localCache: persistentLocalCache({ tabManager: persistentMultipleTabManager() }),
});
export const storage = getStorage(app);

let analytics = null;
isAnalyticsSupported()
  .then((supported) => {
    if (supported) {
      analytics = getAnalytics(app);
      if (window.faithTrackFirebase) {
        window.faithTrackFirebase.analytics = analytics;
      }
    }
  })
  .catch(() => {});

window.faithTrackFirebase = { app, auth, db, storage, analytics };
