"""Public wallet interface. Only the device service accesses the registry."""

import os
import ssl

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import diagnostics as diag
from web_origin import HOST, ORIGIN, RP_ID, check_network, operations_enabled


def create_app(network: str) -> FastAPI:
    check_network(network)

    api = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False
    )

    enabled = os.getenv("WALLET_LINKING") == "1"
    signing = enabled and (
        operations_enabled()
        if network == "mainnet"
        else bool(os.getenv("TESTNET_SIGNER"))
    )
    paths = {
        "/v1/inbox/list",
        "/v1/inbox/reply",
        "/v1/link/start",
        "/v1/link/status",
        "/v1/link/finish",
    }
    paths.update(
        "/v1/backups/" + a for a in ("options", "finish", "recover", "download")
    )
    if network == "mainnet":
        paths = {
            path
            for path in paths
            if path.startswith("/v1/link/")
            or (operations_enabled() and path.startswith("/v1/inbox/"))
        }
    if network == "mainnet" and operations_enabled():
        paths.update({"/v1/container/options", "/v1/container/finish"})
    paths.update("/v1/devices/" + a for a in ("options", "finish"))
    paths.update("/v1/session/" + a for a in ("start", "finish", "challenge", "logout"))
    if signing:
        paths.update({"/v1/sign/prepare", "/v1/sign/confirm", "/v1/sign/status"})

    @api.middleware("http")
    async def restrict(request: Request, call_next):
        headers = request.headers
        if headers.get("host") != HOST or headers.get("origin", ORIGIN) != ORIGIN:
            diag.event("host_or_origin.invalid", level=30)
            response = JSONResponse({"code": "forbidden"}, status_code=403)
        elif enabled and request.method == "POST" and request.url.path in paths:
            if (
                headers.get("origin") != ORIGIN
                or headers.get("content-type") != "application/json"
                or headers.get("x-mtl-client") != network
            ):
                diag.event("client_headers.invalid", level=30)
                return JSONResponse(
                    {"code": "forbidden"},
                    status_code=403,
                    headers={"Cache-Control": "no-store"},
                )
            response = await call_next(request)
        elif request.method != "GET":
            response = JSONResponse(
                {"code": "disabled"}, status_code=405, headers={"Allow": "GET"}
            )
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @api.get("/v1/health")
    async def health():
        return {"status": "ok", "network": network}

    @api.get("/v1/capabilities")
    async def capabilities():
        return {
            "network": network,
            "linking": enabled,
            "signing": signing,
            **(
                {"bot": os.environ["WALLET_BOT_USERNAME"]}
                if os.getenv("WALLET_BOT_USERNAME")
                else {}
            ),
            **({"origin": ORIGIN, "rpId": RP_ID} if enabled else {}),
        }

    if enabled:
        tls = ssl.create_default_context(cafile="/tls/ca.pem")
        tls.load_cert_chain("/tls/cert.pem", "/tls/key.pem")

        async def relay(request: Request):
            path = request.url.path
            if path not in paths and path != "/v1/wallets":
                return JSONResponse({"code": "missing"}, status_code=404)
            headers = {
                "Content-Type": "application/json",
                "X-Wallet-Trace": diag.trace.get(),
            }
            if network == "mainnet" and path == "/v1/link/start":
                headers["X-Wallet-Client-IP"] = request.headers.get(
                    "x-wallet-client-ip", ""
                )
            for name in ("x-mtl-proof", "x-mtl-nonce"):
                if name in request.headers:
                    headers[name] = request.headers[name]
            cookie = request.cookies.get("__Host-mtl", "")
            if (
                cookie
                and len(cookie) == 43
                and all(c.isalnum() or c in "-_" for c in cookie)
                and cookie.isascii()
            ):
                headers["Cookie"] = "__Host-mtl=" + cookie
            try:
                async with httpx.AsyncClient(
                    verify=tls, trust_env=False, timeout=15
                ) as client:
                    result = await client.request(
                        request.method,
                        "https://link-device:8443" + path,
                        content=await request.body(),
                        headers=headers,
                    )
                if result.status_code != 200:
                    code = "request_failed"
                    if result.status_code == 422 and path in (
                        "/v1/sign/prepare",
                        "/v1/sign/confirm",
                    ):
                        try:
                            detail = result.json().get("detail")
                        except (AttributeError, ValueError):
                            detail = None
                        if detail in ("free_xlm", "free_policy", "free_reserve"):
                            code = detail
                    return JSONResponse({"code": code}, status_code=result.status_code)
                response = JSONResponse(result.json())
                if "set-cookie" in result.headers:
                    response.headers["set-cookie"] = result.headers["set-cookie"]
                return response
            except httpx.HTTPError as exc:
                diag.event("relay.failed", error=exc, level=40)
                return JSONResponse({"code": "unavailable"}, status_code=503)

        for path in paths:
            api.post(path)(relay)
        api.get("/v1/wallets")(relay)
    diag.install(api, "wallet-api")
    return api


app = create_app(os.environ.get("WALLET_NETWORK", ""))
