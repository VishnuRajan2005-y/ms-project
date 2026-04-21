import os
import sys

import pymysql


def load_env(path: str) -> dict[str, str]:
    env: dict[str, str] = {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip().strip("'").strip('"')
    except FileNotFoundError:
        return {}
    return env


def main() -> int:
    env = load_env(os.path.join(os.path.dirname(__file__), ".env"))
    host = env.get("DB_HOST", "127.0.0.1")
    port = int(env.get("DB_PORT", "3306") or "3306")
    user = env.get("DB_USER", "root")
    password = env.get("DB_PASSWORD", "")
    database = env.get("DB_NAME", "ms_construction")

    password_set = bool(password)
    print(f"Testing MySQL connection host={host} port={port} user={user} db={database} password_set={password_set}")

    try:
        connection = pymysql.connect(
            host=host,
            port=port,
            user=user,
            password=password,
            database=database,
            connect_timeout=5,
        )
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        connection.close()
        print("DB CONNECT OK")
        return 0
    except pymysql.err.OperationalError as exc:
        if exc.args and exc.args[0] == 1049:
            print("Database missing; trying to create it...")
            bootstrap = pymysql.connect(
                host=host,
                port=port,
                user=user,
                password=password,
                connect_timeout=5,
                autocommit=True,
            )
            try:
                with bootstrap.cursor() as cursor:
                    cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{database}` DEFAULT CHARACTER SET utf8mb4")
            finally:
                bootstrap.close()

            try:
                connection = pymysql.connect(
                    host=host,
                    port=port,
                    user=user,
                    password=password,
                    database=database,
                    connect_timeout=5,
                )
                with connection.cursor() as cursor:
                    cursor.execute("SELECT 1")
                    cursor.fetchone()
                connection.close()
                print("DB CONNECT OK (after creating database)")
                return 0
            except Exception as exc2:
                args2 = getattr(exc2, "args", None)
                print(f"DB CONNECT FAILED (after create): {type(exc2).__name__} {args2}")
                return 2

        args = getattr(exc, "args", None)
        print(f"DB CONNECT FAILED: {type(exc).__name__} {args}")
        return 2
    except Exception as exc:
        args = getattr(exc, "args", None)
        print(f"DB CONNECT FAILED: {type(exc).__name__} {args}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
