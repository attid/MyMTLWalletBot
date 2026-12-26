"""Public Testnet metadata only. No wallet, database or signing credentials."""

import os
import ssl

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

ORIGIN = "https://localhost:8443"


def create_app(network: str) -> FastAPI:
    if network != "testnet":
        raise ValueError("WALLET_NETWORK must be testnet")

    api = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False
    )

    enabled = os.getenv("WALLET_LINKING") == "1"
    paths = {"/v1/link/start", "/v1/link/status", "/v1/link/finish"}

    @api.middleware("http")
    async def restrict(request: Request, call_next):
        headers = request.headers
        if (
            headers.get("host") != "localhost:8443"
            or headers.get("origin", ORIGIN) != ORIGIN
        ):
            response = JSONResponse({"code": "forbidden"}, status_code=403)
        elif enabled and request.method == "POST" and request.url.path in paths:
            if (
                headers.get("origin") != ORIGIN
                or headers.get("content-type") != "application/json"
                or headers.get("x-mtl-client") != "testnet"
            ):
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
        return {"network": network, "linking": enabled, "signing": False}

    if enabled:
        tls = ssl.create_default_context(cafile="/tls/ca.pem")
        tls.load_cert_chain("/tls/cert.pem", "/tls/key.pem")

        @api.post("/v1/link/{action}")
        async def relay(action: str, request: Request):
            try:
                async with httpx.AsyncClient(verify=tls, trust_env=False) as client:
                    result = await client.post(
                        "https://link-device:8443/v1/link/" + action,
                        content=await request.body(),
                        headers={"Content-Type": "application/json"},
                    )
                if result.status_code != 200:
                    return JSONResponse(
                        {"code": "link_failed"}, status_code=result.status_code
                    )
                return result.json()
            except httpx.HTTPError:
                return JSONResponse({"code": "unavailable"}, status_code=503)

    return api


app = create_app(os.environ.get("WALLET_NETWORK", ""))
