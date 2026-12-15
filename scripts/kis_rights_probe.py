"""KIS overseas corporate-action read-only connectivity probe.

Run on a trusted personal computer: python scripts/kis_rights_probe.py
Use --self-test for offline checks. No account, order, raw response or key
is printed or saved. This does not publish broker data to GitHub Pages.
Official sample: https://github.com/koreainvestment/open-trading-api/tree/main/examples_llm/overseas_stock/period_rights
"""
import argparse
import getpass
import json
import os
import sys
import time
from datetime import date, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler

BASE = "https://openapi.koreainvestment.com:9443"
PATH = "/uapi/overseas-price/v1/quotations/period-rights"
KNOWN = {"bass_dt", "rght_type_cd", "pdno", "prdt_name", "prdt_type_cd",
         "std_pdno", "acpl_bass_dt", "cash_alct_rt", "stck_alct_rt",
         "crcy_cd", "alct_frcr_unpr", "stkp_dvdn_frcr_amt2",
         "stkp_dvdn_frcr_amt3", "stkp_dvdn_frcr_amt4", "dfnt_yn"}

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def request(path, headers, params=None, body=None):
    if path not in ("/oauth2/tokenP", PATH):
        raise ValueError("Endpoint not allowed")
    if (path == PATH and body is not None) or (path != PATH and body is None):
        raise ValueError("Method not allowed")
    url = BASE + path + ("?" + urlencode(params) if params else "")
    data = json.dumps(body).encode() if body is not None else None
    req = Request(url, data=data, headers=headers)
    with build_opener(NoRedirect()).open(req, timeout=20) as response:
        return json.load(response), response.headers

def probe(fetch, headers, start, end, rights):
    params = {"RGHT_TYPE_CD": rights, "INQR_DVSN_CD": "02",
              "INQR_STRT_DT": start.strftime("%Y%m%d"),
              "INQR_END_DT": end.strftime("%Y%m%d"),
              "PDNO": "", "PRDT_TYPE_CD": "", "CTX_AREA_NK50": "", "CTX_AREA_FK50": ""}
    payload, response_headers = fetch(PATH, {**headers, "tr_id": "CTRGT011R", "tr_cont": ""}, params=params)
    if str(payload.get("rt_cd")) != "0":
        raise ValueError("Broker rejected query")
    rows = payload.get("output")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("Unexpected response shape")
    fields = set().union(*(set(row) for row in rows))
    return {"right_type": rights, "rows_first_page": len(rows),
            "documented_fields_present": sorted(fields & KNOWN),
            "additional_field_count": len(fields - KNOWN),
            "next_page_exists": response_headers.get("tr_cont", "") in ("M", "F"),
            "complete": False, "note": "Schema probe only; no verified dividend events exported."}

def self_test():
    def fake(path, headers, params=None):
        assert path == PATH and headers["tr_id"] == "CTRGT011R"
        assert params["RGHT_TYPE_CD"] == "03" and params["INQR_DVSN_CD"] == "02"
        assert "CANO" not in params and "ACNT_PRDT_CD" not in params
        return {"rt_cd": "0", "output": [{"dfnt_yn": "fixture", "pdno": "PRIVATE_FIXTURE", "acpl_bass_dt": "20261231"}]}, {"tr_cont": "M"}
    summary = probe(fake, {}, date(2026, 12, 1), date(2026, 12, 31), "03")
    assert summary["rows_first_page"] == 1 and summary["next_page_exists"]
    assert not summary["complete"] and "PRIVATE_FIXTURE" not in json.dumps(summary)
    assert "dfnt_yn" in summary["documented_fields_present"]
    try:
        probe(lambda *a, **k: ({"rt_cd": "1"}, {}), {}, date.today(), date.today(), "03")
    except ValueError:
        pass
    else:
        raise AssertionError("Rejected response accepted")
    print("Offline self-test passed (no network, no credentials).")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    if not sys.stdin.isatty():
        print("Run interactively on your trusted computer, not a public CI runner.")
        return 2
    key = os.environ.get("KIS_APP_KEY") or getpass.getpass("KIS AppKey: ")
    secret = os.environ.get("KIS_APP_SECRET") or getpass.getpass("KIS AppSecret: ")
    if not key.strip() or not secret.strip():
        print("Credentials missing.")
        return 2
    try:
        token, _ = request("/oauth2/tokenP", {"Content-Type": "application/json"},
                           body={"grant_type": "client_credentials", "appkey": key, "appsecret": secret})
        access = token.get("access_token")
        if not isinstance(access, str) or not access:
            raise ValueError("Token unavailable")
        headers = {"authorization": "Bearer " + access, "appkey": key,
                   "appsecret": secret, "custtype": "P", "Content-Type": "application/json"}
        start = date.today()
        for rights in ("03", "75"):
            summary = probe(request, headers, start, start + timedelta(days=30), rights)
            print(json.dumps(summary, ensure_ascii=False))
            time.sleep(1)
        return 0
    except HTTPError as exc:
        print("HTTP status:", exc.code, "(no response body shown)")
    except (URLError, TimeoutError, ValueError, TypeError, KeyError) as exc:
        print("Probe failed:", type(exc).__name__, "(no credentials or response shown)")
    return 1

if __name__ == "__main__":
    sys.exit(main())
