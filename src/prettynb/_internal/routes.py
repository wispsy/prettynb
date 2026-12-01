"""Publication routes are independent of source paths and persistent identities."""

import re
from urllib.parse import quote
from collections import defaultdict
from dataclasses import asdict, dataclass

NOTEBOOK_SEGMENT = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
SEGMENT = re.compile(r"[a-z0-9_]+(?:-[a-z0-9_]+)*\Z")
RESERVED = {"api", "static", "assets", "forms", "theme", "appearance", "contact", "healthz", "docs", "redoc", "openapi", "favicon", "n"}


def validate_route(route, *, allow_namespace=False, reserved=True):
	"""Accept canonical decoded paths only; never normalize hostile encodings."""
	if not isinstance(route, str) or not route.startswith("/") or len(route) > 500:
		raise ValueError("A publication route must be an absolute path of at most 500 characters.")
	parts = route[1:].split("/")
	if any(not SEGMENT.fullmatch(part) for part in parts):
		raise ValueError("Invalid publication route segment; use lowercase ASCII letters, digits, underscores, and hyphens.")
	if reserved and parts[0] in RESERVED:
		if not (allow_namespace and parts[0] == "n" and len(parts) >= 3 and NOTEBOOK_SEGMENT.fullmatch(parts[1])):
			raise ValueError("Publication route uses a reserved prefix.")
	return route


def validate_prefix(prefix):
	if prefix == "":
		return prefix
	return validate_route(prefix, reserved=False)


def public_url(prefix, path):
	return validate_prefix(prefix) + path


def public_image_url(config, name):
	slug = config.get("SERVER_NOTEBOOK", "default")
	return public_url(config.get("URL_PREFIX", ""), "/static/imgs/" + ("n/" + slug + "/" if slug != "default" else "") + quote(name, safe=""))


def _slug(value):
	value = re.sub(r"[^a-zA-Z0-9\s_-]+", "", value)
	value = re.sub(r"[\s-]+", "-", value.lower())
	return value.strip("-")


@dataclass(frozen=True)
class PublicationRoute:
	source_path: str
	note_id: str | None
	title: str
	route: str
	aliases: tuple[str, ...] = ()


def route_for(note, config):
	path = note.source_path or note.name + ".md"
	mode = config.get("ROUTE_MODE", "flat")
	override = config.get("PUBLICATION_ROUTES", {}).get(path)
	if override is not None:
		route = override
	else:
		parts = [note.slugname] if mode == "flat" else [_slug(part) for part in path[:-3].split("/")]
		if any(not part for part in parts):
			raise ValueError(f"Note {note.name!r} has an empty publication slug; set PUBLICATION_ROUTES for its source path.")
		route = "/" + "/".join(parts)
		if mode == "namespaced":
			route = "/n/" + config["NOTEBOOK_SLUG"] + route
	validate_route(route, allow_namespace=mode == "namespaced")
	identity = getattr(note, "_identity_record", None)
	return PublicationRoute(path, getattr(identity, "id", None), getattr(identity, "title", None) or note.name, route)


def _previous_slug(value):
	return re.sub(r"[_-]+", "-", value).strip("-")


def _previous_route(note, config):
	"""Propose the old underscore-collapsed route without claiming its owner."""
	path = note.source_path or note.name + ".md"
	if path in config.get("PUBLICATION_ROUTES", {}):
		return None
	mode = config.get("ROUTE_MODE", "flat")
	parts = [_previous_slug(note.slugname)] if mode == "flat" else [_previous_slug(_slug(part)) for part in path[:-3].split("/")]
	if any(not part for part in parts):
		return None
	route = "/" + "/".join(parts)
	return "/n/" + config["NOTEBOOK_SLUG"] + route if mode == "namespaced" else route


def plan_routes(notebook, notes):
	"""Preview canonical routes and omit ambiguous legacy aliases without writes."""
	routes = [route_for(note, notebook.config) for note in notes]
	owners, legacy, legacy_by_path = {}, defaultdict(list), defaultdict(list)
	by_path = {entry.source_path: entry for entry in routes}
	for note, entry in zip(notes, routes):
		if entry.route in owners:
			raise ValueError(f"Notes {owners[entry.route]!r} and {note.name!r} share duplicate publication slug/route {entry.route!r}.")
		owners[entry.route] = note.name
		candidates = ("/" + note.slugname, "/" + _previous_slug(note.slugname), _previous_route(note, notebook.config))
		for alias in dict.fromkeys(candidates):
			if alias is None:
				continue
			try:
				validate_route(alias, allow_namespace=notebook.config.get("ROUTE_MODE") == "namespaced")
			except ValueError:
				continue
			legacy[alias].append(entry.source_path)
			legacy_by_path[entry.source_path].append(alias)
	ambiguous = {alias: paths for alias, paths in legacy.items()
		if len(paths) > 1 or (alias in owners and by_path[paths[0]].route != alias)}
	result = []
	for entry in routes:
		aliases = ()
		if notebook.config.get("SERVER_NOTEBOOK", "default") == "default":
			aliases = tuple(alias for alias in legacy_by_path[entry.source_path] if alias != entry.route and alias not in ambiguous)
		result.append(PublicationRoute(entry.source_path, entry.note_id, entry.title, entry.route, aliases))
	return {"routes": [asdict(entry) for entry in result], "legacy_collisions": ambiguous}


def claimed_publications(entries):
	"""Include canonical and alias claims when protecting local pages from prune."""
	return {route[1:] + ".html" for entry in entries for route in (entry["route"], *entry["aliases"])}
