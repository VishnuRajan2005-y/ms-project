import os
import json
import re
import secrets
import threading
from datetime import datetime, timezone
from contextlib import contextmanager
from functools import wraps
from urllib.parse import unquote, urlparse
from uuid import uuid4

import pymysql
from flask import Flask, jsonify, make_response, request, send_from_directory, session
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
FRONTEND_DIR = os.path.join(PROJECT_DIR, "frontend")
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}
VALID_PROJECT_CATEGORIES = {"Residential", "Commercial", "Interior", "Renovation"}
PHONE_PATTERN = re.compile(r"^[0-9+\-\s]{7,20}$")
DB_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")
PROMO_CODE_PATTERN = re.compile(r"^[A-Z0-9-]{4,32}$")
PROMO_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
QUOTE_ID_PATTERN = re.compile(r"^MSQ-[0-9]{8}-[A-Z0-9]{2,6}-[A-Z0-9]{4,10}$")

app = Flask(__name__, static_folder=None)


def _load_dotenv_if_present():
    # Minimal .env loader (avoids extra dependencies). Values in the real
    # environment always win.
    for candidate in (os.path.join(BASE_DIR, ".env"), os.path.join(os.path.dirname(BASE_DIR), ".env")):
        if not os.path.isfile(candidate):
            continue

        try:
            with open(candidate, "r", encoding="utf-8") as handle:
                for raw_line in handle:
                    line = raw_line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    key = key.strip()
                    if not key or key in os.environ:
                        continue
                    value = value.strip().strip("'").strip('"')
                    os.environ[key] = value
        except OSError:
            # If .env cannot be read, don't block startup; DB connection will fail
            # with a clearer message later.
            pass


def _getenv_any(names, default=None):
    for name in names:
        value = os.getenv(name)
        if value is None:
            continue
        value = str(value).strip()
        if value != "":
            return value
    return default


def _getenv_int(name: str, default: int) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    text = str(raw_value).strip()
    if text == "":
        return default
    try:
        return int(text)
    except ValueError:
        return default


def _env_flag(name: str, default: bool) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    text = str(raw_value).strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    return default


def _db_config_from_url(url_text: str):
    parsed = urlparse(url_text)
    if parsed.scheme not in {"mysql", "mysql+pymysql"}:
        raise ValueError("Only mysql:// URLs are supported")

    user = unquote(parsed.username or "")
    password = unquote(parsed.password or "")
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 3306
    database = (parsed.path or "/").lstrip("/") or "ms_construction"

    return {
        "host": host,
        "user": user or "root",
        "password": password,
        "database": database,
        "port": int(port),
        "cursorclass": pymysql.cursors.DictCursor,
        "autocommit": False,
        "charset": "utf8mb4",
        "connect_timeout": _getenv_int("DB_CONNECT_TIMEOUT", 5),
        "read_timeout": _getenv_int("DB_READ_TIMEOUT", 10),
        "write_timeout": _getenv_int("DB_WRITE_TIMEOUT", 10),
    }


# Load ms/backend/.env early (values from the real environment always win).
# This is helpful when running with APP_ENV=production locally while still
# keeping secrets out of source control.
if _env_flag("LOAD_DOTENV", True):
    _load_dotenv_if_present()

APP_ENV = os.getenv("APP_ENV", "development").strip().lower()

app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY", "change-this-secret-in-production")
app.config["MAX_CONTENT_LENGTH"] = int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")

if APP_ENV == "production":
    if app.config["SECRET_KEY"] == "change-this-secret-in-production":
        raise RuntimeError("Set FLASK_SECRET_KEY in production.")
    if ADMIN_USERNAME == "admin" and ADMIN_PASSWORD == "admin123":
        raise RuntimeError("Set ADMIN_USERNAME and ADMIN_PASSWORD in production.")
    if not app.config["SESSION_COOKIE_SECURE"]:
        raise RuntimeError("Set SESSION_COOKIE_SECURE=1 in production (HTTPS required).")


_SCHEMA_READY = False
_SCHEMA_LOCK = threading.Lock()
SITE_SETTINGS_FILE = os.path.join(BASE_DIR, "site_settings.json")
REVIEWS_FILE = os.path.join(BASE_DIR, "reviews.json")
_REVIEWS_FILE_LOCK = threading.Lock()
ALLOW_FILE_SITE_SETTINGS_FALLBACK = os.getenv(
    "FILE_SITE_SETTINGS_FALLBACK",
    "0" if APP_ENV == "production" else "1",
) == "1"
ALLOW_FILE_REVIEWS_FALLBACK = os.getenv(
    "FILE_REVIEWS_FALLBACK",
    "0" if APP_ENV == "production" else "1",
) == "1"


def _read_json_file(path: str, default):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default
    except (OSError, json.JSONDecodeError):
        return default


def _write_json_file_atomic(path: str, payload) -> None:
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def _load_reviews_from_file() -> list[dict]:
    data = _read_json_file(REVIEWS_FILE, default={"reviews": []})
    reviews = data.get("reviews") if isinstance(data, dict) else []
    if not isinstance(reviews, list):
        return []
    normalized = []
    for item in reviews:
        if not isinstance(item, dict):
            continue
        normalized.append(item)
    return normalized


def _save_review_to_file(review: dict) -> int:
    with _REVIEWS_FILE_LOCK:
        reviews = _load_reviews_from_file()
        last_id = 0
        for item in reviews:
            try:
                last_id = max(last_id, int(item.get("id") or 0))
            except (TypeError, ValueError):
                continue
        review_id = last_id + 1
        review["id"] = review_id
        reviews.insert(0, review)
        _write_json_file_atomic(REVIEWS_FILE, {"reviews": reviews[:200]})
    return review_id


def _delete_review_from_file(review_id: int) -> bool:
    with _REVIEWS_FILE_LOCK:
        reviews = _load_reviews_from_file()
        kept = [item for item in reviews if int(item.get("id") or 0) != int(review_id)]
        if len(kept) == len(reviews):
            return False
        _write_json_file_atomic(REVIEWS_FILE, {"reviews": kept[:200]})
    return True


def _remove_imported_reviews_from_file(imported_ids: set[int]) -> None:
    if not imported_ids:
        return
    with _REVIEWS_FILE_LOCK:
        reviews = _load_reviews_from_file()
        kept = []
        for item in reviews:
            try:
                rid = int(item.get("id") or 0)
            except (TypeError, ValueError):
                rid = 0
            if rid and rid in imported_ids:
                continue
            kept.append(item)
        _write_json_file_atomic(REVIEWS_FILE, {"reviews": kept[:200]})


def import_file_reviews_to_db(*, delete_after: bool = False, limit: int | None = None) -> dict:
    reviews = _load_reviews_from_file()
    if limit is not None:
        reviews = reviews[: max(0, int(limit))]

    imported = 0
    skipped = 0
    imported_ids: set[int] = set()

    ensure_schema_ready()
    with get_connection() as connection:
        ensure_review_tables(connection)
        with connection.cursor() as cursor:
            for item in reversed(reviews):
                if not isinstance(item, dict):
                    skipped += 1
                    continue

                name = (item.get("name") or "").strip()
                phone = (item.get("phone") or "").strip()
                place_name = (item.get("place_name") or "").strip()
                location = (item.get("location") or "").strip()
                review_text = (item.get("review_text") or "").strip()
                try:
                    rating = int(item.get("rating", 0))
                except (TypeError, ValueError):
                    rating = 0

                if not all([name, phone, place_name, location, review_text]) or rating < 1 or rating > 5:
                    skipped += 1
                    continue

                created_at_dt = None
                try:
                    created_at_dt = parse_iso_datetime(item.get("created_at"))
                except Exception:
                    created_at_dt = None
                if created_at_dt is not None:
                    created_at_dt = created_at_dt.replace(tzinfo=None)

                cursor.execute(
                    """
                    INSERT INTO reviewers (name, phone)
                    VALUES (%s, %s)
                    ON DUPLICATE KEY UPDATE
                        id = LAST_INSERT_ID(id),
                        name = VALUES(name)
                    """,
                    (name, phone),
                )
                reviewer_id = cursor.lastrowid

                cursor.execute(
                    """
                    INSERT INTO reviewer_places (reviewer_id, place_name, location)
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        id = LAST_INSERT_ID(id)
                    """,
                    (reviewer_id, place_name, location),
                )
                reviewer_place_id = cursor.lastrowid

                if created_at_dt is not None:
                    cursor.execute(
                        """
                        SELECT id FROM reviews
                        WHERE reviewer_place_id = %s
                          AND rating = %s
                          AND review_text = %s
                          AND created_at = %s
                        LIMIT 1
                        """,
                        (reviewer_place_id, rating, review_text, created_at_dt),
                    )
                    if cursor.fetchone():
                        skipped += 1
                        continue
                    cursor.execute(
                        """
                        INSERT INTO reviews (reviewer_id, reviewer_place_id, rating, review_text, created_at)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (reviewer_id, reviewer_place_id, rating, review_text, created_at_dt),
                    )
                else:
                    cursor.execute(
                        """
                        SELECT id FROM reviews
                        WHERE reviewer_place_id = %s
                          AND rating = %s
                          AND review_text = %s
                        LIMIT 1
                        """,
                        (reviewer_place_id, rating, review_text),
                    )
                    if cursor.fetchone():
                        skipped += 1
                        continue
                    cursor.execute(
                        """
                        INSERT INTO reviews (reviewer_id, reviewer_place_id, rating, review_text)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (reviewer_id, reviewer_place_id, rating, review_text),
                    )

                imported += 1
                try:
                    imported_ids.add(int(item.get("id") or 0))
                except (TypeError, ValueError):
                    pass

        connection.commit()

    if delete_after:
        _remove_imported_reviews_from_file(imported_ids)

    return {"imported": imported, "skipped": skipped}


def _apply_dev_cors(response):
    if APP_ENV == "production":
        return response

    origin = request.headers.get("Origin")
    if origin != "null":
        return response

    response.headers["Access-Control-Allow-Origin"] = "null"
    response.headers["Vary"] = "Origin"
    response.headers["Access-Control-Allow-Methods"] = "GET,POST,PUT,DELETE,OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


@app.before_request
def _handle_dev_preflight():
    if request.method != "OPTIONS":
        return None
    if APP_ENV == "production":
        return None

    origin = request.headers.get("Origin")
    if origin != "null":
        return None

    return _apply_dev_cors(make_response("", 204))


@app.after_request
def _after_request(response):
    response = _apply_dev_cors(response)

    # Lightweight security/perf headers suitable for static sites + JSON APIs.
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")

    if APP_ENV == "production":
        path = (request.path or "").lower()
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        else:
            static_exts = (".css", ".js", ".png", ".jpg", ".jpeg", ".webp", ".svg", ".ico")
            if path.endswith(static_exts) or path.startswith(("/images/", "/logo/", "/uploads/")):
                response.headers.setdefault("Cache-Control", "public, max-age=3600")
            else:
                response.headers.setdefault("Cache-Control", "no-store")

    return response


def get_db_config():
    url_text = _getenv_any(["DATABASE_URL", "DB_URL", "MYSQL_URL", "JAWSDB_URL", "CLEARDB_DATABASE_URL"])
    if url_text:
        return _db_config_from_url(url_text)

    host = _getenv_any(["DB_HOST", "MYSQL_HOST", "MARIADB_HOST"], default="127.0.0.1")
    user = _getenv_any(["DB_USER", "MYSQL_USER", "MARIADB_USER"], default="root")
    password = _getenv_any(
        ["DB_PASSWORD", "MYSQL_PASSWORD", "MYSQL_ROOT_PASSWORD", "MARIADB_PASSWORD", "MARIADB_ROOT_PASSWORD"],
        default="",
    )
    database = _getenv_any(["DB_NAME", "MYSQL_DATABASE", "MARIADB_DATABASE"], default="ms_construction")
    port = int(_getenv_any(["DB_PORT", "MYSQL_PORT", "MARIADB_PORT"], default="3306"))

    return {
        "host": host,
        "user": user,
        "password": password,
        "database": database,
        "port": port,
        "cursorclass": pymysql.cursors.DictCursor,
        "autocommit": False,
        "charset": "utf8mb4",
        "connect_timeout": _getenv_int("DB_CONNECT_TIMEOUT", 5),
        "read_timeout": _getenv_int("DB_READ_TIMEOUT", 10),
        "write_timeout": _getenv_int("DB_WRITE_TIMEOUT", 10),
    }


def _create_database_if_missing(config: dict) -> None:
    database = (config.get("database") or "").strip()
    if not database:
        return
    if not DB_NAME_PATTERN.match(database):
        raise RuntimeError("Invalid DB_NAME. Use only letters, numbers, and underscore.")

    bootstrap_config = dict(config)
    bootstrap_config.pop("database", None)
    bootstrap_config["autocommit"] = True

    connection = pymysql.connect(**bootstrap_config)
    try:
        with connection.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{database}` DEFAULT CHARACTER SET utf8mb4")
    finally:
        connection.close()


@contextmanager
def get_connection():
    config = get_db_config()
    try:
        connection = pymysql.connect(**config)
    except pymysql.err.OperationalError as exc:
        # Improve the common "using password: NO" failure mode with actionable guidance.
        if exc.args and exc.args[0] == 1045:
            password_set = bool(config.get("password"))
            raise RuntimeError(
                "MySQL authentication failed. Set DB_USER/DB_PASSWORD (or MYSQL_USER/MYSQL_PASSWORD / MYSQL_ROOT_PASSWORD). "
                "You can also create ms/backend/.env with these values (or set LOAD_DOTENV=1 to load it). "
                f"Current config: user={config.get('user')}, host={config.get('host')}, db={config.get('database')}, password_set={password_set}."
            ) from exc
        if exc.args and exc.args[0] == 1049:
            # Database doesn't exist yet. Try creating it, then reconnect.
            try:
                _create_database_if_missing(config)
                connection = pymysql.connect(**config)
            except Exception as create_exc:
                raise RuntimeError(
                    "MySQL database not found. Create it (import db_construction.sql) or set DB_NAME to an existing database. "
                    f"Current DB_NAME={config.get('database')}, host={config.get('host')}, user={config.get('user')}."
                ) from create_exc

            try:
                yield connection
            finally:
                connection.close()
            return
        raise
    try:
        yield connection
    finally:
        connection.close()


def is_allowed_file(filename):
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in ALLOWED_EXTENSIONS


def is_valid_image_upload(file_storage):
    filename = secure_filename(file_storage.filename or "")
    if not filename or not is_allowed_file(filename):
        return False

    if (file_storage.mimetype or "").lower() not in ALLOWED_MIME_TYPES:
        return False

    header_bytes = file_storage.stream.read(512)
    file_storage.stream.seek(0)
    return detect_image_type(header_bytes) in {"jpeg", "png", "webp"}


def detect_image_type(header_bytes: bytes) -> str | None:
    if not header_bytes:
        return None

    # JPEG files start with 0xFFD8FF (SOI + marker).
    if header_bytes.startswith(b"\xFF\xD8\xFF"):
        return "jpeg"

    # PNG signature is fixed 8 bytes.
    if header_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"

    # WebP uses a RIFF container: "RIFF" + 4-byte size + "WEBP".
    if len(header_bytes) >= 12 and header_bytes[0:4] == b"RIFF" and header_bytes[8:12] == b"WEBP":
        return "webp"

    return None


def require_admin(handler):
    @wraps(handler)
    def wrapper(*args, **kwargs):
        if not session.get("is_admin"):
            return jsonify({"error": "Unauthorized"}), 401
        return handler(*args, **kwargs)

    return wrapper


@app.errorhandler(RequestEntityTooLarge)
def handle_file_too_large(_error):
    return jsonify({"error": "File too large. Max upload size is 5MB."}), 413


@app.post("/api/admin/login")
def admin_login():
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""

    if username != ADMIN_USERNAME or password != ADMIN_PASSWORD:
        return jsonify({"error": "Invalid credentials"}), 401

    session["is_admin"] = True
    session["admin_user"] = username
    return jsonify({"message": "Logged in", "user": username}), 200


@app.post("/api/admin/logout")
def admin_logout():
    session.clear()
    return jsonify({"message": "Logged out"}), 200


@app.get("/api/admin/me")
def admin_me():
    if not session.get("is_admin"):
        return jsonify({"authenticated": False}), 401
    return jsonify({"authenticated": True, "user": session.get("admin_user", "admin")}), 200


def ensure_site_settings_table(connection):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS site_settings (
                setting_key VARCHAR(100) PRIMARY KEY,
                setting_value VARCHAR(255) NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            )
            """
        )


def get_site_setting(connection, setting_key):
    ensure_site_settings_table(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT setting_value FROM site_settings WHERE setting_key = %s",
            (setting_key,),
        )
        row = cursor.fetchone()
    if not row:
        return None
    return row.get("setting_value")


def set_site_setting(connection, setting_key, setting_value):
    ensure_site_settings_table(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO site_settings (setting_key, setting_value)
            VALUES (%s, %s)
            ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
            """,
            (setting_key, setting_value),
        )


def delete_site_setting(connection, setting_key):
    ensure_site_settings_table(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM site_settings WHERE setting_key = %s",
            (setting_key,),
        )


def _load_site_settings_file():
    try:
        with open(SITE_SETTINGS_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle) or {}
        if isinstance(data, dict):
            return data
        return {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError):
        return {}


def _write_site_settings_file(settings: dict):
    os.makedirs(os.path.dirname(SITE_SETTINGS_FILE), exist_ok=True)
    tmp_path = f"{SITE_SETTINGS_FILE}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as handle:
        json.dump(settings, handle, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(tmp_path, SITE_SETTINGS_FILE)


def get_file_site_setting(setting_key):
    settings = _load_site_settings_file()
    value = settings.get(setting_key)
    return value if value is not None else None


def set_file_site_setting(setting_key, setting_value):
    settings = _load_site_settings_file()
    settings[setting_key] = setting_value
    _write_site_settings_file(settings)


def delete_file_site_setting(setting_key):
    settings = _load_site_settings_file()
    if setting_key in settings:
        del settings[setting_key]
        _write_site_settings_file(settings)


def parse_iso_datetime(value):
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def ensure_review_tables(connection):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS reviewers (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                name VARCHAR(120) NOT NULL,
                phone VARCHAR(20) NOT NULL,
                created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                UNIQUE KEY phone (phone)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS reviewer_places (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                reviewer_id BIGINT UNSIGNED NOT NULL,
                place_name VARCHAR(150) NOT NULL,
                location VARCHAR(150) NOT NULL,
                created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                UNIQUE KEY uq_reviewer_place (reviewer_id, place_name, location),
                CONSTRAINT fk_place_reviewer FOREIGN KEY (reviewer_id) REFERENCES reviewers (id) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS reviews (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                reviewer_id BIGINT UNSIGNED NOT NULL,
                reviewer_place_id BIGINT UNSIGNED NOT NULL,
                rating TINYINT UNSIGNED NOT NULL,
                review_text TEXT NOT NULL,
                created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                KEY fk_review_reviewer (reviewer_id),
                KEY fk_review_place (reviewer_place_id),
                CONSTRAINT fk_review_place FOREIGN KEY (reviewer_place_id) REFERENCES reviewer_places (id) ON DELETE CASCADE,
                CONSTRAINT fk_review_reviewer FOREIGN KEY (reviewer_id) REFERENCES reviewers (id) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )


def ensure_projects_table(connection):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                project_name VARCHAR(150) NOT NULL,
                location VARCHAR(150) NOT NULL,
                category VARCHAR(50) NOT NULL,
                photo_url VARCHAR(255) NOT NULL,
                created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                KEY idx_created_at (created_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )


def ensure_consultations_table(connection):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS consultations (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                name VARCHAR(120) NOT NULL,
                email VARCHAR(200) NULL,
                project_work VARCHAR(150) NULL,
                place_name VARCHAR(150) NOT NULL,
                phone VARCHAR(20) NOT NULL,
                budget BIGINT UNSIGNED NULL,
                created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                KEY idx_created_at (created_at),
                KEY idx_phone (phone)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )
        # Backfill-friendly schema evolution: older installs may already have the
        # table. Quote IDs make leads easy to reference in WhatsApp/phone calls.
        try:
            cursor.execute("ALTER TABLE consultations ADD COLUMN quote_id VARCHAR(32) NULL")
        except Exception:
            pass
        try:
            cursor.execute("CREATE UNIQUE INDEX uq_consultations_quote_id ON consultations (quote_id)")
        except Exception:
            pass
        try:
            cursor.execute("ALTER TABLE consultations ADD COLUMN sqft INT UNSIGNED NULL")
        except Exception:
            pass
        try:
            cursor.execute("ALTER TABLE consultations ADD COLUMN ip_address VARCHAR(45) NULL")
        except Exception:
            pass
        try:
            cursor.execute("ALTER TABLE consultations ADD COLUMN user_agent VARCHAR(255) NULL")
        except Exception:
            pass
        try:
            cursor.execute("CREATE INDEX idx_consultations_ip_created ON consultations (ip_address, created_at)")
        except Exception:
            pass


def _place_code(place_name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "", str(place_name or "").upper())
    cleaned = cleaned[:6]
    return cleaned if len(cleaned) >= 2 else "LOC"


def generate_quote_id(*, place_name: str = "") -> str:
    date_part = datetime.now(timezone.utc).strftime("%Y%m%d")
    token = "".join(secrets.choice(PROMO_ALPHABET) for _ in range(6))
    code = _place_code(place_name)
    return f"MSQ-{date_part}-{code}-{token}"


def generate_promo_code(*, prefix: str = "MS", length: int = 7) -> str:
    safe_prefix = re.sub(r"[^A-Za-z0-9]", "", str(prefix or "").upper()).strip()
    if not safe_prefix:
        safe_prefix = "MS"

    safe_length = int(length)
    if safe_length < 4:
        safe_length = 4
    if safe_length > 20:
        safe_length = 20

    token = "".join(secrets.choice(PROMO_ALPHABET) for _ in range(safe_length))
    return f"{safe_prefix}-{token}"


def ensure_promotions_table(connection):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS promotions (
                id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
                code VARCHAR(32) NOT NULL,
                title VARCHAR(120) NULL,
                message VARCHAR(255) NULL,
                active TINYINT(1) NOT NULL DEFAULT 1,
                max_uses INT UNSIGNED NULL,
                uses INT UNSIGNED NOT NULL DEFAULT 0,
                expires_at TIMESTAMP NULL,
                created_at TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                UNIQUE KEY uq_promo_code (code),
                KEY idx_active_expires (active, expires_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """
        )


def create_unique_promotion(
    connection,
    *,
    title: str | None = None,
    message: str | None = None,
    expires_at: datetime | None = None,
    max_uses: int | None = None,
    prefix: str = "MS",
) -> dict:
    ensure_promotions_table(connection)

    safe_title = (title or "").strip() or None
    safe_message = (message or "").strip() or None
    safe_expires = None
    if expires_at is not None:
        safe_expires = expires_at.astimezone(timezone.utc).replace(tzinfo=None)

    safe_max_uses = None
    if max_uses is not None:
        try:
            safe_max_uses = int(max_uses)
        except (TypeError, ValueError):
            safe_max_uses = None
        if safe_max_uses is not None and safe_max_uses <= 0:
            safe_max_uses = None

    attempt = 0
    while attempt < 25:
        attempt += 1
        code = generate_promo_code(prefix=prefix, length=7)

        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO promotions (code, title, message, active, max_uses, expires_at)
                    VALUES (%s, %s, %s, 1, %s, %s)
                    """,
                    (code, safe_title, safe_message, safe_max_uses, safe_expires),
                )
            return {"code": code, "title": safe_title, "message": safe_message}
        except pymysql.err.IntegrityError as exc:
            # Duplicate code collision: retry.
            if exc.args and exc.args[0] == 1062:
                continue
            raise

    raise RuntimeError("Could not generate a unique promo code. Please try again.")


def ensure_schema_ready():
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return

    with _SCHEMA_LOCK:
        if _SCHEMA_READY:
            return

        with get_connection() as connection:
            ensure_site_settings_table(connection)
            ensure_projects_table(connection)
            ensure_review_tables(connection)
            ensure_consultations_table(connection)
            ensure_promotions_table(connection)
            connection.commit()

        _SCHEMA_READY = True


@app.get("/api/reviews")
def get_reviews():
    try:
        ensure_schema_ready()
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        r.id,
                        rv.name,
                        rv.phone,
                        rp.place_name,
                        rp.location,
                        r.rating,
                        r.review_text,
                        r.created_at
                    FROM reviews r
                    JOIN reviewers rv ON rv.id = r.reviewer_id
                    JOIN reviewer_places rp ON rp.id = r.reviewer_place_id
                    ORDER BY r.created_at DESC
                    LIMIT 30
                    """
                )
                rows = cursor.fetchall()
        return jsonify({"reviews": rows}), 200
    except Exception as exc:
        if ALLOW_FILE_REVIEWS_FALLBACK:
            reviews = _load_reviews_from_file()
            return jsonify({"reviews": reviews[:30], "storage": "file"}), 200
        return jsonify({"error": f"Failed to fetch reviews: {exc}"}), 500


@app.post("/api/reviews")
def create_review():
    payload = request.get_json(silent=True) or {}

    name = (payload.get("name") or "").strip()
    phone = (payload.get("phone") or "").strip()
    place_name = (payload.get("place_name") or "").strip()
    location = (payload.get("location") or "").strip()
    review_text = (payload.get("review_text") or "").strip()
    consent = bool(payload.get("consent"))

    try:
        rating = int(payload.get("rating", 0))
    except (TypeError, ValueError):
        rating = 0

    if not all([name, phone, place_name, location, review_text]) or rating < 1 or rating > 5 or not consent:
        return jsonify({"error": "Invalid payload"}), 400
    if (
        len(name) > 120
        or len(phone) > 20
        or len(place_name) > 150
        or len(location) > 150
        or len(review_text) > 2000
        or not PHONE_PATTERN.match(phone)
    ):
        return jsonify({"error": "Invalid field format/length"}), 400

    connection = None
    try:
        ensure_schema_ready()
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO reviewers (name, phone)
                    VALUES (%s, %s)
                    ON DUPLICATE KEY UPDATE
                        id = LAST_INSERT_ID(id),
                        name = VALUES(name)
                    """,
                    (name, phone),
                )
                reviewer_id = cursor.lastrowid

                cursor.execute(
                    """
                    INSERT INTO reviewer_places (reviewer_id, place_name, location)
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        id = LAST_INSERT_ID(id)
                    """,
                    (reviewer_id, place_name, location),
                )
                reviewer_place_id = cursor.lastrowid

                cursor.execute(
                    """
                    INSERT INTO reviews (reviewer_id, reviewer_place_id, rating, review_text)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (reviewer_id, reviewer_place_id, rating, review_text),
                )
                review_id = cursor.lastrowid

            connection.commit()
        return jsonify({"id": review_id, "message": "Review saved"}), 201
    except Exception as exc:
        if ALLOW_FILE_REVIEWS_FALLBACK:
            created_at = datetime.now(timezone.utc).isoformat()
            review_id = _save_review_to_file(
                {
                    "name": name,
                    "phone": phone,
                    "place_name": place_name,
                    "location": location,
                    "rating": rating,
                    "review_text": review_text,
                    "created_at": created_at,
                }
            )
            payload = {"id": review_id, "message": "Review saved", "storage": "file"}
            if APP_ENV != "production":
                payload["db_error"] = str(exc)
            return jsonify(payload), 201
        try:
            if connection:
                connection.rollback()
        except Exception:
            pass
        return jsonify({"error": f"Failed to save review: {exc}"}), 500


@app.get("/api/admin/reviews")
@require_admin
def get_admin_reviews():
    try:
        ensure_schema_ready()
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        r.id,
                        rv.name,
                        rv.phone,
                        rp.place_name,
                        rp.location,
                        r.rating,
                        r.review_text,
                        r.created_at
                    FROM reviews r
                    JOIN reviewers rv ON rv.id = r.reviewer_id
                    JOIN reviewer_places rp ON rp.id = r.reviewer_place_id
                    ORDER BY r.created_at DESC
                    LIMIT 200
                    """
                )
                rows = cursor.fetchall()
        return jsonify({"reviews": rows}), 200
    except Exception as exc:
        if ALLOW_FILE_REVIEWS_FALLBACK:
            reviews = _load_reviews_from_file()
            return jsonify({"reviews": reviews[:200], "storage": "file"}), 200
        return jsonify({"error": f"Failed to fetch admin reviews: {exc}"}), 500


@app.delete("/api/admin/reviews/<int:review_id>")
@require_admin
def delete_admin_review(review_id):
    connection = None
    try:
        ensure_schema_ready()
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM reviews WHERE id = %s", (review_id,))
                if cursor.rowcount == 0:
                    return jsonify({"error": "Review not found"}), 404
            connection.commit()
        return jsonify({"message": "Review deleted"}), 200
    except Exception as exc:
        if ALLOW_FILE_REVIEWS_FALLBACK:
            if not _delete_review_from_file(review_id):
                return jsonify({"error": "Review not found"}), 404
            return jsonify({"message": "Review deleted", "storage": "file"}), 200
        try:
            if connection:
                connection.rollback()
        except Exception:
            pass
        return jsonify({"error": f"Failed to delete review: {exc}"}), 500


@app.post("/api/admin/reviews/import-file")
@require_admin
def import_admin_reviews_from_file():
    payload = request.get_json(silent=True) or {}
    delete_after = bool(payload.get("delete_after"))
    limit = payload.get("limit")
    try:
        limit_value = int(limit) if limit is not None else None
    except (TypeError, ValueError):
        limit_value = None

    result = import_file_reviews_to_db(delete_after=delete_after, limit=limit_value)
    return jsonify({"message": "Import completed", **result}), 200


@app.get("/api/stats/projects-completed")
def get_projects_completed_override():
    try:
        ensure_schema_ready()
        with get_connection() as connection:
            ensure_site_settings_table(connection)
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT setting_value FROM site_settings WHERE setting_key = %s",
                    ("projects_completed_override",),
                )
                row = cursor.fetchone()

        value = None
        if row and row.get("setting_value") is not None:
            try:
                value = int(row["setting_value"])
            except (TypeError, ValueError):
                value = None
        return jsonify({"value": value}), 200
    except Exception as exc:
        return jsonify({"error": f"Failed to fetch project count setting: {exc}"}), 500


@app.get("/api/site-content")
def get_site_content():
    default_offer_text = "Limited Projects Accepted Monthly - Book Your Slot Now!"
    try:
        storage = "db"
        try:
            ensure_schema_ready()
            with get_connection() as connection:
                offer_text = get_site_setting(connection, "site_offer_text") or default_offer_text
                offer_expires_at = get_site_setting(connection, "site_offer_expires_at")

                expiry_dt = None
                if offer_expires_at:
                    try:
                        expiry_dt = parse_iso_datetime(offer_expires_at)
                    except ValueError:
                        expiry_dt = None
                        delete_site_setting(connection, "site_offer_expires_at")
                        connection.commit()

                if expiry_dt and expiry_dt <= datetime.now(timezone.utc):
                    delete_site_setting(connection, "site_offer_text")
                    delete_site_setting(connection, "site_offer_expires_at")
                    connection.commit()
                    offer_text = default_offer_text
                    offer_expires_at = None
                else:
                    offer_expires_at = expiry_dt.isoformat().replace("+00:00", "Z") if expiry_dt else None
        except RuntimeError:
            if not ALLOW_FILE_SITE_SETTINGS_FALLBACK:
                raise
            storage = "file"
            offer_text = get_file_site_setting("site_offer_text") or default_offer_text
            offer_expires_at = get_file_site_setting("site_offer_expires_at")

            expiry_dt = None
            if offer_expires_at:
                try:
                    expiry_dt = parse_iso_datetime(offer_expires_at)
                except ValueError:
                    expiry_dt = None
                    delete_file_site_setting("site_offer_expires_at")

            if expiry_dt and expiry_dt <= datetime.now(timezone.utc):
                delete_file_site_setting("site_offer_text")
                delete_file_site_setting("site_offer_expires_at")
                offer_text = default_offer_text
                offer_expires_at = None
            else:
                offer_expires_at = expiry_dt.isoformat().replace("+00:00", "Z") if expiry_dt else None

        return jsonify({
            "offer_text": offer_text,
            "offer_expires_at": offer_expires_at,
            "offer_active": bool(offer_text and offer_text != default_offer_text),
            "storage": storage,
        }), 200
    except Exception as exc:
        return jsonify({"error": f"Failed to fetch site content: {exc}"}), 500


@app.put("/api/site-content")
@require_admin
def update_site_content():
    payload = request.get_json(silent=True) or {}
    offer_text = (payload.get("offer_text") or "").strip()
    raw_offer_expires_at = payload.get("offer_expires_at")

    if not offer_text:
        offer_text = "Limited Projects Accepted Monthly - Book Your Slot Now!"

    if len(offer_text) > 160:
        return jsonify({"error": "Offer text must be 160 characters or fewer"}), 400

    try:
        offer_expires_at = parse_iso_datetime(raw_offer_expires_at)
    except ValueError:
        return jsonify({"error": "Invalid offer expiry date/time"}), 400

    if offer_expires_at and offer_expires_at <= datetime.now(timezone.utc):
        return jsonify({"error": "Offer expiry must be in the future"}), 400

    connection = None
    try:
        storage = "db"
        try:
            ensure_schema_ready()
            with get_connection() as connection:
                set_site_setting(connection, "site_offer_text", offer_text)
                if offer_expires_at:
                    set_site_setting(
                        connection,
                        "site_offer_expires_at",
                        offer_expires_at.isoformat().replace("+00:00", "Z"),
                    )
                else:
                    delete_site_setting(connection, "site_offer_expires_at")
                connection.commit()
        except RuntimeError:
            if not ALLOW_FILE_SITE_SETTINGS_FALLBACK:
                raise
            storage = "file"
            set_file_site_setting("site_offer_text", offer_text)
            if offer_expires_at:
                set_file_site_setting("site_offer_expires_at", offer_expires_at.isoformat().replace("+00:00", "Z"))
            else:
                delete_file_site_setting("site_offer_expires_at")
        return jsonify({
            "message": "Site content updated",
            "offer_text": offer_text,
            "offer_expires_at": offer_expires_at.isoformat().replace("+00:00", "Z") if offer_expires_at else None,
            "storage": storage,
        }), 200
    except Exception as exc:
        try:
            if connection:
                connection.rollback()
        except Exception:
            pass
        return jsonify({"error": f"Failed to update site content: {exc}"}), 500


def _parse_optional_int(value):
    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@app.get("/api/pricing")
def get_pricing():
    default_min = 0
    default_max = 0
    default_updated_at = None

    try:
        storage = "db"
        try:
            with get_connection() as connection:
                ensure_site_settings_table(connection)
                min_text = get_site_setting(connection, "rate_per_sqft_min")
                max_text = get_site_setting(connection, "rate_per_sqft_max")
                updated_at = get_site_setting(connection, "rate_per_sqft_updated_at")
        except RuntimeError:
            if not ALLOW_FILE_SITE_SETTINGS_FALLBACK:
                raise
            storage = "file"
            min_text = get_file_site_setting("rate_per_sqft_min")
            max_text = get_file_site_setting("rate_per_sqft_max")
            updated_at = get_file_site_setting("rate_per_sqft_updated_at")

        min_rate = _parse_optional_int(min_text)
        max_rate = _parse_optional_int(max_text)
        if min_rate is None:
            min_rate = default_min
        if max_rate is None:
            max_rate = default_max
        updated_at = (updated_at or "").strip() or default_updated_at

        return (
            jsonify(
                {
                    "rate_per_sqft_min": min_rate,
                    "rate_per_sqft_max": max_rate,
                    "updated_at": updated_at,
                    "storage": storage,
                }
            ),
            200,
        )
    except Exception as exc:
        return jsonify({"error": f"Failed to fetch pricing: {exc}"}), 500


@app.put("/api/pricing")
@require_admin
def update_pricing():
    payload = request.get_json(silent=True) or {}
    min_rate = _parse_optional_int(payload.get("rate_per_sqft_min"))
    max_rate = _parse_optional_int(payload.get("rate_per_sqft_max"))
    updated_at = (payload.get("updated_at") or "").strip() or None

    if min_rate is None and max_rate is None:
        # Clear pricing.
        connection = None
        try:
            storage = "db"
            try:
                with get_connection() as connection:
                    ensure_site_settings_table(connection)
                    delete_site_setting(connection, "rate_per_sqft_min")
                    delete_site_setting(connection, "rate_per_sqft_max")
                    delete_site_setting(connection, "rate_per_sqft_updated_at")
                    connection.commit()
            except RuntimeError:
                if not ALLOW_FILE_SITE_SETTINGS_FALLBACK:
                    raise
                storage = "file"
                delete_file_site_setting("rate_per_sqft_min")
                delete_file_site_setting("rate_per_sqft_max")
                delete_file_site_setting("rate_per_sqft_updated_at")

            return jsonify({"message": "Pricing cleared", "storage": storage}), 200
        except Exception as exc:
            try:
                if connection:
                    connection.rollback()
            except Exception:
                pass
            return jsonify({"error": f"Failed to clear pricing: {exc}"}), 500

    if min_rate is None or max_rate is None:
        return jsonify({"error": "Both rate_per_sqft_min and rate_per_sqft_max are required"}), 400
    if min_rate < 0 or max_rate < 0:
        return jsonify({"error": "Rates cannot be negative"}), 400
    if max_rate < min_rate:
        return jsonify({"error": "Max rate must be >= min rate"}), 400

    if updated_at is None:
        updated_at = datetime.now(timezone.utc).date().isoformat()

    connection = None
    try:
        storage = "db"
        try:
            with get_connection() as connection:
                ensure_site_settings_table(connection)
                set_site_setting(connection, "rate_per_sqft_min", str(min_rate))
                set_site_setting(connection, "rate_per_sqft_max", str(max_rate))
                set_site_setting(connection, "rate_per_sqft_updated_at", updated_at)
                connection.commit()
        except RuntimeError:
            if not ALLOW_FILE_SITE_SETTINGS_FALLBACK:
                raise
            storage = "file"
            set_file_site_setting("rate_per_sqft_min", str(min_rate))
            set_file_site_setting("rate_per_sqft_max", str(max_rate))
            set_file_site_setting("rate_per_sqft_updated_at", updated_at)

        return (
            jsonify(
                {
                    "message": "Pricing updated",
                    "rate_per_sqft_min": min_rate,
                    "rate_per_sqft_max": max_rate,
                    "updated_at": updated_at,
                    "storage": storage,
                }
            ),
            200,
        )
    except Exception as exc:
        try:
            if connection:
                connection.rollback()
        except Exception:
            pass
        return jsonify({"error": f"Failed to update pricing: {exc}"}), 500


def _load_rate_per_sqft() -> tuple[int, int, str | None]:
    storage = "db"
    min_text = None
    max_text = None
    updated_at = None
    try:
        with get_connection() as connection:
            ensure_site_settings_table(connection)
            min_text = get_site_setting(connection, "rate_per_sqft_min")
            max_text = get_site_setting(connection, "rate_per_sqft_max")
            updated_at = get_site_setting(connection, "rate_per_sqft_updated_at")
    except RuntimeError:
        if not ALLOW_FILE_SITE_SETTINGS_FALLBACK:
            raise
        storage = "file"
        min_text = get_file_site_setting("rate_per_sqft_min")
        max_text = get_file_site_setting("rate_per_sqft_max")
        updated_at = get_file_site_setting("rate_per_sqft_updated_at")

    min_rate = _parse_optional_int(min_text) or 0
    max_rate = _parse_optional_int(max_text) or 0
    updated_at = (updated_at or "").strip() or None
    return min_rate, max_rate, updated_at


@app.get("/api/estimate")
def estimate_cost():
    raw_sqft = request.args.get("sqft")
    sqft = _parse_optional_int(raw_sqft)
    if sqft is None:
        return jsonify({"error": "Provide sqft as a number"}), 400
    if sqft < 100 or sqft > 20000:
        return jsonify({"error": "sqft must be between 100 and 20000"}), 400

    try:
        min_rate, max_rate, updated_at = _load_rate_per_sqft()
        if min_rate <= 0 or max_rate <= 0:
            return jsonify({"error": "Pricing not configured. Set ₹/sq ft in Admin → Pricing first."}), 400
        if max_rate < min_rate:
            return jsonify({"error": "Pricing invalid (max < min). Fix it in Admin → Pricing."}), 400

        return (
            jsonify(
                {
                    "sqft": sqft,
                    "rate_per_sqft_min": min_rate,
                    "rate_per_sqft_max": max_rate,
                    "updated_at": updated_at,
                    "estimated_cost_min": int(min_rate) * int(sqft),
                    "estimated_cost_max": int(max_rate) * int(sqft),
                    "currency": "INR",
                }
            ),
            200,
        )
    except Exception as exc:
        return jsonify({"error": f"Failed to estimate: {exc}"}), 500


def _row_promo_to_public(row: dict) -> dict:
    expires_at = row.get("expires_at")
    if expires_at:
        try:
            expires_at = expires_at.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
        except Exception:
            expires_at = None
    return {
        "code": row.get("code"),
        "title": row.get("title"),
        "message": row.get("message"),
        "active": bool(int(row.get("active") or 0)),
        "max_uses": row.get("max_uses"),
        "uses": row.get("uses"),
        "expires_at": expires_at,
        "created_at": (
            row.get("created_at").replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
            if row.get("created_at")
            else None
        ),
    }


@app.get("/api/promotions/<string:code>")
def get_promotion(code: str):
    safe_code = (code or "").strip().upper()
    if not PROMO_CODE_PATTERN.match(safe_code):
        return jsonify({"error": "Invalid promotion code"}), 400

    try:
        ensure_schema_ready()
        with get_connection() as connection:
            ensure_promotions_table(connection)
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, code, title, message, active, max_uses, uses, expires_at, created_at
                    FROM promotions
                    WHERE code = %s
                    LIMIT 1
                    """,
                    (safe_code,),
                )
                row = cursor.fetchone()

        if not row:
            return jsonify({"error": "Not found"}), 404

        if not bool(int(row.get("active") or 0)):
            return jsonify({"error": "Not found"}), 404

        expires_at = row.get("expires_at")
        if expires_at and expires_at.replace(tzinfo=timezone.utc) <= datetime.now(timezone.utc):
            return jsonify({"error": "Promotion expired"}), 404

        max_uses = row.get("max_uses")
        uses = int(row.get("uses") or 0)
        if max_uses is not None and uses >= int(max_uses):
            return jsonify({"error": "Promotion limit reached"}), 404

        payload = _row_promo_to_public(row)
        return jsonify({"promotion": payload}), 200
    except Exception as exc:
        return jsonify({"error": f"Failed to fetch promotion: {exc}"}), 500


@app.get("/api/admin/promotions")
@require_admin
def list_admin_promotions():
    try:
        ensure_schema_ready()
        with get_connection() as connection:
            ensure_promotions_table(connection)
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, code, title, message, active, max_uses, uses, expires_at, created_at
                    FROM promotions
                    ORDER BY created_at DESC
                    LIMIT 200
                    """
                )
                rows = cursor.fetchall()
        promos = [_row_promo_to_public(row) for row in (rows or [])]
        return jsonify({"promotions": promos}), 200
    except Exception as exc:
        return jsonify({"error": f"Failed to fetch promotions: {exc}"}), 500


@app.post("/api/admin/promotions")
@require_admin
def create_admin_promotion():
    payload = request.get_json(silent=True) or {}
    title = (payload.get("title") or "").strip() or None
    message = (payload.get("message") or "").strip() or None
    prefix = (payload.get("prefix") or "MS").strip() or "MS"
    max_uses = payload.get("max_uses")
    raw_expires_at = payload.get("expires_at")

    if title and len(title) > 120:
        return jsonify({"error": "Title too long (max 120 chars)"}), 400
    if message and len(message) > 255:
        return jsonify({"error": "Message too long (max 255 chars)"}), 400

    expires_at = None
    if raw_expires_at:
        try:
            expires_at = parse_iso_datetime(raw_expires_at)
        except Exception:
            return jsonify({"error": "Invalid expires_at. Use ISO format, e.g. 2026-05-01T00:00:00Z"}), 400

    safe_max_uses = None
    if max_uses is not None and max_uses != "":
        try:
            safe_max_uses = int(max_uses)
        except (TypeError, ValueError):
            return jsonify({"error": "max_uses must be a number"}), 400
        if safe_max_uses <= 0:
            return jsonify({"error": "max_uses must be > 0"}), 400
        if safe_max_uses > 1_000_000:
            return jsonify({"error": "max_uses too large"}), 400

    connection = None
    try:
        ensure_schema_ready()
        with get_connection() as connection:
            promo = create_unique_promotion(
                connection,
                title=title,
                message=message,
                expires_at=expires_at,
                max_uses=safe_max_uses,
                prefix=prefix,
            )
            connection.commit()

        code = promo["code"]
        base_url = (request.host_url or "").rstrip("/")
        share_path = f"/plans?promo={code}"
        return (
            jsonify(
                {
                    "message": "Promotion created",
                    "promotion": {**promo, "share_path": share_path, "share_url": f"{base_url}{share_path}"},
                }
            ),
            201,
        )
    except Exception as exc:
        try:
            if connection:
                connection.rollback()
        except Exception:
            pass
        return jsonify({"error": f"Failed to create promotion: {exc}"}), 500


@app.put("/api/admin/promotions/<string:code>")
@require_admin
def update_admin_promotion(code: str):
    safe_code = (code or "").strip().upper()
    if not PROMO_CODE_PATTERN.match(safe_code):
        return jsonify({"error": "Invalid promotion code"}), 400

    payload = request.get_json(silent=True) or {}
    active = payload.get("active")
    if active is None:
        return jsonify({"error": "Provide active=true/false"}), 400
    is_active = bool(active)

    connection = None
    try:
        ensure_schema_ready()
        with get_connection() as connection:
            ensure_promotions_table(connection)
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE promotions SET active = %s WHERE code = %s",
                    (1 if is_active else 0, safe_code),
                )
                if cursor.rowcount == 0:
                    return jsonify({"error": "Not found"}), 404
            connection.commit()
        return jsonify({"message": "Promotion updated", "code": safe_code, "active": is_active}), 200
    except Exception as exc:
        try:
            if connection:
                connection.rollback()
        except Exception:
            pass
        return jsonify({"error": f"Failed to update promotion: {exc}"}), 500


def _build_whatsapp_message(*, lead: dict) -> str:
    quote_id = (lead.get("quote_id") or "").strip()
    name = (lead.get("name") or "").strip()
    place_name = (lead.get("place_name") or "").strip()
    project_work = (lead.get("project_work") or "").strip()
    budget = lead.get("budget")
    sqft = lead.get("sqft")

    lines = [
        "Hi martstan construction,",
        "",
        "I submitted a consultation request.",
    ]
    if quote_id:
        lines.append(f"Quote ID: {quote_id}")
    if name:
        lines.append(f"Name: {name}")
    if place_name:
        lines.append(f"Place: {place_name}")
    if project_work:
        lines.append(f"Work: {project_work}")
    if sqft:
        lines.append(f"Sqft: {sqft}")
    if budget:
        lines.append(f"Budget: {budget}")
    lines.append("")
    lines.append("Please share next steps / site visit availability.")
    return "\n".join(lines).strip()


@app.get("/api/whatsapp/quote")
def whatsapp_quote():
    quote_id = (request.args.get("quote_id") or "").strip().upper()
    if not quote_id or not quote_id.startswith("MSQ-"):
        return jsonify({"error": "Provide quote_id"}), 400

    wa_number = _getenv_any(["WHATSAPP_NUMBER", "WA_NUMBER"], default="917994091191")
    wa_number = re.sub(r"[^0-9]", "", str(wa_number or ""))
    if not wa_number:
        wa_number = "917994091191"

    try:
        ensure_schema_ready()
        with get_connection() as connection:
            ensure_consultations_table(connection)
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT quote_id, name, place_name, project_work, budget, sqft
                    FROM consultations
                    WHERE quote_id = %s
                    LIMIT 1
                    """,
                    (quote_id,),
                )
                lead = cursor.fetchone()

        if not lead:
            return jsonify({"error": "Not found"}), 404

        message = _build_whatsapp_message(lead=lead)
        # wa.me uses URL encoded "text" query param.
        from urllib.parse import quote as urlquote

        wa_url = f"https://wa.me/{wa_number}?text={urlquote(message)}"
        return jsonify({"quote_id": quote_id, "message": message, "wa_url": wa_url}), 200
    except Exception as exc:
        return jsonify({"error": f"Failed to build WhatsApp message: {exc}"}), 500


@app.put("/api/stats/projects-completed")
@require_admin
def set_projects_completed_override():
    payload = request.get_json(silent=True) or {}
    raw_value = payload.get("value")

    if raw_value is None or raw_value == "":
        connection = None
        try:
            ensure_schema_ready()
            with get_connection() as connection:
                ensure_site_settings_table(connection)
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM site_settings WHERE setting_key = %s",
                        ("projects_completed_override",),
                    )
                connection.commit()
            return jsonify({"message": "Override cleared"}), 200
        except Exception as exc:
            try:
                if connection:
                    connection.rollback()
            except Exception:
                pass
            return jsonify({"error": f"Failed to clear override: {exc}"}), 500

    try:
        value = int(raw_value)
    except (TypeError, ValueError):
        return jsonify({"error": "Value must be an integer"}), 400

    if value < 0:
        return jsonify({"error": "Value cannot be negative"}), 400

    connection = None
    try:
        ensure_schema_ready()
        with get_connection() as connection:
            ensure_site_settings_table(connection)
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO site_settings (setting_key, setting_value)
                    VALUES (%s, %s)
                    ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
                    """,
                    ("projects_completed_override", str(value)),
                )
            connection.commit()
        return jsonify({"message": "Override updated", "value": value}), 200
    except Exception as exc:
        try:
            if connection:
                connection.rollback()
        except Exception:
            pass
        return jsonify({"error": f"Failed to update override: {exc}"}), 500


@app.get("/api/projects")
def get_projects():
    try:
        ensure_schema_ready()
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, project_name, location, category, photo_url, created_at
                    FROM projects
                    ORDER BY created_at DESC
                    LIMIT 100
                    """
                )
                rows = cursor.fetchall()
        return jsonify({"projects": rows}), 200
    except Exception as exc:
        return jsonify({"error": f"Failed to fetch projects: {exc}"}), 500


@app.post("/api/projects")
@require_admin
def create_project():
    project_name = (request.form.get("project_name") or "").strip()
    location = (request.form.get("location") or "").strip()
    category = (request.form.get("category") or "").strip()
    photo = request.files.get("photo")

    if not project_name or not location or not category or not photo:
        return jsonify({"error": "Missing fields"}), 400
    if len(project_name) > 150 or len(location) > 150:
        return jsonify({"error": "Project name/location too long"}), 400
    if category not in VALID_PROJECT_CATEGORIES:
        return jsonify({"error": "Invalid category"}), 400

    original_name = secure_filename(photo.filename or "")
    if not original_name or not is_valid_image_upload(photo):
        return jsonify({"error": "Invalid image file"}), 400

    ext = original_name.rsplit(".", 1)[1].lower()
    unique_name = f"{uuid4().hex}.{ext}"
    abs_path = os.path.join(UPLOAD_DIR, unique_name)
    rel_path = f"uploads/{unique_name}"

    connection = None
    try:
        ensure_schema_ready()
        photo.save(abs_path)
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO projects (project_name, location, category, photo_url)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (project_name, location, category, rel_path),
                )
                project_id = cursor.lastrowid
            connection.commit()
        return jsonify({"id": project_id, "message": "Project saved"}), 201
    except Exception as exc:
        try:
            if os.path.exists(abs_path):
                os.remove(abs_path)
        except Exception:
            pass
        try:
            if connection:
                connection.rollback()
        except Exception:
            pass
        return jsonify({"error": f"Failed to save project: {exc}"}), 500


@app.delete("/api/projects/<int:project_id>")
@require_admin
def delete_project(project_id):
    connection = None
    try:
        ensure_schema_ready()
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT photo_url FROM projects WHERE id = %s", (project_id,))
                row = cursor.fetchone()
                if not row:
                    return jsonify({"error": "Project not found"}), 404

                cursor.execute("DELETE FROM projects WHERE id = %s", (project_id,))
            connection.commit()

        photo_url = row.get("photo_url") or ""
        if photo_url.startswith("uploads/"):
            abs_path = os.path.join(BASE_DIR, photo_url)
            if os.path.exists(abs_path):
                os.remove(abs_path)
        return jsonify({"message": "Project deleted"}), 200
    except Exception as exc:
        try:
            if connection:
                connection.rollback()
        except Exception:
            pass
        return jsonify({"error": f"Failed to delete project: {exc}"}), 500


@app.post("/api/consultations")
def create_consultation():
    payload = request.get_json(silent=True) or {}

    name = (payload.get("name") or "").strip()
    email = (payload.get("email") or "").strip() or None
    project_work = (payload.get("project_work") or "").strip() or None
    place_name = (payload.get("place_name") or "").strip()
    phone = (payload.get("phone") or "").strip()
    raw_budget = payload.get("budget")
    raw_sqft = payload.get("sqft")

    sqft = None
    if raw_sqft is not None and raw_sqft != "":
        try:
            sqft = int(raw_sqft)
        except (TypeError, ValueError):
            return jsonify({"error": "Sqft must be a number"}), 400
        if sqft <= 0:
            return jsonify({"error": "Sqft must be greater than 0"}), 400
        if sqft > 20000:
            return jsonify({"error": "Sqft seems too large"}), 400

    budget = None
    if raw_budget is not None and raw_budget != "":
        try:
            budget = int(raw_budget)
        except (TypeError, ValueError):
            return jsonify({"error": "Budget must be a number"}), 400
        if budget < 0:
            return jsonify({"error": "Budget cannot be negative"}), 400

    if not name or not place_name or not phone:
        return jsonify({"error": "Missing required fields"}), 400
    if len(name) > 120 or len(place_name) > 150 or len(phone) > 20:
        return jsonify({"error": "Invalid field length"}), 400
    if not PHONE_PATTERN.match(phone):
        return jsonify({"error": "Invalid phone format"}), 400
    if email and len(email) > 200:
        return jsonify({"error": "Email too long"}), 400
    if project_work and len(project_work) > 150:
        return jsonify({"error": "Project work too long"}), 400

    ip_address = (request.headers.get("X-Forwarded-For") or request.remote_addr or "").split(",")[0].strip()[:45] or None
    user_agent = (request.headers.get("User-Agent") or "").strip()[:255] or None

    connection = None
    try:
        ensure_schema_ready()
        with get_connection() as connection:
            ensure_consultations_table(connection)
            # Anti-spam / dedupe:
            # - If the same phone submitted recently, return the most recent Quote ID instead of creating duplicates.
            # - If a single IP floods leads, return 429.
            with connection.cursor() as cursor:
                if ip_address:
                    try:
                        cursor.execute(
                            """
                            SELECT COUNT(*) AS c
                            FROM consultations
                            WHERE ip_address = %s
                              AND created_at >= (NOW() - INTERVAL 15 MINUTE)
                            """,
                            (ip_address,),
                        )
                        row = cursor.fetchone() or {}
                        if int(row.get("c") or 0) >= 5:
                            return jsonify({"error": "Too many requests. Please try again after some time."}), 429
                    except Exception as exc:
                        # If schema couldn't be altered (no ip_address column), skip IP rate-limit.
                        if "unknown column" not in str(exc).lower():
                            raise

                recent = None
                try:
                    cursor.execute(
                        """
                        SELECT id, quote_id, created_at
                        FROM consultations
                        WHERE phone = %s
                          AND created_at >= (NOW() - INTERVAL 10 MINUTE)
                        ORDER BY created_at DESC
                        LIMIT 1
                        """,
                        (phone,),
                    )
                    recent = cursor.fetchone()
                except Exception as exc:
                    if "unknown column" not in str(exc).lower():
                        raise
                    # Fallback if quote_id column is missing.
                    cursor.execute(
                        """
                        SELECT id, created_at
                        FROM consultations
                        WHERE phone = %s
                          AND created_at >= (NOW() - INTERVAL 10 MINUTE)
                        ORDER BY created_at DESC
                        LIMIT 1
                        """,
                        (phone,),
                    )
                    recent = cursor.fetchone()

                if recent:
                    return (
                        jsonify(
                            {
                                "id": recent.get("id"),
                                "quote_id": recent.get("quote_id"),
                                "message": "Already received recently",
                                "duplicate": True,
                            }
                        ),
                        200,
                    )

            attempt = 0
            lead_id = None
            quote_id = None
            while attempt < 12:
                attempt += 1
                quote_id = generate_quote_id(place_name=place_name)
                try:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            INSERT INTO consultations (quote_id, name, email, project_work, place_name, phone, budget, sqft, ip_address, user_agent)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (quote_id, name, email, project_work, place_name, phone, budget, sqft, ip_address, user_agent),
                        )
                        lead_id = cursor.lastrowid
                    break
                except pymysql.err.IntegrityError as exc:
                    # Very unlikely collision: retry.
                    if exc.args and exc.args[0] == 1062:
                        continue
                    raise
                except Exception as exc:
                    # Backwards-compat fallback: if the DB user can't ALTER the table,
                    # insert without quote_id instead of failing the lead.
                    if "quote_id" in str(exc).lower() and "unknown column" in str(exc).lower():
                        with connection.cursor() as cursor:
                            cursor.execute(
                                """
                                INSERT INTO consultations (name, email, project_work, place_name, phone, budget)
                                VALUES (%s, %s, %s, %s, %s, %s)
                                """,
                                (name, email, project_work, place_name, phone, budget),
                            )
                            lead_id = cursor.lastrowid
                        quote_id = None
                        break
                    raise

            connection.commit()
        return jsonify({"id": lead_id, "quote_id": quote_id, "message": "Consultation received"}), 201
    except Exception as exc:
        try:
            if connection:
                connection.rollback()
        except Exception:
            pass
        return jsonify({"error": f"Failed to save consultation: {exc}"}), 500


@app.get("/api/admin/consultations")
@require_admin
def get_consultations_admin():
    try:
        ensure_schema_ready()
        with get_connection() as connection:
            ensure_consultations_table(connection)
            with connection.cursor() as cursor:
                try:
                    cursor.execute(
                        """
                        SELECT id, quote_id, name, email, project_work, place_name, phone, budget, sqft, created_at
                        FROM consultations
                        ORDER BY created_at DESC
                        LIMIT 500
                        """
                    )
                    rows = cursor.fetchall()
                except Exception as exc:
                    if "unknown column" not in str(exc).lower():
                        raise
                    cursor.execute(
                        """
                        SELECT id, name, email, project_work, place_name, phone, budget, created_at
                        FROM consultations
                        ORDER BY created_at DESC
                        LIMIT 500
                        """
                    )
                    rows = cursor.fetchall()
        return jsonify({"consultations": rows}), 200
    except Exception as exc:
        return jsonify({"error": f"Failed to fetch consultations: {exc}"}), 500


@app.get("/")
def home():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.get("/admin")
def admin():
    return send_from_directory(FRONTEND_DIR, "admin.html")


@app.get("/contact")
def contact():
    return send_from_directory(FRONTEND_DIR, "contact.html")


@app.get("/projects")
def projects():
    return send_from_directory(FRONTEND_DIR, "projects.html")

@app.get("/plans")
def plans():
    return send_from_directory(FRONTEND_DIR, "plans.html")


@app.get("/<path:path>")
def static_files(path):
    safe_path = (path or "").lstrip("/").replace("\\", "/")
    if ".." in safe_path or safe_path.startswith("."):
        return jsonify({"error": "Not found"}), 404

    allowed_frontend_prefixes = ("images/", "logo/")
    allowed_backend_prefixes = ("uploads/",)
    allowed_files = {
        "index.html",
        "projects.html",
        "plans.html",
        "contact.html",
        "admin.html",
        "styles.css",
        "script.js",
        "favicon.ico",
        "robots.txt",
        "sitemap.xml",
    }

    if safe_path in allowed_files or safe_path.startswith(allowed_frontend_prefixes):
        return send_from_directory(FRONTEND_DIR, safe_path)

    if safe_path.startswith(allowed_backend_prefixes):
        return send_from_directory(BASE_DIR, safe_path)

    return jsonify({"error": "Not found"}), 404


if __name__ == "__main__":
    host = os.getenv("FLASK_HOST", "127.0.0.1" if APP_ENV != "production" else "0.0.0.0")
    port = int(os.getenv("PORT", os.getenv("FLASK_PORT", "5000")))
    debug = os.getenv("FLASK_DEBUG", "1" if APP_ENV != "production" else "0") == "1"

    if debug:
        app.run(host=host, port=port, debug=True)
    else:
        from waitress import serve

        serve(app, host=host, port=port)
