"""Runtime configuration for the supported local-host web topology."""

from pathlib import Path

from decouple import config
from prettynb._internal.routes import validate_prefix

WEB_ROOT = Path(__file__).resolve().parent
DEFAULT_SETTINGS_PATH = WEB_ROOT / "web-settings.json"


def data_root() -> Path:
    """Return the persistent state directory configured before process start."""
    configured = config("PRETTYNB_DATA_DIR", default=str(WEB_ROOT / "data"))
    return Path(configured).expanduser().resolve()


DATA_ROOT = data_root()
PAGES_PATH = (DATA_ROOT / "pages").resolve()
IMAGES_PATH = (DATA_ROOT / "images").resolve()
SETTINGS_PATH = (DATA_ROOT / "web-settings.json").resolve()
DATABASE_URL = config(
    "PRETTYNB_DATABASE_URL",
    default=f"sqlite://{(DATA_ROOT / 'db.sqlite3').resolve()}",
)


def url_prefix():
    return validate_prefix(config("PRETTYNB_URL_PREFIX", default=""))


def allowed_hosts() -> list[str]:
    """Parse the explicit Host allowlist used by TrustedHostMiddleware."""
    raw = config(
        "PRETTYNB_ALLOWED_HOSTS",
        default="127.0.0.1,localhost,testserver",
    )
    hosts = [host.strip() for host in raw.split(",") if host.strip()]
    if not hosts or "*" in hosts:
        raise RuntimeError("PRETTYNB_ALLOWED_HOSTS must contain explicit host names")
    if any("://" in host or "/" in host or "\\" in host for host in hosts):
        raise RuntimeError("PRETTYNB_ALLOWED_HOSTS contains an invalid host name")
    return hosts


def web_framework(value=None):
    """Select the supported native runtime before application construction."""
    selected = config('PRETTYNB_WEB_FRAMEWORK', default='expose-api') if value is None else value
    if selected != 'expose-api':
        raise RuntimeError('PRETTYNB_WEB_FRAMEWORK must be expose-api.')
    return selected


def asset_mode():
    return config("PRETTYNB_ASSET_MODE", default="auto")


def code_highlight():
    value = config("PRETTYNB_CODE_HIGHLIGHT", default="on")
    if value not in {"on", "off"}:
        raise RuntimeError("PRETTYNB_CODE_HIGHLIGHT must be on or off.")
    return value == "on"
