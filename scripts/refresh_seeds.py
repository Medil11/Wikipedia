"""Rebuild dbt/seeds/non_article_prefixes.csv and main_pages.csv from Wikipedia's own site info."""
import csv
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from wiki_trends.ingest import LANGS, ROOT, USER_AGENT

prefixes, main_pages = set(), []
for lang in LANGS:
    r = requests.get(
        f"https://{lang}.wikipedia.org/w/api.php",
        params={"action": "query", "meta": "siteinfo", "format": "json", "formatversion": 2,
                "siprop": "general|namespaces|namespacealiases"},
        headers={"User-Agent": USER_AGENT}, timeout=30,
    )
    r.raise_for_status()
    q = r.json()["query"]
    main_pages.append((lang, q["general"]["mainpage"].replace(" ", "_")))
    names = [n for ns in q["namespaces"].values() if ns["id"] != 0 for n in (ns["name"], ns.get("canonical"))]
    names += [a["alias"] for a in q["namespacealiases"] if a["id"] != 0]
    prefixes |= {(lang, n.replace(" ", "_").lower()) for n in names if n}

for name, header, rows in [
    ("non_article_prefixes", ("lang", "prefix"), sorted(prefixes)),
    ("main_pages", ("lang", "title"), main_pages),
]:
    with open(ROOT / "dbt" / "seeds" / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f, lineterminator="\n").writerows([header, *rows])
    print(name, len(rows))
