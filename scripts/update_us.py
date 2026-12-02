"""Refresh the public S&P 500 membership list; no fabricated quotes or dividend dates."""
import json
import os
from datetime import date
from urllib.error import HTTPError, URLError
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from lxml import html

URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
SEC_FRAMES = "https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD-per-shares/{period}.json"
OUTPUT = Path(__file__).resolve().parents[1] / "data/sp500.json"

def dividend_evidence():
    """Public SEC XBRL frames: historical declared/paid cash dividends, not future payouts."""
    evidence = {}
    fetched = 0
    year = date.today().year - 1
    for tag in ("CommonStockDividendsPerShareCashPaid", "CommonStockDividendsPerShareDeclared"):
        for period in (f"CY{year}", f"CY{year + 1}Q3", f"CY{year + 1}Q2", f"CY{year + 1}Q1"):
            url = SEC_FRAMES.format(tag=tag, period=period)
            req = Request(url, headers={
                "User-Agent": os.environ.get("SEC_USER_AGENT", "DividendAlert contact admin@github.com"),
                "Accept": "application/json",
            })
            try:
                with urlopen(req, timeout=30) as response:
                    payload = json.load(response)
            except (HTTPError, URLError, TimeoutError, ValueError) as exc:
                print(f"SEC 배당 자료 조회 불가 {tag} {period}: {type(exc).__name__}")
                continue
            fetched += 1
            for item in payload.get("data", []):
                try:
                    amount = float(item.get("val", 0))
                    cik = str(int(item["cik"])).zfill(10)
                except (ValueError, TypeError, KeyError):
                    continue
                if amount <= 0:
                    continue
                filing = item.get("filed", "")
                existing = evidence.get(cik)
                if existing is None or filing > existing["filed"]:
                    evidence[cik] = {
                        "period": period, "filed": filing,
                        "tag": tag, "amount": amount, "source": url,
                    }
    return evidence, fetched

def main():
    request = Request(URL, headers={"User-Agent": "DividendAlert/1.0 (public constituent index; GitHub Pages)"})
    with urlopen(request, timeout=40) as response:
        doc = html.fromstring(response.read())
    tables = doc.xpath('//table[@id="constituents"]')
    if not tables:
        raise RuntimeError("S&P 500 구성종목 표를 찾지 못했습니다. 이전 자료를 유지합니다.")
    rows = []
    for tr in tables[0].xpath(".//tr[td]"):
        cells = tr.xpath("./td")
        if len(cells) < 8:
            continue
        values = [" ".join(c.itertext()).strip() for c in cells]
        ticker = values[0].replace(".", "-").strip()
        if not ticker or not ticker[0].isalpha():
            continue
        rows.append({
            "ticker": ticker,
            "name": values[1],
            "sector": values[2],
            "subIndustry": values[3],
            "headquarters": values[4],
            "dateAdded": values[5],
            "cik": values[6].zfill(10),
            "founded": values[7],
        })
    if not 490 <= len(rows) <= 530:
        raise RuntimeError(f"구성종목 수 비정상: {len(rows)}. 이전 자료를 유지합니다.")
    if len({r["ticker"] for r in rows}) != len(rows):
        raise RuntimeError("티커 중복이 발견됐습니다. 이전 자료를 유지합니다.")
    prior = {}
    if OUTPUT.exists():
        try:
            prior = json.loads(OUTPUT.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    evidence, fetched = dividend_evidence()
    if fetched == 0:
        # Never turn a failed source request into a claim that every company stopped paying.
        print("::warning::SEC 배당 공시 수집 실패: 이전 검증 결과 유지")
        for stock in rows:
            previous = next((x for x in prior.get("stocks", []) if x.get("cik") == stock["cik"]), {})
            if previous.get("dividendEvidence"):
                stock["dividendEvidence"] = previous["dividendEvidence"]
    else:
        for stock in rows:
            if stock["cik"] in evidence:
                stock["dividendEvidence"] = evidence[stock["cik"]]
    if fetched == 0 and not any(x.get("dividendEvidence") for x in rows):
        raise RuntimeError("SEC 배당 공시 데이터 수집 실패: 확인된 배당주가 없어 기존 파일을 보존합니다.")
    payload = {
        "updated": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "source": URL,
        "sourceType": "public reference; not official S&P index license",
        "count": len(rows),
        "stocks": sorted(rows, key=lambda x: x["ticker"]),
        "marketDataStatus": "notConnected",
        "dividendDataStatus": "verifiedHistorical" if fetched else "sourceUnavailable",
        "dividendEvidenceCount": sum(bool(x.get("dividendEvidence")) for x in rows),
        "dividendEvidenceCheckedAt": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds") if fetched else prior.get("dividendEvidenceCheckedAt")
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"S&P 500 구성종목 {len(rows)}개 갱신 완료")

if __name__ == "__main__":
    main()
