"""Live layer: today's rand exchange rates (European Central Bank reference rates via Frankfurter).

Many Cape Town guests think in dollars, euros and pounds, so prices in the app can be shown in
their currencies. Appends to a history file so rate moves can be tracked.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

URL = "https://api.frankfurter.dev/v1/latest?base=ZAR&symbols=USD,EUR,GBP"


def main(path: Path):
    req = urllib.request.Request(URL, headers={"User-Agent": "cape-town-short-stay-platform"})
    data = json.loads(urllib.request.urlopen(req, timeout=60).read())
    rates = {"date": data["date"], **{k: round(v, 6) for k, v in data["rates"].items()}}
    history = json.loads(path.read_text()) if path.exists() else []
    history = [r for r in history if r["date"] != rates["date"]] + [rates]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sorted(history, key=lambda r: r["date"]), indent=1))
    print(json.dumps(rates))


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "docs/data/fx.json"))
