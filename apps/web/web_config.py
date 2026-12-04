"""Runtime configuration for the supported local-host web topology."""

from os import getenv
from pathlib import Path

from prettynb._internal.routes import validate_prefix

WEB_ROOT = Path(__file__).resolve().parent
DEFAULT_SETTINGS_PATH = WEB_ROOT / "web-settings.json"


def data_root() -> Path:
    """Return the persistent state directory configured before process start."""
    configured = getenv("PRETTYNB_DATA_DIR", str(WEB_ROOT / "data"))
    return Path(configured).expanduser().resolve()


DATA_ROOT = data_root()
PAGES_PATH = (DATA_ROOT / "pages").resolve()
IMAGES_PATH = (DATA_ROOT / "images").resolve()
SETTINGS_PATH = (DATA_ROOT / "web-settings.json").resolve()
DATABASE_URL = getenv(
    "PRETTYNB_DATABASE_URL",
    f"sqlite://{(DATA_ROOT / 'db.sqlite3').resolve()}",
)


def url_prefix():
    return validate_prefix(getenv("PRETTYNB_URL_PREFIX", ""))


def allowed_hosts() -> list[str]:
    """Parse the explicit Host allowlist used by TrustedHostMiddleware."""
    raw = getenv(
        "PRETTYNB_ALLOWED_HOSTS",
        "127.0.0.1,localhost,testserver",
    )
    hosts = [host.strip() for host in raw.split(",") if host.strip()]
    if not hosts or "*" in hosts:
        raise RuntimeError("PRETTYNB_ALLOWED_HOSTS must contain explicit host names")
    if any("://" in host or "/" in host or "\\" in host for host in hosts):
        raise RuntimeError("PRETTYNB_ALLOWED_HOSTS contains an invalid host name")
    return hosts


def web_framework(value=None):
    """Select the supported native runtime before application construction."""
    selected = getenv('PRETTYNB_WEB_FRAMEWORK', 'expose-api') if value is None else value
    if selected != 'expose-api':
        raise RuntimeError('PRETTYNB_WEB_FRAMEWORK must be expose-api.')
    return selected


def asset_mode():
    return getenv("PRETTYNB_ASSET_MODE", "auto")


def code_highlight():
    value = getenv("PRETTYNB_CODE_HIGHLIGHT", "on")
    if value not in {"on", "off"}:
        raise RuntimeError("PRETTYNB_CODE_HIGHLIGHT must be on or off.")
    return value == "on"
