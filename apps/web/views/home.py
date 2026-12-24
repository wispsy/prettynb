"""Public pages, theme preference, and fixed routes."""

from expose_api import HTTPException, RedirectResponse
from prettynb_web.native_requests import ApplicationRequest as Request
from prettynb_web.web_templates import Templates

from prettynb.appearance import FONTS, THEME_FAMILIES, appearance_tokens, validate_appearance
from typing import Literal
from urllib.parse import urlsplit

from prettynb_web.api.layout_api import get_layout_content
from prettynb_web.api.publish_api import publication_path
from prettynb_web.api.public_navigation import snapshot_navigation
from prettynb._internal.routes import RESERVED
from prettynb._internal.icons import render_icon, replace_legacy_icons
from prettynb_web.api.site_api import favicon_url, read_favicon

templates = Templates()


async def get_template_content(request: Request, *, page_title: str | None = None) -> dict:
    prefix = request.scope.get("root_path", "")
    content = await get_layout_content(prefix)
    cookie_value = request.cookies.get("darkmode")
    if cookie_value in {"True", "False"}:
        content["darkmode"] = cookie_value == "True"
    appearance = dict(content["APPEARANCE"])
    # Cookies are untrusted and must never become filenames or arbitrary CSS.
    for key in ("palette", "density", "accent", "radius"):
        value = request.cookies.get("appearance_" + key)
        if value is None:
            continue
        if key == "radius":
            if not value.isascii() or not value.isdecimal() or len(value) > 2:
                continue
            value = int(value)
        elif key == "accent" and value == "default":
            value = None
        try:
            appearance = validate_appearance({**appearance, key: value})
        except ValueError:
            continue
    content["APPEARANCE"] = appearance
    mode = request.cookies.get("appearance_mode")
    if mode not in {"light", "dark", "system"}:
        mode = appearance["mode"] or ("dark" if content["darkmode"] else "light")
    content["appearance_mode"] = mode
    if mode != "system":
        content["darkmode"] = mode == "dark"
    font = request.cookies.get("appearance_font")
    content["appearance_font"] = font if font in FONTS else appearance["font"]
    content["appearance_tokens"] = appearance_tokens(appearance)
    content["request"] = request
    content["icon"] = render_icon
    content["highlight_code"] = request.app.state.code_highlight
    for field in ("NAV_BRAND", "FOOTER"):
        content[field] = replace_legacy_icons(content[field])
    content["assets"] = request.app.state.assets.layout_assets(content, request)
    content["root_path"] = prefix
    content["page_title"] = page_title
    favicon = await read_favicon(request)
    content["favicon_url"] = favicon_url(request, favicon) if favicon is not None else None
    return content


async def contact(request: Request):
    content = await get_template_content(request, page_title="Contact")
    content["form_sent"] = request.query_params.get("sent") == "1"
    return templates.TemplateResponse(request, "home/contact.html", content)


async def home(request: Request):
    content = await get_template_content(request)
    navigation = await snapshot_navigation(request)
    content["notebook_index"] = navigation.directory()
    return templates.TemplateResponse(request, "home/home.html", content)


async def set_theme(
    request: Request,
    darkmode: Literal["darkmode", "lightmode"] = None,
    return_to: str = "/",
):
    parsed = urlsplit(return_to)
    invalid = (
        not parsed.path.startswith("/")
        or parsed.path.startswith("//")
        or parsed.scheme
        or parsed.netloc
        or "\\" in return_to
        or any(ord(character) < 32 for character in return_to)
    )
    if invalid:
        raise HTTPException(status=400, detail="Invalid return path")
    prefix = request.scope.get("root_path", "")
    if prefix:
        if return_to == "/":
            return_to = prefix + "/"
        elif not parsed.path.startswith(prefix + "/"):
            raise HTTPException(400, "Invalid return path")
    response = RedirectResponse(url=return_to, status=303)
    response.set_cookie(
        "darkmode",
        str(darkmode == "darkmode"),
        httponly=True,
        max_age=31_536_000,
        samesite="lax",
        path=prefix + "/",
    )
    response.set_cookie("appearance_mode", "dark" if darkmode == "darkmode" else "light",
                        httponly=True, max_age=31_536_000, samesite="lax", path=prefix + "/")
    return response


async def set_appearance(
    request: Request,
    font: Literal["sans", "serif", "mono"] = None,
    mode: Literal["light", "dark", "system"] | None = None,
    theme: Literal["forest", "paper", "dark", "midnight"] | None = None,
    density: Literal["comfortable", "compact"] | None = None,
    accent: str | None = None,
    radius: int | None = None,
    return_to: str = "/",
):
    if theme is None and mode is None:
        raise HTTPException(422, "Choose a theme or mode.")
    if theme is not None:
        mode = THEME_FAMILIES[theme]
    overrides = {key: value for key, value in
                 (("palette", theme), ("density", density), ("radius", radius)) if value is not None}
    if accent is not None:
        overrides["accent"] = None if accent == "default" else accent
    try:
        validate_appearance(overrides)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    response = await set_theme(request, "darkmode" if mode == "dark" else "lightmode", return_to)
    prefix = request.scope.get("root_path", "")
    for name, value in (("appearance_mode", mode), ("appearance_font", font)):
        response.set_cookie(name, value, httponly=True, max_age=31_536_000, samesite="lax", path=prefix + "/")
    for key, value in overrides.items():
        response.set_cookie("appearance_" + key, "default" if value is None else str(value),
                            httponly=True, max_age=31_536_000, samesite="lax", path=prefix + "/")
    return response


async def appearance_preferences(request: Request):
    content = await get_template_content(request, page_title="Appearance preferences")
    palette = content["APPEARANCE"]["palette"]
    content["preference_theme"] = palette if palette in THEME_FAMILIES else (
        "dark" if content["darkmode"] else "paper")
    content["theme_families"] = THEME_FAMILIES
    content["preference_saved"] = request.query_params.get("saved") == "1"
    return templates.TemplateResponse(request, "home/appearance.html", content)


async def favicon(request: Request):
    content = await read_favicon(request)
    if content is None:
        raise HTTPException(status=404, detail="Favicon not found")
    return RedirectResponse(favicon_url(request, content), status=307,
                            headers={"Cache-Control": "no-store"})


async def content(request: Request, content: str, related: bool = True):
    if content.split("/", 1)[0] in RESERVED - {"n"}:
        raise HTTPException(404, "Not Found")
    template_content = await get_template_content(request)
    try:
        if b"%" in request.scope.get("raw_path", b"").split(b"?", 1)[0]:
            raise HTTPException(404, "Invalid encoded path")
        publication_path(content)
        store = request.app.state.publications
        index = request.app.state.public_index
        for _ in range(3):
            generation = await index._generation()
            resolved = await store.resolve(content, include_deleted=True)
            if resolved:
                if resolved["visibility"] != "public":
                    raise FileNotFoundError
                if resolved["canonical_route"] != "/" + content:
                    return RedirectResponse(template_content["root_path"] + resolved["canonical_route"], status=308)
            navigation = await snapshot_navigation(request)
            if await index._generation() == generation:
                break
        else:
            raise HTTPException(503, "The publication changed during this request. Retry the page.")
        page = await store.read_page(content, selected=resolved)
        if page is None:
            raise FileNotFoundError
    except (HTTPException, FileNotFoundError, IsADirectoryError) as error:
        if isinstance(error, HTTPException) and error.status >= 500:
            raise
        template_content["unavailable_content"] = content
        template_content["page_title"] = "Page not found"
        return templates.TemplateResponse(
            request,
            "shared/404.html",
            template_content,
            status=404,
        )

    template_content["page_title"] = resolved["title"] if resolved else content
    template_content["page_content"] = replace_legacy_icons(page["body"])
    template_content["navigation"] = navigation.page("/" + content, related=related)
    template_content["diagram_mode"] = "detect" if page["legacy"] else "required" if "mermaid" in page["feature_flags"] else None
    template_content["code_mode"] = "detect" if page["legacy"] else "required" if "code" in page["feature_flags"] else None
    return templates.TemplateResponse(
        request,
        "shared/published.html",
        template_content,
    )
