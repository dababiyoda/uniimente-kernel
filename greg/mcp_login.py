"""``greg mcp login``: the founder authorizes GREG at a remote MCP server (OAuth 2.1, the SDK's own client).

The founder runs it in a terminal, as with ``greg secret set``. GREG prints the authorization link; the founder
opens it, signs in at the service and approves; the service redirects to a one-shot page on 127.0.0.1 that this
command serves; the tokens go into the body's secret broker under ``mcp:<name>``. The flow itself (metadata
discovery, dynamic client registration, PKCE, code exchange) is the official MCP SDK's ``OAuthClientProvider``. GREG
adds only the storage, the loopback page and a record of where the token may be renewed.

Using the login is a separate decision: an ``mcp.act`` naming the handle as ``bearer`` runs only after the founder
approves that call. When the access token has expired, GREG's confined client renews it once at the token endpoint
recorded here (RFC 6749 section 6), and only if that host is the server's own or is named in the approved hosts.
"""
from __future__ import annotations

import asyncio
import json
import math
import time
from urllib.parse import parse_qs, urlsplit

from greg.capabilities import CapabilityError

KIND = "oauth-login/1"
TOKEN_KIND = "token/1"                 # a plain bearer token the founder pasted, with where it is used (greg mcp token)


def record(broker, handle: str) -> dict | None:
    """The stored login or registered token for ``handle``; None when the handle holds a bare value (or nothing)."""
    try:
        value = broker.inspect(handle)
    except CapabilityError:
        return None
    try:
        parsed = json.loads(value)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) and parsed.get("kind") in (KIND, TOKEN_KIND) else None


def public(login: dict) -> dict:
    """What may be shown: never a token or a client secret."""
    return {"server": login["server"], "kind": "OAuth login" if login["kind"] == KIND else "registered token",
            "renews_at": urlsplit(login["token_endpoint"]).hostname if login.get("token_endpoint") else None,
            "scope": login.get("scope"), "expires_at": login.get("expires_at"),
            "tools": login.get("tools", []), "listed_at": login.get("listed_at")}


def expired(login: dict, *, now: float | None = None, margin: float = 60.0) -> bool:
    at = login.get("expires_at")
    return at is not None and (now if now is not None else time.time()) + margin >= float(at)


LONGEST_LIFETIME = 100 * 366 * 86400   # seconds; a longer stated lifetime is kept as this one


def expires_at(expires_in, *, now: float | None = None) -> float | None:
    """When a token the service says lives ``expires_in`` seconds expires, or None when it states none.

    Only a value that is not a number at all (or a bool) is ValueError. A real lifetime is never refused: refusing
    one at renewal discarded a refresh token the service had already rotated, after the call had run, and refused
    ``greg mcp login`` to a service whose tokens live ten calendar years (re-check of c3310763). A lifetime that is
    not finite or is longer than a century is kept as a century, so the stored expiry always renders: an inf or 1e308
    was stored, and the Authority view then raised OverflowError on every render (re-check of e030a628, L2). Zero,
    a negative value or NaN states no usable expiry and is kept as none."""
    if expires_in is None or isinstance(expires_in, str) and not expires_in.strip():
        return None
    if isinstance(expires_in, bool):
        raise ValueError("expires_in is not a number")
    try:
        seconds = float(expires_in)
    except OverflowError:       # an int beyond float range: its sign is all that can be read (re-check of 14fcf659)
        seconds = math.inf if expires_in > 0 else -math.inf
    if math.isnan(seconds) or seconds <= 0:
        return None
    return (now if now is not None else time.time()) + min(seconds, LONGEST_LIFETIME)


def store_renewal(broker, handle: str, login: dict, tokens: dict, *, expected: str | None = None) -> bool:
    """Keep a renewed token response (rotating the refresh token when the service sent a new one). ``expected``: the
    record the call started with. If the founder removed or replaced it meanwhile, the renewal is dropped."""
    fresh = {**login["tokens"], **{k: v for k, v in tokens.items() if v is not None}}
    expires_in = tokens.get("expires_in")
    return broker.put(handle, json.dumps({**login, "tokens": fresh, "scope": tokens.get("scope", login.get("scope")),
                                   "expires_at": expires_at(expires_in)}),
                      expected=expected)


class _Storage:
    """The SDK's TokenStorage, kept in one JSON record that is written to the broker once the flow succeeds."""

    def __init__(self, server: str):
        self.data = {"kind": KIND, "server": server}

    async def get_tokens(self):
        from mcp.shared.auth import OAuthToken
        return OAuthToken(**self.data["tokens"]) if "tokens" in self.data else None

    async def set_tokens(self, tokens) -> None:
        self.data["tokens"] = tokens.model_dump(mode="json", exclude_none=True)
        self.data["scope"] = tokens.scope
        self.data["expires_at"] = expires_at(tokens.expires_in)

    async def get_client_info(self):
        from mcp.shared.auth import OAuthClientInformationFull
        return OAuthClientInformationFull(**self.data["client"]) if "client" in self.data else None

    async def set_client_info(self, client_info) -> None:
        self.data["client"] = client_info.model_dump(mode="json", exclude_none=True)


async def _callback_server():
    """A one-shot page on 127.0.0.1 receiving the authorization redirect: (redirect_uri, waiter, server)."""
    from mcp.shared.auth import AuthorizationCodeResult
    got: asyncio.Future = asyncio.get_running_loop().create_future()

    async def handle(reader, writer):
        line = (await reader.readline()).decode("latin-1").split()
        while (await reader.readline()) not in (b"\r\n", b"\n", b""):
            pass
        target = line[1] if len(line) > 1 else ""
        query = parse_qs(urlsplit(target).query)
        ok = urlsplit(target).path == "/callback" and "code" in query and not got.done()
        body = (b"GREG received your authorization. You can close this page." if ok
                else b"This page only receives one authorization for GREG.")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nConnection: close\r\nContent-Length: "
                     + str(len(body)).encode() + b"\r\n\r\n" + body)
        await writer.drain()
        writer.close()
        if ok:
            got.set_result(AuthorizationCodeResult(code=query["code"][0], state=(query.get("state") or [None])[0],
                                                   iss=(query.get("iss") or [None])[0]))
    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    return f"http://127.0.0.1:{port}/callback", got, server


async def login(name: str, url: str, broker, *, open_url, cafile: str | None = None, timeout: float = 300.0) -> dict:
    """Run the SDK's OAuth flow against ``url`` and store the result under ``mcp:<name>``. ``open_url`` shows the
    founder the authorization link (the CLI prints it). Returns the public record."""
    import ssl
    import httpx2
    from mcp import Client
    from mcp.client.auth import OAuthClientProvider
    from mcp.client.streamable_http import streamable_http_client
    from mcp.shared.auth import OAuthClientMetadata
    from greg.mcp_tools import HANDLE, remote_url
    handle = f"mcp:{name}"
    if not HANDLE.fullmatch(handle):
        raise CapabilityError("the login's name is a lowercase name (it becomes the handle mcp:<name>)")
    remote_url(url)
    redirect_uri, got, server = await _callback_server()
    storage = _Storage(url)

    async def redirect(authorization_url: str) -> None:
        await asyncio.to_thread(open_url, authorization_url)

    async def callback():
        return await asyncio.wait_for(got, timeout)
    provider = OAuthClientProvider(
        server_url=url, storage=storage, redirect_handler=redirect, callback_handler=callback,
        client_metadata=OAuthClientMetadata(client_name="GREG", redirect_uris=[redirect_uri],
                                            grant_types=["authorization_code", "refresh_token"],
                                            response_types=["code"], token_endpoint_auth_method="none"))
    verify = ssl.create_default_context(cafile=cafile) if cafile else True
    try:
        async with httpx2.AsyncClient(auth=provider, verify=verify, trust_env=True,
                                      timeout=httpx2.Timeout(30.0, read=60.0)) as http:
            async with Client(streamable_http_client(url, http_client=http), read_timeout_seconds=60) as client:
                listed = (await client.list_tools()).tools
    finally:
        server.close()
    if "tokens" not in storage.data:
        raise CapabilityError("the service returned no token; nothing was stored")
    metadata = provider.context.oauth_metadata
    endpoint = str(metadata.token_endpoint) if metadata and metadata.token_endpoint else \
        f"{urlsplit(url).scheme}://{urlsplit(url).netloc}/token"
    try:
        remote_url(endpoint)              # renewal crosses the relay on 443 only: an endpoint elsewhere is refused now
    except CapabilityError:
        raise CapabilityError(f"the service's token endpoint {endpoint} is not https on 443; nothing was stored") from None
    storage.data["token_endpoint"] = endpoint
    # What the server said it offers when the founder logged in: shown as its claim, so nothing has to contact it
    # outside an approved call to list them again.
    storage.data["tools"] = _tool_rows(listed)
    storage.data["listed_at"] = time.time()
    broker.put(handle, json.dumps(storage.data), hosts=[])      # bound by its own server instead (greg.mcp_tools)
    return {**public(storage.data), "handle": handle, "tools_offered": len(listed)}


def _tool_rows(listed) -> list[dict]:
    return [{"name": t.name, "description": (t.description or "").strip().split("\n")[0][:200],
             "needs": list((getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {}).get("required", [])),
             "claims_read_only": getattr(t.annotations, "read_only_hint", None) if t.annotations is not None else None}
            for t in listed[:100]]


async def register_token(name: str, url: str, token: str, broker, *, cafile: str | None = None) -> dict:
    """``greg mcp token``: keep a bearer token the service gave the founder, with the server it is for and the tools
    the server lists with it. The founder runs this; it is the one contact with the server outside an approved call,
    and nothing is stored unless the server accepts the token. Returns the public record."""
    import ssl
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client
    from greg.mcp_tools import HANDLE, remote_url
    handle = f"mcp:{name}"
    if not HANDLE.fullmatch(handle):
        raise CapabilityError("the name is a lowercase name (it becomes the handle mcp:<name>)")
    remote_url(url)
    token = (token or "").strip()
    if not token or any(c.isspace() for c in token):
        raise CapabilityError("a bearer token is one word with no spaces; nothing was stored")
    verify = ssl.create_default_context(cafile=cafile) if cafile else True
    try:
        async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, verify=verify, trust_env=True,
                                      timeout=httpx2.Timeout(30.0, read=60.0)) as http:
            async with Client(streamable_http_client(url, http_client=http), read_timeout_seconds=60) as client:
                listed = (await client.list_tools()).tools
    except CapabilityError:
        raise
    except Exception as exc:              # the SDK raises exception groups; the token never appears in the message
        raise CapabilityError(f"the server did not accept the token or could not be reached "
                              f"({type(exc).__name__}); nothing was stored") from None
    data = {"kind": TOKEN_KIND, "server": url, "tokens": {"access_token": token},
            "tools": _tool_rows(listed), "listed_at": time.time()}
    broker.put(handle, json.dumps(data), hosts=[])
    return {**public(data), "handle": handle, "tools_offered": len(listed)}
