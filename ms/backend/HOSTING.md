## Hosting checklist

### 1) Run the app with a production server

This project includes `waitress`. Most hosts can run:

- `python -m waitress --host=0.0.0.0 --port=%PORT% wsgi:app`

Or just run `python app.py` with:

- `APP_ENV=production`
- `FLASK_DEBUG=0`
- `PORT` set by the hosting provider

### 2) Required environment variables (production)

- `APP_ENV=production`
- `FLASK_SECRET_KEY` (must be a long random string)
- `SESSION_COOKIE_SECURE=1` (HTTPS)
- `ADMIN_USERNAME` / `ADMIN_PASSWORD` (do not keep defaults)

Note: by default the app loads `ms/backend/.env` even if `APP_ENV=production`. To disable this in hosting environments, set:

- `LOAD_DOTENV=0`

### 3) Database (required for most admin features)

You need a MySQL database (managed service or your own instance).

Set either:

- `DATABASE_URL=mysql://user:password@host:3306/ms_construction`

Or the individual vars:

- `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`

### Reviews storage fallback (development)

If you don't have MySQL set up locally, reviews can be stored in `ms/backend/reviews.json` in development (enabled by default).
To force-enable/disable it:

- `FILE_REVIEWS_FALLBACK=1` (enable)
- `FILE_REVIEWS_FALLBACK=0` (disable)

### 4) Admin panel usage

Open the admin panel via the server route:

- `/admin`

Do not open `admin.html` via `file://` in production.

### 5) Offer settings fallback

The website offer settings can fall back to a local file **only in development**.
In production it's disabled unless you explicitly set:

- `FILE_SITE_SETTINGS_FALLBACK=1`
