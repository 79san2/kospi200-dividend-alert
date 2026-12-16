"""SEC Financial Statement Data Sets: annual consolidated facts, never forecasts.
Source: https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets
One official archive per run. No credentials or raw archives committed.
"""
import csv
import io
import json
import math
import os
import tempfile
import zipfile
from datetime import date, datetime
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

if __name__ == "__main__":
    self_test()
