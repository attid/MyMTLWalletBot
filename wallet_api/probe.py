"""Disposable Telegram-side client for local integration tests only."""

import json
import ssl
import sys

import httpx

tls = ssl.create_default_context(cafile="/tls/ca.pem")
tls.load_cert_chain("/tls/cert.pem", "/tls/key.pem")
with httpx.Client(verify=tls, trust_env=False) as client:
    for body in json.load(sys.stdin):
        path = "inbox" if "destination" in body else "link"
        response = client.post(
            "https://link-telegram:8443/internal/" + path, json=body, timeout=10
        )
        print(response.status_code)
        if path == "inbox" and response.is_success:
            print(response.json()["requestId"])
