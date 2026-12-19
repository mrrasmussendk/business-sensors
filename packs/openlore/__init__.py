"""Read one operator-selected OpenLore file. No model or event supplies commands."""
import json
import re
from http.client import HTTPException
from urllib import request
from urllib.parse import urlsplit

from business_sensors.core import Unavailable, encode
from business_sensors.llm.chat import NoRedirect

LIMIT = 65536
TIMEOUT = 5


class OpenLore:
    def __init__(self, origin: str, path: str, token: str = ""):
        url = urlsplit(origin)
        local = url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost", "::1")
        if not url.hostname or not (local or url.scheme == "https") or url.username is not None:
            raise ValueError("Use HTTPS or local HTTP")
        if url.query or url.fragment or url.path.strip("/"):
            raise ValueError("Expected an origin")
        if not re.fullmatch(r"(/[A-Za-z0-9_-]+)+\.json", path):
            raise ValueError("Expected an absolute JSON document path")
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        body = encode({"command": "cat " + path}).encode()
        self.req = request.Request(origin.rstrip("/") + "/api/shell", body, headers)

    def read(self) -> dict:
        try:
            with request.build_opener(NoRedirect()).open(self.req, timeout=TIMEOUT) as response:
                raw = response.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise Unavailable("OpenLore response too large")
            return document(json.loads(raw))
        except (OSError, HTTPException, ValueError, RecursionError) as exc:
            raise Unavailable("OpenLore read failed") from exc


def document(result: dict) -> dict:
    if not isinstance(result, dict) or result.get("is_error") is not False:
        raise Unavailable("OpenLore invocation failed")
    code = result.get("exit_code")
    if type(code) is not int or code != 0 or not isinstance(result.get("stdout"), str):
        raise Unavailable("OpenLore command failed")
    data = json.loads(result["stdout"])
    if not isinstance(data, dict):
        raise Unavailable("Expected a JSON document")
    return data
