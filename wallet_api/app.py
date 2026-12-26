"""Public Testnet metadata only. No wallet, database or signing credentials."""

import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

ORIGIN = "https://localhost:8443"


def create_app(network: str) -> FastAPI:
    if network != "testnet":
        raise ValueError("WALLET_NETWORK must be testnet")

    api = FastAPI(
        docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False
    )

    @api.middleware("http")
    async def restrict(request: Request, call_next):
        headers = request.headers
        if (
            headers.get("host") != "localhost:8443"
            or headers.get("origin", ORIGIN) != ORIGIN
        ):
            response = JSONResponse({"code": "forbidden"}, status_code=403)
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
        return {"network": network, "linking": False, "signing": False}

    return api


app = create_app(os.environ.get("WALLET_NETWORK", ""))
