Flask backend setup (recommended)

1) Install dependencies
```bash
pip install -r requirements.txt
pip install waitress
```

2) Configure environment variables (PowerShell example)
```powershell
$env:DB_HOST="127.0.0.1"
$env:DB_USER="root"
$env:DB_PASSWORD="your_password"
$env:DB_NAME="ms_construction"
$env:DB_PORT="3306"

$env:ADMIN_USERNAME="your_admin_user"
$env:ADMIN_PASSWORD="your_strong_admin_password"
$env:FLASK_SECRET_KEY="your_long_random_secret"

# Production safety options
$env:APP_ENV="production"
$env:SESSION_COOKIE_SECURE="1"   # use only with HTTPS
$env:MAX_UPLOAD_BYTES="5242880"  # 5MB
```

3) Local development run
```bash
python app.py
```

4) Production run (without Flask debug server)
```bash
waitress-serve --host=0.0.0.0 --port=5000 app:app
```

5) Important
- Put app behind HTTPS reverse proxy (Nginx/Apache/IIS).
- Keep `SESSION_COOKIE_SECURE=1` in production.
- Do not use default admin credentials in production.

---

Optional Node.js Reviews API (not required)

This repo also includes `backend/reviews-api/reviews-api.js` as a standalone reviews-only API.
If you run it, you must install its Node dependencies:

```bash
cd ms/backend/reviews-api
npm install
npm run start
```

It listens on `PORT` (default `4000`) and reads MySQL settings from `DB_HOST/DB_USER/DB_PASSWORD/DB_NAME`.
