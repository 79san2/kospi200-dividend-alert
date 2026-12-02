"""Refresh the public S&P 500 membership list; no fabricated quotes or dividend dates."""
import json
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from lxml import html

URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
OUTPUT = Path(__file__).resolve().parents[1] / "data/sp500.json"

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
    payload = {
        "updated": datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "source": URL,
        "sourceType": "public reference; not official S&P index license",
        "count": len(rows),
        "stocks": sorted(rows, key=lambda x: x["ticker"]),
        "marketDataStatus": "notConnected",
        "dividendDataStatus": "notConnected"
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"S&P 500 구성종목 {len(rows)}개 갱신 완료")

if __name__ == "__main__":
    main()
