"""Signs in like the page does, with the stand-in for Microsoft (backend/tests/fake_entra.py), and prints
the session cookie: python3 infra/sign-in.py http://localhost:8090 http://localhost:8765 Ann"""

import base64
import hashlib
import json
import re
import secrets
import sys
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

page, microsoft, name = sys.argv[1:]
http = build_opener(ProxyHandler({}))


def ask(url, body=None, **headers):
    return http.open(Request(url, body, headers), timeout=30)


def sha256(text):
    return base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).rstrip(b"=").decode()


config = json.load(ask(f"{page}/api/v1/auth/config"))
secret, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
base = f"{microsoft}/{config['authority'].rpartition('/')[2]}/oauth2/v2.0"
same = {"client_id": config["client_id"], "redirect_uri": f"{page}/"}
query = same | {"state": "x", "nonce": sha256(secret), "code_challenge": sha256(verifier)}
answer = ask(f"{base}/authorize?{urlencode(query)}").read().decode()
code = re.search(rf"code=([\w-]+)[^>]*>Sign in as {name}", answer)[1]
grant = same | {"grant_type": "authorization_code", "code": code, "code_verifier": verifier}
token = json.load(ask(f"{base}/token", urlencode(grant).encode()))["id_token"]
login = json.dumps({"id_token": token, "nonce_secret": secret}).encode()
done = ask(
    f"{page}/api/v1/auth/login", login, **{"Content-Type": "application/json", "Origin": page}
)
print(done.headers["Set-Cookie"].partition(";")[0])
