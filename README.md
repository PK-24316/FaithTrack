# FaithTrack — fresh rebuild

A fresh Flask application for personal spiritual-life tracking. This project is independent of the previous FaithTrack source files.

## Features
- Email registration and sign-in; per-user private records
- Finance: tithes, offerings, bussing, honour and monthly/yearly totals
- Prayer hours and descriptions
- Bible chapters read
- Ministry leaders, souls won and fellowships
- Messages grouped by preacher/title with notes
- Books, author, chapters and notes
- Monthly targets with progress percentages
- Dedicated yearly graphs and averages pages
- Light/dark appearance toggle
- Seeded demo account and sample records

## Run locally
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000

## Demo login
- Email: `demo@faithtrack.app`
- Password: `FaithTrack2026!`

The database is SQLite by default (`instance/faithtrack.db`). Set `DATABASE_URL` to a PostgreSQL connection string for hosted deployment. Set a strong `SECRET_KEY` in production.
