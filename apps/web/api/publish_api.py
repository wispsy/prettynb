
from expose_api import HTTPException, UploadFile
from prettynb_web.native_requests import ApplicationRequest as Request
import asyncio
import datetime
import hashlib
from pathlib import Path

from dataclasses import asdict, dataclass, field
from typing import Annotated

from enforce_type import Length
from prettynb_web.web_config import IMAGES_PATH, PAGES_PATH

from .atomic_io import atomic_write_bytes
from .notebooks import publication_store, image_directory
from prettynb._internal.routes import validate_route
from .catalog import RouteConflict, _write_blob_bytes
from .catalog import publication_body as publication_body
from .catalog import LEGACY_PAGE_PREFIX as LEGACY_PAGE_PREFIX, LEGACY_PAGE_SUFFIX as LEGACY_PAGE_SUFFIX


PUB_PATH = PAGES_PATH
MAX_PUBLICATION_CHARS = 2_000_000

IMG_PATH = IMAGES_PATH
ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
IMAGE_SIGNATURES = {
    ".png": lambda content: content.startswith(b"\x89PNG\r\n\x1a\n"),
    ".jpg": lambda content: content.startswith(b"\xff\xd8\xff"),
    ".jpeg": lambda content: content.startswith(b"\xff\xd8\xff"),
    ".gif": lambda content: content.startswith((b"GIF87a", b"GIF89a")),
    ".webp": lambda content: (
        len(content) >= 12 and content.startswith(b"RIFF") and content[8:12] == b"WEBP"
    ),
}

@dataclass(frozen=True, slots=True)
class Publishment:
    name: Annotated[str, Length(max=499)]
    content: Annotated[str, Length(max=MAX_PUBLICATION_CHARS)]


@dataclass(frozen=True, slots=True, kw_only=True)
class RouteClaim:
    name: Annotated[str, Length(max=499)]
    aliases: Annotated[list[str], Length(max=100)] = field(default_factory=list)
    previous_name: Annotated[str, Length(max=499)] | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class PublicationInput(RouteClaim):
    content: Annotated[str, Length(max=MAX_PUBLICATION_CHARS)]
    title: Annotated[str, Length(max=500)] | None = None


def publication_path(name: str) -> Path:
    """build path to publishment, ensuring validity of slug-name"""
    try:
        validate_route("/" + name, allow_namespace=True)
    except ValueError as error:
        raise HTTPException(400, "Invalid publication name.") from error

    target = (PUB_PATH / f"{name}.html").resolve()

    if not target.is_relative_to(PUB_PATH):
        raise HTTPException(400, "Invalid publication path.")

    return target


async def add_publishment(name: str, content: str, *, store, **metadata) -> Publishment:
    """Store owner-authored HTML as data, never as executable Jinja source."""
    publication_path(name)
    try:
        await store.publish(name, content, **metadata)
    except RouteConflict as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error

    pub = Publishment(
        name=name,
        content=content,
    )

    return pub


async def publishment_post(pub_submittal: PublicationInput, request: Request):
    """Store a publication."""
    n = pub_submittal.name
    c = pub_submittal.content

    return await add_publishment(n, c, store=await publication_store(request), title=pub_submittal.title, aliases=pub_submittal.aliases, previous_name=pub_submittal.previous_name)


async def routes_preview(request: Request, claims: list[RouteClaim]):
    return await (await publication_store(request)).preview_routes([asdict(claim) for claim in claims])


def image_path(filename: str | None, directory=None) -> Path:
    directory = IMG_PATH if directory is None else directory
    """ensures valid filename and file type of images"""
    if not filename:
        raise HTTPException(400, "Missing filename.")

    supplied = Path(filename)

    if supplied.name != filename:
        raise HTTPException(400, "Invalid filename.")

    if supplied.suffix.lower() not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(400, "Unsupported image type.")

    if (directory / supplied.name).is_symlink():
        raise HTTPException(400, "Images must be regular files.")
    target = (directory / supplied.name).resolve()

    if target.parent != directory:
        raise HTTPException(400, "Invalid image path.")

    return target


async def image_post(request: Request, file: UploadFile):
    """Validate and atomically store a bounded image upload."""
    target, content = await read_image_upload(file, directory=await image_directory(request))
    await store_image(request, target, content)
    return {"filename": file.filename}


async def store_image(request, target, content, *, expected=None):
    from .publishing_api import image_digest, image_etag
    from .publishing_sessions import image_object

    store = await publication_store(request)
    digest = hashlib.sha256(content).hexdigest()
    async with store.lock:
        rows = await store.database.fetch_all(
            "SELECT digest FROM prettynb_published_images WHERE notebook_id=? AND name=?",
            [store.notebook_id, target.name])
        if expected is not None:
            current = rows[0]["digest"] if rows else (
                await asyncio.to_thread(image_digest, target) if target.exists() else None)
            etag = image_etag(current) if current is not None else None
            if (expected == "*" and etag is not None) or (expected != "*" and expected != etag):
                raise HTTPException(412, "Image changed; refresh the inventory before retrying.")
        if rows:
            path = image_object(store, target.name, digest)
            await asyncio.to_thread(_write_blob_bytes, path.parent, content, path.suffix)
            await store.database.execute(
                "UPDATE prettynb_published_images SET digest=?, modified=? WHERE notebook_id=? AND name=?",
                [digest, datetime.datetime.now(datetime.UTC).isoformat(), store.notebook_id, target.name])
        else:
            await atomic_write_bytes(target, content)
    return digest


async def read_image_upload(file, *, directory=None):
    target = image_path(file.filename, directory)
    content = await file.read(MAX_IMAGE_BYTES + 1)
    await file.close()

    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(413, "Image exceeds the 10 MiB limit.")

    suffix = target.suffix.lower()
    if not IMAGE_SIGNATURES[suffix](content):
        raise HTTPException(400, "File content does not match its image type.")

    return target, content


async def publishments_get(request: Request) -> list:
    """Publishments Get"""
    return await (await publication_store(request)).inventory()


async def images_get(request: Request) -> list:
    """Images Get"""
    directory = await image_directory(request)
    img_names = sorted(directory.iterdir(), key=lambda path: path.name) if directory.exists() else []
    img_data = []
    for i in img_names:
        if i.is_file() and i.suffix.lower() in ALLOWED_IMAGE_EXTENSIONS:
            mod_date = datetime.datetime.fromtimestamp(
                i.stat().st_mtime,
                tz=datetime.UTC,
            )
            img_data.append({"img_name": i.name, "mod_date": mod_date})

    from .publishing_sessions import image_records

    store = await publication_store(request)
    indexed = {row["img_name"]: row for row in img_data}
    for row in await image_records(store.database, store.notebook_id):
        indexed[row["name"]] = {"img_name": row["name"], "mod_date": datetime.datetime.fromisoformat(row["modified"])}
    return [indexed[name] for name in sorted(indexed)]


async def publishment_delete(pub_name: str, request: Request):
    """Publishment Delete"""
    supplied = Path(pub_name)

    if supplied.suffix != ".html":
        raise HTTPException(400, "Invalid publication filename.")

    name = pub_name[:-5]
    publication_path(name)

    try:
        if not await (await publication_store(request)).delete(name):
            raise HTTPException(404, "Publication not found.")
    except RouteConflict as error:
        raise HTTPException(409, str(error)) from error

    return {"pub_name": pub_name}
