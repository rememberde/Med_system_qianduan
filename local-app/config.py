import os


def load_dotenv(path=None):
    """Load KEY=VALUE pairs from .env into os.environ (does not override existing)."""
    env_path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.isfile(env_path):
        return
    try:
        for encoding in ("utf-8-sig", "gbk"):
            try:
                with open(env_path, "r", encoding=encoding) as handle:
                    rows = handle.readlines()
                break
            except UnicodeDecodeError:
                rows = []
        for raw in rows:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip("'").strip('"')
            if key and key not in os.environ:
                os.environ[key] = value
    except OSError:
        pass


load_dotenv()


class BaseConfig(object):
    # 数据库的配置（兼容 DB_USER / DB_NAME 与 DB_USERNAME / DB_DBNAME）
    DIALCT = os.environ.get("DB_DIALCT", "mysql")
    DRITVER = os.environ.get("DB_DRIVER", "pymysql")
    HOST = os.environ.get("DB_HOST", "127.0.0.1")
    PORT = os.environ.get("DB_PORT", "3306")
    USERNAME = (
        os.environ.get("DB_USERNAME")
        or os.environ.get("DB_USER")
        or "root"
    )
    PASSWORD = (
        os.environ.get("DB_PASSWORD")
        or os.environ.get("MYSQL_ROOT_PASSWORD")
        or ""
    )
    DBNAME = (
        os.environ.get("DB_DBNAME")
        or os.environ.get("DB_NAME")
        or "cell"
    )

    SECRET_KEY = os.environ.get("SECRET_KEY") or os.environ.get("FLASK_SECRET_KEY") or ""

    SQLALCHEMY_DATABASE_URI = (
        f"{DIALCT}+{DRITVER}://{USERNAME}:{PASSWORD}@{HOST}:{PORT}/{DBNAME}?charset=utf8"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
