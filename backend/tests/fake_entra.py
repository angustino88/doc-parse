"""A stand-in for Microsoft Entra ID on this computer: python tests/fake_entra.py

For development and CI, without an app registration. See "Develop" in README.md. Anyone can sign in
as anybody here, so never point a real server at it.
"""

import base64
import hashlib
import json
import os
import secrets
import time
import uuid
from typing import Annotated
from urllib.parse import urlencode

import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

PORT = 8765
# What the server has as AAD_AUTHORITY
AUTHORITY = os.environ.get("AAD_AUTHORITY", f"http://localhost:{PORT}")
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
CODES: dict[str, dict] = {}

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origin_regex=r"https?://localhost(:\d+)?")


@app.get("/{tenant}/discovery/v2.0/keys")
def keys(tenant: str) -> dict:
    key = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
    return {"keys": [{**key, "kid": "dev", "use": "sig", "alg": "RS256"}]}


@app.get("/{tenant}/oauth2/v2.0/authorize")
def authorize(
    tenant: str, client_id: str, redirect_uri: str, state: str, nonce: str, code_challenge: str
) -> HTMLResponse:
    links = ""
    for name in ("Ann Example", "Bob Example", "Carla Example"):
        code = secrets.token_urlsafe()
        CODES[code] = {
            "tenant": tenant, "client_id": client_id, "redirect_uri": redirect_uri,
            "nonce": nonce, "challenge": code_challenge, "name": name,
        }  # fmt: skip
        target = f"{redirect_uri}#{urlencode({'code': code, 'state': state})}"
        links += f'<p><a href="{target}">Sign in as {name}</a></p>'
    return HTMLResponse(f"<h1>Fake Entra ID</h1>{links}")


@app.post("/{tenant}/oauth2/v2.0/token")
def token(
    tenant: str,
    code: Annotated[str, Form()],
    code_verifier: Annotated[str, Form()],
    client_id: Annotated[str, Form()],
    redirect_uri: Annotated[str, Form()],
) -> dict:
    grant = CODES.pop(code, None)
    digest = hashlib.sha256(code_verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    expected = {"tenant": tenant, "client_id": client_id, "redirect_uri": redirect_uri}
    if not grant or challenge != grant["challenge"] or not expected.items() <= grant.items():
        raise HTTPException(400, {"error": "invalid_grant"})
    now = int(time.time())
    claims = {
        "iss": f"{AUTHORITY}/{tenant}/v2.0", "aud": client_id, "tid": tenant,
        "oid": str(uuid.uuid5(uuid.NAMESPACE_DNS, grant["name"])), "iat": now, "exp": now + 3600,
        "nonce": grant["nonce"], "name": grant["name"],
        "preferred_username": grant["name"].split()[0].lower() + "@example.com",
    }  # fmt: skip
    return {"id_token": jwt.encode(claims, KEY, "RS256", headers={"kid": "dev"})}


if __name__ == "__main__":
    uvicorn.run(app, host=os.environ.get("BIND", "localhost"), port=PORT)
