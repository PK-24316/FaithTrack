# Firebase Sync & Email Verification Setup

FaithTrack uses Firebase Authentication (for email verification and password reset emails) and Cloud Firestore (for syncing your records, targets, and settings across devices).

## 1. Create a Firebase Project
1. Go to [Firebase Console](https://console.firebase.google.com/) and create a project (e.g. `faithtrack`).
2. In **Authentication → Sign-in method**, enable **Email/Password**.
3. In **Firestore Database**, click **Create database** (start in production mode).

## 2. Set Firestore Security Rules
In **Firestore Database → Rules**, paste these rules so each user can only read/write their own journal after verifying their email:

```javascript
rules_version = '2';
service cloud.firestore {
  match /databases/{database}/documents {
    match /faithtrack_users/{userId} {
      allow read, write: if request.auth != null
        && request.auth.uid == userId
        && request.auth.token.email_verified == true;
    }
  }
}
```

Click **Publish**.

## 3. Add Your Keys to `.env`
1. In Firebase Console, open **Project Settings** (gear icon) → **General**.
2. Copy your **Web API Key** and **Project ID**.
3. Copy `.env.example` to `.env` in this folder and paste both values:

```env
SECRET_KEY=your-random-secret-key
FIREBASE_API_KEY=AIza...
FIREBASE_PROJECT_ID=your-project-id
```

4. Restart `app.py`. FaithTrack will automatically switch from **Local mode** to **Firebase cloud sync**, send verification emails on sign-up, enable **Forgot password?**, and sync your journal across devices.
