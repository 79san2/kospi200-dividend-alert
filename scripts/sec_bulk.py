"""SEC Financial Statement Data Sets: annual consolidated facts, never forecasts.
Source: https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets
One official archive per run. No credentials or raw archives committed.
"""
import csv
import io
import json
import math
import re
import time
import os
import tempfile
import zipfile
from datetime import date, datetime, timedelta
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = "https://www.sec.gov/files/dera/data/financial-statement-data-sets/"
TAGS = {"OperatingIncomeLoss": "operatingIncome", "NetIncomeLoss": "netIncome",
        "RevenueFromContractWithCustomerExcludingAssessedTax": "revenue",
        "PaymentsForRepurchaseOfCommonStock": "buybacks",
        "PaymentsOfDividendsCommonStock": "cashDividends"}
MAX_BYTES = 160 * 1024 * 1024

def rows(z, name):
    with z.open(name) as raw, io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f, delimiter="\t")

def parse_archive(z, ciks, source, today):
    subs = {}
    for row in rows(z, "sub.txt"):
        try:
            cik = str(int(row["cik"])).zfill(10)
            filed = datetime.strptime(row["filed"], "%Y%m%d").date()
            end = datetime.strptime(row["period"], "%Y%m%d").date()
            if (cik in ciks and row["form"] in ("10-K", "10-K/A", "20-F", "20-F/A")
                    and row["fp"] == "FY" and end <= filed <= today):
                subs[row["adsh"]] = (cik, filed, end)
        except (ValueError, KeyError, TypeError):
            continue
    output = {}
    conflicts = set()
    for row in rows(z, "num.txt"):
        if row.get("adsh") not in subs or row.get("tag") not in TAGS:
            continue
        if (row.get("qtrs") != "4" or row.get("uom") != "USD"
                or row.get("coreg", "").strip() or row.get("segments", "").strip()
                or not row.get("version", "").startswith("us-gaap/")):
            continue
        try:
            cik, filed, report_end = subs[row["adsh"]]
            end = datetime.strptime(row["ddate"], "%Y%m%d").date()
            amount = float(row["value"])
            if not math.isfinite(amount) or end > report_end or (report_end-end).days > 1100:
                continue
            metric = TAGS[row["tag"]]
            key = end.isoformat()
            rank = (filed.isoformat(), row["adsh"])
            bucket = output.setdefault(cik, {}).setdefault(metric, {})
            previous = bucket.get(key)
            if previous and rank < (previous["filed"], previous["accession"]):
                continue
            identity = (cik, metric, key, rank)
            if identity in conflicts:
                continue
            if previous and rank == (previous["filed"], previous["accession"]) and amount != previous["amount"]:
                conflicts.add(identity)
                bucket.pop(key, None)
                continue
            bucket[key] = {"amount": amount, "end": key, "filed": rank[0],
                           "accession": rank[1], "source": source, "currency": "USD",
                           "tag": row["tag"], "quarters": 4}
        except (ValueError, KeyError, TypeError):
            continue
    return output

def quarter_candidates(today):
    q = today.year * 4 + (today.month - 1)//3
    return [f"{n//4}q{n%4+1}" for n in range(q-1, q-5, -1)]

def merge_facts(old, new):
    merged = {k: dict(v) for k,v in (old or {}).items() if k in TAGS.values()}
    for metric, facts in new.items():
        bucket = merged.setdefault(metric, {})
        for end, fact in facts.items():
            prior = bucket.get(end)
            if prior is None or (fact["filed"], fact["accession"]) >= (prior["filed"], prior["accession"]):
                bucket[end] = fact
    return {k: dict(sorted(v.items())[-5:]) for k,v in merged.items() if v}

def collect(ciks, previous_status, today=None):
    today = today or datetime.now(ZoneInfo("America/New_York")).date()
    status = dict(previous_status or {})
    attempts = dict(status.get("attempts") or {})
    candidates = quarter_candidates(today)
    # Rotate one archive per run; retry failed archives after seven days.
    eligible = []
    for q in candidates:
        last = attempts.get(q, {})
        try:
            age = (today - date.fromisoformat(last.get("date", ""))).days
        except ValueError:
            age = 999
        if age >= (30 if last.get("ok") else 7):
            eligible.append(q)
    if not eligible:
        return {}, status
    q = eligible[0]
    url = ROOT + q + ".zip"
    try:
        req = Request(url, headers={"User-Agent": os.environ.get("SEC_USER_AGENT") or "DividendAlert (https://github.com/79san2/kospi200-dividend-alert)",
                                    "Accept": "application/zip"})
        with tempfile.TemporaryFile() as tmp, urlopen(req, timeout=60) as response:
            size = 0
            while True:
                chunk = response.read(1024*1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("archive exceeds size limit")
                tmp.write(chunk)
            tmp.seek(0)
            with zipfile.ZipFile(tmp) as z:
                facts = parse_archive(z, ciks, url, today)
        count = sum(bool(any(v.values())) for v in facts.values())
        if not count:
            raise ValueError("no matching annual facts")
        attempts[q] = {"date": today.isoformat(), "ok": True, "companies": count}
        status.update(lastSuccess=today.isoformat(), lastArchive=q)
        print(f"SEC bulk {q}: {count} companies with annual facts")
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, csv.Error) as exc:
        attempts[q] = {"date": today.isoformat(), "ok": False, "error": type(exc).__name__}
        http_status = getattr(exc, "code", None)
        if isinstance(http_status, int):
            attempts[q]["httpStatus"] = http_status
        # Report the actual failed official endpoint without exposing request headers.
        attempts[q]["source"] = url
        print(f"::warning::SEC bulk {q}: {type(exc).__name__} HTTP {getattr(exc, 'code', '-')}; preserve previous facts")
        facts = {}
    status["attempts"] = {k:v for k,v in attempts.items() if k in candidates}
    return facts, status

def self_test():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("sub.txt", "adsh\tcik\tform\tfp\tfiled\tperiod\nA\t1\t10-K\tFY\t20260201\t20251231\n")
        z.writestr("num.txt", "adsh\ttag\tversion\tddate\tqtrs\tuom\tcoreg\tsegments\tvalue\n"
          "A\tOperatingIncomeLoss\tus-gaap/2025\t20251231\t4\tUSD\t\t\t100\n"
          "A\tOperatingIncomeLoss\tus-gaap/2025\t20241231\t4\tUSD\t\t\t80\n"
          "A\tOperatingIncomeLoss\tus-gaap/2025\t20251231\t1\tUSD\t\t\t900\n"
          "A\tOperatingIncomeLoss\tus-gaap/2025\t20251231\t4\tUSD\t\tsegment\t999\n"
          "A\tNetIncomeLoss\tus-gaap/2025\t20251231\t4\tEUR\t\t\t999\n"
          "A\tPaymentsForRepurchaseOfCommonStock\tus-gaap/2025\t20251231\t4\tUSD\t\t\t25\n")
    buf.seek(0)
    with zipfile.ZipFile(buf) as z:
        result = parse_archive(z, {"0000000001"}, ROOT+"2026q1.zip", date(2026,12,16))
    facts = result["0000000001"]
    assert facts["operatingIncome"]["2025-12-31"]["amount"] == 100
    assert facts["operatingIncome"]["2024-12-31"]["amount"] == 80
    assert "netIncome" not in facts and facts["buybacks"]["2025-12-31"]["amount"] == 25
    assert merge_facts(facts, {}) == facts
    assert quarter_candidates(date(2026,12,16)) == ["2026q3","2026q2","2026q1","2025q4"]
    print("SEC bulk offline self-test passed")


COMPANYFACTS = "https://data.sec.gov/api/xbrl/companyfacts/CIK"
COMPANYFACTS_LIMIT = 5
COMPANYFACTS_MAX_BYTES = 32 * 1024 * 1024


def parse_companyfacts(payload, cik, today):
    """Only annual, entity-wide, USD facts from filed annual reports."""
    if str(int(payload["cik"])).zfill(10) != cik:
        raise ValueError("CIK mismatch")
    source = COMPANYFACTS + cik + ".json"
    output = {}
    for tag, metric in TAGS.items():
        candidates = {}
        rows = payload.get("facts", {}).get("us-gaap", {}).get(tag, {}).get("units", {}).get("USD", [])
        for row in rows:
            try:
                if row["form"] not in ("10-K", "10-K/A", "20-F", "20-F/A") or row.get("segment"):
                    continue
                start, end, filed = (date.fromisoformat(row[k]) for k in ("start", "end", "filed"))
                if not 350 <= (end-start).days <= 380 or not end <= filed <= today:
                    continue
                if (today-end).days > 2200:
                    continue
                accession = row["accn"]
                if not isinstance(accession, str) or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession):
                    continue
                amount = row["val"]
                if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not math.isfinite(amount):
                    continue
                key = end.isoformat()
                rank = (filed.isoformat(), accession)
                candidates.setdefault(key, {}).setdefault(rank, set()).add(amount)
            except (KeyError, ValueError, TypeError, OverflowError):
                continue
        for key, versions in candidates.items():
            rank = max(versions)
            values = versions[rank]
            # Conflicting values in the most recent filing are not a verified fact.
            if len(values) != 1:
                continue
            output.setdefault(metric, {})[key] = {
                "amount": next(iter(values)), "end": key, "filed": rank[0],
                "accession": rank[1], "source": source, "currency": "USD",
                "tag": tag, "quarters": 4}
    return {metric: dict(sorted(values.items())[-5:]) for metric, values in output.items()}


def collect_companyfacts(ciks, previous_status, today=None):
    today = today or datetime.now(ZoneInfo("America/New_York")).date()
    status = dict(previous_status or {})
    attempts = {k:v for k,v in (status.get("attempts") or {}).items() if k in ciks}
    if status.get("blockedUntil", "") > today.isoformat():
        return {}, status
    def age(cik):
        try:
            return (today - date.fromisoformat(attempts[cik]["date"])).days
        except (KeyError, ValueError, TypeError):
            return 9999
    eligible = sorted((c for c in ciks if re.fullmatch(r"\d{10}", c)
                       and age(c) >= (30 if attempts.get(c, {}).get("ok") else 7)),
                      key=lambda c: (-age(c), c))
    facts = {}
    for cik in eligible[:COMPANYFACTS_LIMIT]:
        url = COMPANYFACTS + cik + ".json"
        try:
            req = Request(url, headers={"User-Agent": os.environ.get("SEC_USER_AGENT") or
                          "DividendAlert (https://github.com/79san2/kospi200-dividend-alert)",
                          "Accept": "application/json"})
            with urlopen(req, timeout=25) as response:
                raw = response.read(COMPANYFACTS_MAX_BYTES + 1)
            if len(raw) > COMPANYFACTS_MAX_BYTES:
                raise ValueError("companyfacts exceeds size limit")
            result = parse_companyfacts(json.loads(raw), cik, today)
            if result:
                facts[cik] = result
                status["lastSuccess"] = today.isoformat()
            attempts[cik] = {"date": today.isoformat(), "ok": bool(result), "source": url}
        except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
            http = getattr(exc, "code", None)
            attempts[cik] = {"date": today.isoformat(), "ok": False,
                             "error": type(exc).__name__, "source": url}
            if isinstance(http, int):
                attempts[cik]["httpStatus"] = http
            if http in (403, 429):
                status["blockedUntil"] = (today + timedelta(days=7)).isoformat()
                print(f"::warning::SEC companyfacts HTTP {http}; stop requests for seven days")
                break
        time.sleep(1)
    status["attempts"] = attempts
    print(f"SEC companyfacts: {len(facts)} companies with annual facts")
    return facts, status


def companyfacts_self_test():
    row = {"form":"10-K", "start":"2025-01-01", "end":"2025-12-31",
           "filed":"2026-02-01", "accn":"0000000001-26-000001", "val":100}
    payload = {"cik":1, "facts":{"us-gaap":{"OperatingIncomeLoss":{"units":{"USD":[
        row, dict(row, start="2025-10-01", val=900),
        dict(row, form="10-Q", val=800), dict(row, filed="2027-02-01", val=700),
        dict(row, segment={"a":"b"}, val=600)]}}}}}
    today = date(2026,12,16)
    facts = parse_companyfacts(payload, "0000000001", today)
    assert facts["operatingIncome"]["2025-12-31"]["amount"] == 100
    assert facts["operatingIncome"]["2025-12-31"]["source"].endswith("CIK0000000001.json")
    payload["facts"]["us-gaap"]["OperatingIncomeLoss"]["units"]["USD"].append(dict(row, val=200))
    assert not parse_companyfacts(payload, "0000000001", today)
    try:
        parse_companyfacts(payload, "0000000002", today)
    except ValueError:
        pass
    else:
        raise AssertionError("CIK mismatch accepted")
    print("SEC companyfacts offline self-test passed")

if __name__ == "__main__":
    self_test()
    companyfacts_self_test()
