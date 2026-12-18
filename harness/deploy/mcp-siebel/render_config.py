"""Render the mcp-siebel configuration of the harness stack from the environment.

The server's ``auth`` section lives in a JSON file (it has no environment
overrides), but the stack must run against either the example Keycloak or a
customer's IdP. So the file in this directory is a template: every string
value may contain ``${NAME}`` or ``${NAME:-default}``; this script replaces
them from the container's environment and writes the result.

    python render_config.py config.template.json /tmp/config.json

Only strings are substituted (the JSON structure is parsed, never textually
edited, so a value cannot break out of its string). Secrets are not rendered:
the file carries the *name* of the environment variable that holds the client
secret, exactly as the server expects.
"""

from __future__ import annotations

import json
import os
import re
import sys

_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def _render(value: object) -> object:
    if isinstance(value, str):
        def replace(match: re.Match[str]) -> str:
            name, default = match.group(1), match.group(2)
            found = os.environ.get(name) or default
            if found is None:
                raise SystemExit(f"render_config: ${{{name}}} is not set and has no default")
            return found

        return _REF.sub(replace, value)
    if isinstance(value, list):
        return [_render(item) for item in value]
    if isinstance(value, dict):
        return {key: _render(item) for key, item in value.items()}
    return value


def main() -> None:
    template_path, output_path = sys.argv[1], sys.argv[2]
    with open(template_path, encoding="utf-8") as handle:
        template = json.load(handle)
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(_render(template), handle, indent=2)


if __name__ == "__main__":
    main()
