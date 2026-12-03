"""
fetch_msp.py
============
Download the DES "Minimum Support Price (Marketing Season-wise)" statement (desagri.gov.in) into sources/,
so its values can be read and saved in msp_official.json with the statement's "as on" date.

    python3 fetch_msp.py            # the file_url in msp_official.json
    python3 fetch_msp.py <pdf url>  # another statement file

Values are typed into msp_official.json by hand after reading the PDF (no PDF library is needed); the chat
never states an MSP that is not saved there. Each attempt is logged in msp_official.json.
"""

import json
import sys
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "msp_official.json"
OUT_DIR = ROOT / "sources"


def main(url: str | None = None) -> int:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    st = data["msp"]["statement"]
    url = url or st["file_url"]
    OUT_DIR.mkdir(exist_ok=True)
    out = OUT_DIR / Path(url).name
    try:
        r = requests.get(url, timeout=60, headers={"User-Agent": "Mozilla/5.0 (AgriArbitrage student project)"})
        r.raise_for_status()
        if not r.content.startswith(b"%PDF"):
            raise ValueError("the response is not a PDF")
        out.write_bytes(r.content)
        result = f"saved {out.relative_to(ROOT)} ({len(r.content):,} bytes)"
        ok = True
    except Exception as e:
        result, ok = f"failed: {e}", False
    st.setdefault("download_attempts", []).append({"date": date.today().isoformat(), "url": url, "result": result})
    DATA.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(result)
    if ok:
        print("Next: read the statement, add each crop to msp_official.json (msp_rs_qtl, season, source, "
              "from_des_statement: true) and set statement.as_on and statement.downloaded.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else None))
