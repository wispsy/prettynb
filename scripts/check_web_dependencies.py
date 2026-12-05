"""Check the installed default web dependency graph in a clean environment."""

from importlib.metadata import distributions
import re


FIRST_PARTY = frozenset({
    "astree", "auth-crypto", "backpack-store", "enforce-type", "escape-colors",
    "expose-api", "expose-interface", "parse-md", "parse-yaml", "prettynb",
    "prettynb-web", "requ", "serve-asgi", "serve-runner", "spatial-ui",
})


def check():
    installed = {
        re.sub(r"[-_.]+", "-", distribution.metadata["Name"]).lower(): distribution.version
        for distribution in distributions()
    }
    installed.pop("pip", None)  # Environment installer, not pulled in by either route.
    unexpected = sorted(installed.keys() - FIRST_PARTY)
    missing = sorted(FIRST_PARTY - installed.keys())
    if unexpected or missing:
        raise SystemExit(f"Unexpected distributions: {unexpected}. Missing distributions: {missing}.")
    for name, version in sorted(installed.items()):
        print(f"{name}=={version}")


if __name__ == "__main__":
    check()
