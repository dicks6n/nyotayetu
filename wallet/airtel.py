"""
Airtel Money (Airtel Africa Open API) client — collections (USSD push) and disbursements.

    auth           POST /auth/oauth2/token                     client_credentials → bearer token
    collect        POST /merchant/v1/payments/                 player gets a PIN prompt on their phone
    collect status GET  /standard/v1/payments/{id}
    disburse       POST /standard/v1/disbursements/            pay a player's Airtel Money wallet
    disburse status GET /standard/v1/disbursements/{id}

Transaction status codes: TS = success, TF = failed, TIP / TA = in progress / ambiguous (check again).

Field names follow Airtel's v1 collection & disbursement APIs. Check them against the docs on your
developer portal (https://developers.airtel.africa) and run sandbox payments before going live.
Uses only the standard library.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from django.conf import settings
from django.core.cache import cache

BASE_URLS = {"sandbox": "https://openapiuat.airtel.africa", "production": "https://openapi.airtel.africa"}
SUCCESS, FAILED = "TS", "TF"


class AirtelError(Exception):
    pass


def cfg(country="ZM") -> dict:
    """Airtel credentials + market for one country (settings.AIRTEL[country])."""
    from core import countries
    c = countries.get(country)
    return {**settings.AIRTEL.get(country, {}), "ENV": settings.AIRTEL["ENV"], "COUNTRY": c.code, "CURRENCY": c.currency}


def configured(country="ZM") -> bool:
    return bool(cfg(country).get("CLIENT_ID") and cfg(country).get("CLIENT_SECRET"))


def _http(method, path, body=None, token=None, timeout=30, country="ZM"):
    c = cfg(country)
    url = BASE_URLS.get(c["ENV"], BASE_URLS["sandbox"]) + path
    headers = {"Content-Type": "application/json", "Accept": "*/*", "X-Country": c["COUNTRY"], "X-Currency": c["CURRENCY"]}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:300].decode(errors="replace")
        raise AirtelError(f"Airtel API {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise AirtelError(f"Airtel API unreachable: {exc}") from exc


def token(country="ZM") -> str:
    cached = cache.get(f"airtel:token:{country}")
    if cached:
        return cached
    if not configured(country):
        raise AirtelError(f"Airtel Money is not configured for {country} (AIRTEL_{country}_CLIENT_ID / _CLIENT_SECRET)")
    c = cfg(country)
    data = _http("POST", "/auth/oauth2/token", {"client_id": c["CLIENT_ID"], "client_secret": c["CLIENT_SECRET"],
                                                "grant_type": "client_credentials"}, country=country)
    tok = data.get("access_token")
    if not tok:
        raise AirtelError("Airtel did not return an access token")
    cache.set(f"airtel:token:{country}", tok, max(60, int(data.get("expires_in", 3600)) - 120))
    return tok


def _txn(data) -> dict:
    """The `data.transaction` object of an Airtel response, plus the top-level status block."""
    tx = (data.get("data") or {}).get("transaction") or {}
    status = data.get("status") or {}
    return {"id": tx.get("id"), "status": tx.get("status"), "airtel_money_id": tx.get("airtel_money_id") or tx.get("reference_id"),
            "message": tx.get("message") or status.get("message", ""), "ok": status.get("success", True),
            "result_code": status.get("result_code", "")}


def request_payment(msisdn: str, amount, tx_id: str, reference: str, country="ZM") -> dict:
    """USSD push: the player approves with their Airtel Money PIN. The result arrives by callback / status check."""
    c = cfg(country)
    body = {"reference": reference[:64],
            "subscriber": {"country": c["COUNTRY"], "currency": c["CURRENCY"], "msisdn": msisdn},
            "transaction": {"amount": float(amount), "country": c["COUNTRY"], "currency": c["CURRENCY"], "id": tx_id}}
    res = _txn(_http("POST", "/merchant/v1/payments/", body, token(country), country=country))
    if not res["ok"]:
        raise AirtelError(res["message"] or "Airtel refused the payment request")
    return res


def payment_status(tx_id: str, country="ZM") -> dict:
    return _txn(_http("GET", f"/standard/v1/payments/{tx_id}", token=token(country), country=country))


def disburse(msisdn: str, amount, tx_id: str, reference: str, country="ZM") -> dict:
    pin = cfg(country).get("DISBURSEMENT_PIN")
    if not pin:
        raise AirtelError(f"AIRTEL_{country}_DISBURSEMENT_PIN (encrypted) is not set")
    body = {"payee": {"msisdn": msisdn}, "reference": reference[:64], "pin": pin,
            "transaction": {"amount": float(amount), "id": tx_id}}
    res = _txn(_http("POST", "/standard/v1/disbursements/", body, token(country), country=country))
    if not res["ok"] and res["status"] != SUCCESS:
        raise AirtelError(res["message"] or "Airtel refused the disbursement")
    return res


def disbursement_status(tx_id: str, country="ZM") -> dict:
    return _txn(_http("GET", f"/standard/v1/disbursements/{tx_id}", token=token(country), country=country))
