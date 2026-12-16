# ChatPilot AI Agent for Android

This Expo/React Native client uses the existing FastAPI backend and Supabase-backed database. The mobile app never connects directly to Supabase and must not contain `DATABASE_URL`, `SECRET_KEY`, or an AI provider key.

## Features

- Create an account or sign in to a ChatPilot workspace.
- Store the opaque mobile session token with Expo SecureStore.
- Review open and closed conversations with paginated inbox history.
- Create simulated conversations and review, edit, approve, or send AI drafts.
- Rate AI drafts and retry queued email delivery.
- Create, tag, edit, delete, and page through approved FAQ answers.
- View workspace usage and recent AI activity on the dashboard.
- Manage workspace name, reply tone, and configurable automatic acknowledgment settings; connect or disconnect the configured email channel; and open subscription checkout or billing management.
- Review, edit, and approve AI drafts. AI requests show a cost/data confirmation first.
- Confirm before sending email replies, retrying delivery, disconnecting email, or closing conversations.

## Configure the API

The public HTTPS API origin is in `app.json` at `expo.extra.apiUrl`. It currently points to the deployed ChatPilot service. If the backend URL changes, update this value and rebuild the app. This is a public service URL, not a secret.

The mobile backend auth endpoints are `/api/mobile/auth/signup`, `/api/mobile/auth/login`, and `/api/mobile/auth/logout`. They issue random, 14-day bearer sessions stored hashed in the existing `user_sessions` table. The protected API also accepts those bearer tokens while preserving cookie and CSRF behavior for the web client.

## Run on Android

1. Install Node.js 22.13 or newer and Android Studio with an Android SDK, or install Expo Go on a physical Android device.
2. From this directory, run `npm install` once.
3. To start the development server, run `npm start`. Open the QR code with Expo Go. The phone needs network access to the deployed HTTPS backend.
4. To run on an Android emulator with a local native toolchain, start an emulator and run `npm run android`.

The project uses Expo SDK 58 and Expo Router. If installing Expo packages, use `npx expo install <package>` so Expo selects SDK-compatible versions.

## Build and release

The Android application ID is `com.chatpilot.aiagent`. A Play Store or standalone release needs Android device testing, signed EAS/Android builds, a privacy notice, store listing, and Google Play account setup. Do not enable real email delivery until the service is configured with verified provider credentials and tested with consent.

## Validation

- `npm run typecheck`
- `npm run lint`
- `npx expo-doctor`
- `npx expo export --platform android`

