# ViralClip Monorepo (Backend + Web + Mobile)

Built on top of `scripts/sc/` from `gta6-auto-clipper`, exposing one shared FastAPI + worker backend for both the Next.js web app and the Expo React Native mobile app.

## Structure

- `backend/` — FastAPI server (`app/main.py`), async job runner (`app/worker.py`), and your existing `sc/` Whisper + LLM virality + FFmpeg engine.
- `apps/web/` — Next.js App Router + Tailwind web studio.
- `apps/mobile/` — Expo (iOS & Android) mobile app.
- `packages/shared/` — Shared TypeScript types.

## Quick Start

### 1. Backend
```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export GEMINI_API_KEY="your_key_here"
uvicorn app.main:app --reload --port 8000
```

### 2. Website
```bash
cd apps/web
npm install
npm run dev
```
Open `http://localhost:3000`.

### 3. Mobile App
```bash
cd apps/mobile
npm install
npx expo start
```
