"""
M-Pesa Kenya — Safaricom Daraja STK push (Lipa na M-Pesa Online), for paybills and tills.
Ported from the Delight Care Plus shop's working integration, using only the standard library.

    token        GET  /oauth/v1/generate?grant_type=client_credentials      (Basic consumer_key:consumer_secret)
    STK push     POST /mpesa/stkpush/v1/processrequest                     player gets a PIN prompt for the exact amount
    STK query    POST /mpesa/stkpushquery/v1/query                         ResultCode 0 = paid
    callback     Safaricom POSTs Body.stkCallback to MPESA["CALLBACK_URL"]?t=<CALLBACK_TOKEN>

Paybill: SHORTCODE = PARTY_B = paybill, TRANSACTION_TYPE = CustomerPayBillOnline.
Till:    SHORTCODE = store / head-office number, PARTY_B = till, TRANSACTION_TYPE = CustomerBuyGoodsOnline.
"""
from __future__ import annotations

import base64
import json
import logging
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.cache import cache

log = logging.getLogger(__name__)
BASE_URLS = {"sandbox": "https://sandbox.safaricom.co.ke", "production": "https://api.safaricom.co.ke"}
# Safaricom's published sandbox passkey for test paybill 174379 (public test value, not a secret).
SANDBOX_PASSKEY = "bfb279f9aa9bdbcf158e97dd71a467cd2e0c893059b10f78e6b72ada1ed2c919"


class MpesaError(Exception):
    pass


def cfg():
    return settings.MPESA


def configured() -> bool:
    return bool(cfg()["CONSUMER_KEY"] and cfg()["CONSUMER_SECRET"] and passkey() and cfg()["CALLBACK_URL"])


def passkey():
    if cfg()["PASSKEY"]:
        return cfg()["PASSKEY"]
    return SANDBOX_PASSKEY if cfg()["ENVIRONMENT"] == "sandbox" and cfg()["SHORTCODE"] == "174379" else ""


def _http(method, path, body=None, headers=None, timeout=30):
    url = BASE_URLS.get(cfg()["ENVIRONMENT"], BASE_URLS["sandbox"]) + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read() or b"{}") | {"_http_status": exc.code}
        except ValueError:
            raise MpesaError(f"M-Pesa API {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise MpesaError(f"M-Pesa unreachable: {exc}") from exc


def token() -> str:
    cached = cache.get("mpesa:token")
    if cached:
        return cached
    if not (cfg()["CONSUMER_KEY"] and cfg()["CONSUMER_SECRET"]):
        raise MpesaError("M-Pesa keys are not configured (MPESA_CONSUMER_KEY / MPESA_CONSUMER_SECRET)")
    auth = base64.b64encode(f"{cfg()['CONSUMER_KEY']}:{cfg()['CONSUMER_SECRET']}".encode()).decode()
    data = _http("GET", "/oauth/v1/generate?grant_type=client_credentials", headers={"Authorization": f"Basic {auth}"})
    tok = data.get("access_token")
    if not tok:
        raise MpesaError("M-Pesa did not return an access token — check the consumer key and secret")
    cache.set("mpesa:token", tok, max(60, int(data.get("expires_in", 3599)) - 120))
    return tok


def _password():
    ts = datetime.now(ZoneInfo("Africa/Nairobi")).strftime("%Y%m%d%H%M%S")    # Daraja expects Kenyan time
    raw = f"{cfg()['SHORTCODE']}{passkey()}{ts}"
    return base64.b64encode(raw.encode()).decode(), ts


def callback_url():
    url = cfg()["CALLBACK_URL"]
    if cfg()["CALLBACK_TOKEN"]:
        url += ("&" if "?" in url else "?") + "t=" + cfg()["CALLBACK_TOKEN"]
    return url


def stk_push(phone: str, amount, reference: str, description: str) -> dict:
    """phone = 2547XXXXXXXX. Returns {'checkout_id', 'merchant_id', 'message'}; raises MpesaError if refused."""
    password, ts = _password()
    body = {
        "BusinessShortCode": cfg()["SHORTCODE"], "Password": password, "Timestamp": ts,
        "TransactionType": cfg()["TRANSACTION_TYPE"], "Amount": max(1, int(round(float(amount)))),
        "PartyA": phone, "PartyB": cfg()["PARTY_B"] or cfg()["SHORTCODE"], "PhoneNumber": phone,
        "CallBackURL": callback_url(), "AccountReference": reference[:12], "TransactionDesc": description[:13],
    }
    data = _http("POST", "/mpesa/stkpush/v1/processrequest", body, {"Authorization": f"Bearer {token()}"})
    if str(data.get("ResponseCode")) == "0":
        return {"checkout_id": data["CheckoutRequestID"], "merchant_id": data.get("MerchantRequestID", ""),
                "message": data.get("CustomerMessage", "")}
    raise MpesaError(data.get("errorMessage") or data.get("ResponseDescription") or "M-Pesa refused the request")


def stk_query(checkout_id: str) -> dict:
    """{'status': 'paid' | 'pending' | 'failed', 'message': str}."""
    password, ts = _password()
    data = _http("POST", "/mpesa/stkpushquery/v1/query",
                 {"BusinessShortCode": cfg()["SHORTCODE"], "Password": password, "Timestamp": ts,
                  "CheckoutRequestID": checkout_id}, {"Authorization": f"Bearer {token()}"})
    code = str(data.get("ResultCode", ""))
    if code == "0":
        return {"status": "paid", "message": data.get("ResultDesc", "")}
    # still waiting for the PIN, or Safaricom hasn't finished processing it
    if code in ("", "4999") or "processed" in str(data.get("errorMessage", "")).lower():
        return {"status": "pending", "message": data.get("ResultDesc") or "Waiting for your PIN"}
    return {"status": "failed", "message": data.get("ResultDesc") or "Payment was not completed"}


def parse_callback(payload: dict) -> dict:
    """Body.stkCallback -> {'checkout_id', 'paid', 'message', 'amount', 'receipt', 'phone'}."""
    cb = (payload.get("Body") or {}).get("stkCallback") or {}
    items = {i.get("Name"): i.get("Value") for i in ((cb.get("CallbackMetadata") or {}).get("Item") or [])}
    return {"checkout_id": cb.get("CheckoutRequestID", ""), "paid": str(cb.get("ResultCode")) == "0",
            "message": cb.get("ResultDesc", ""), "amount": items.get("Amount"),
            "receipt": str(items.get("MpesaReceiptNumber") or ""), "phone": str(items.get("PhoneNumber") or "")}
