"""Zero-cost Automated Daily Traffic & SEO Digest Engine.

Pulls fresh daily highlights from 4 keyless US government APIs and generates:
  - docs/index.html (SEO static site for GitHub Pages)
  - docs/feed.xml   (RSS feed for aggregators & automation readers)
  - digests/YYYY-MM-DD.md (archival daily Markdown digest)
  - README.md       (live GitHub storefront linking straight to all 4 Apify Actors)
"""

from __future__ import annotations

import html
import json
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
DOCS_DIR = ROOT / "docs"
DIGESTS_DIR = ROOT / "digests"
UA = "PublicDataDiffDigest/1.1 (jonathan6036@gmail.com; https://apify.com/gdz)"

ACTORS = {
    "form_d": {
        "name": "SEC Form D Funding Diff & Entity Monitor",
        "url": "https://apify.com/gdz/sec-form-d-funding-diff-monitor",
        "price": "from $0.015/check + $0.01–$0.07/enriched filing",
        "mcp_id": "gdz/sec-form-d-funding-diff-monitor",
    },
    "govcon": {
        "name": "GovCon Recompete & Federal Contract Intel",
        "url": "https://apify.com/gdz/govcon-recompete-award-monitor",
        "price": "from $0.015/check + $0.01–$0.075/contract",
        "mcp_id": "gdz/govcon-recompete-award-monitor",
    },
    "sec_8k": {
        "name": "SEC 8-K Executive, M&A & Material Contract Monitor",
        "url": "https://apify.com/gdz/sec-8k-material-events-monitor",
        "price": "from $0.015/check + $0.01–$0.065/event",
        "mcp_id": "gdz/sec-8k-material-events-monitor",
    },
    "us_ip": {
        "name": "US IP, Trademark & Patent Docket Monitor",
        "url": "https://apify.com/gdz/us-ip-trademark-patent-monitor",
        "price": "from $0.015/check + $0.01–$0.065/notice",
        "mcp_id": "gdz/us-ip-trademark-patent-monitor",
    },
    "form_4": {
        "name": "SEC Form 4 Insider Cluster Buy & Sell Monitor",
        "url": "https://apify.com/gdz/sec-form-4-insider-cluster-monitor",
        "price": "from $0.015/check + $0.01–$0.065/trade",
        "mcp_id": "gdz/sec-form-4-insider-cluster-monitor",
    },
    "fda": {
        "name": "FDA Recalls, Drug Shortages & 510(k) Monitor",
        "url": "https://apify.com/gdz/fda-recalls-shortages-510k-monitor",
        "price": "from $0.015/check + $0.01–$0.065/record",
        "mcp_id": "gdz/fda-recalls-shortages-510k-monitor",
    },
}


def get_json(url: str, method: str = "GET", body: dict[str, Any] | None = None) -> dict[str, Any]:
    hdrs = {"User-Agent": UA}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_daily_previews() -> dict[str, list[dict[str, str]]]:
    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    d3 = (now - timedelta(days=3)).strftime("%Y-%m-%d")
    d30 = (now - timedelta(days=30)).strftime("%Y-%m-%d")

    out: dict[str, list[dict[str, str]]] = {"form_d": [], "sec_8k": [], "govcon": [], "us_ip": [], "form_4": [], "fda": []}

    # 1. SEC Form D / D/A (query forms=D which returns both D and D/A on EFTS)
    try:
        u = f"https://efts.sec.gov/LATEST/search-index?forms=D&dateRange=custom&startdt={d3}&enddt={today}&from=0"
        for h in ((get_json(u).get("hits") or {}).get("hits") or [])[:5]:
            s = h["_source"]
            out["form_d"].append(
                {
                    "date": s.get("file_date", today),
                    "title": (s.get("display_names") or ["Private Issuer"])[0],
                    "meta": f"Form {s.get('form', 'D')} • {s.get('biz_locations', ['US'])[0] if s.get('biz_locations') else 'US'}",
                }
            )
    except Exception:
        pass

    # 2. SEC 8-K C-suite / M&A / Contracts
    try:
        u = f"https://efts.sec.gov/LATEST/search-index?forms=8-K&dateRange=custom&startdt={d3}&enddt={today}&q=%225.02%22&from=0"
        for h in ((get_json(u).get("hits") or {}).get("hits") or []):
            s = h["_source"]
            if str(s.get("form") or "").upper() != "8-K":
                continue
            out["sec_8k"].append(
                {
                    "date": s.get("file_date", today),
                    "title": (s.get("display_names") or ["Public Issuer"])[0],
                    "meta": f"Items {', '.join(s.get('items') or ['8-K'])}",
                }
            )
            if len(out["sec_8k"]) >= 5:
                break
    except Exception:
        pass

    # 3. USASpending GovCon Awards (active mid-market contracts with End Date >= today)
    try:
        d = get_json(
            "https://api.usaspending.gov/api/v2/search/spending_by_award/",
            method="POST",
            body={
                "fields": ["Award ID", "Recipient Name", "Award Amount", "End Date", "Awarding Agency"],
                "filters": {
                    "time_period": [{"start_date": d30, "end_date": today}],
                    "award_type_codes": ["A", "B", "C", "D"],
                    "award_amounts": [{"lower_bound": 250000, "upper_bound": 25000000}],
                },
                "limit": 30,
                "page": 1,
                "sort": "Award Amount",
                "order": "desc",
            },
        )
        for r in d.get("results") or []:
            end_dt = str(r.get("End Date") or "")[:10]
            if not end_dt or end_dt < today:
                continue
            amt = float(r.get("Award Amount") or 0)
            out["govcon"].append(
                {
                    "date": end_dt,
                    "title": f"{r.get('Recipient Name')} ({r.get('Awarding Agency')})",
                    "meta": f"${amt:,.0f} • Ends {end_dt}",
                }
            )
            if len(out["govcon"]) >= 5:
                break
    except Exception:
        pass

    # 4. Federal Register USPTO / USITC Section 337 IP Notices (strictly excluding AD/CVD duty cases)
    try:
        u = "https://www.federalregister.gov/api/v1/documents.json?conditions[agencies][]=patent-and-trademark-office&conditions[agencies][]=international-trade-commission&order=newest&per_page=25"
        for doc in get_json(u).get("results") or []:
            slugs = {str(a.get("slug") or "").lower() for a in (doc.get("agencies") or [])}
            title = str(doc.get("title") or "")
            comb = f"{title} {doc.get('abstract') or ''}".lower()
            if "patent-and-trademark-office" not in slugs:
                if any(t in comb for t in ("antidumping", "countervailing", "five-year review", "sunset review")) and "337" not in comb:
                    continue
                if "337" not in comb and not title.startswith("Certain "):
                    continue
            out["us_ip"].append(
                {
                    "date": doc.get("publication_date", today),
                    "title": title[:110] or "IP Notice",
                    "meta": doc.get("type", "Notice"),
                }
            )
            if len(out["us_ip"]) >= 5:
                break
    except Exception:
        pass

    # 5. SEC Form 4 Insider Filings
    try:
        u = f"https://efts.sec.gov/LATEST/search-index?forms=4&dateRange=custom&startdt={d3}&enddt={today}&from=0"
        for h in ((get_json(u).get("hits") or {}).get("hits") or [])[:5]:
            s = h["_source"]
            out["form_4"].append(
                {
                    "date": s.get("file_date", today),
                    "title": (s.get("display_names") or ["Insider Filing"])[0],
                    "meta": f"Form 4 • Accession {s.get('adsh', '')}",
                }
            )
    except Exception:
        pass

    # 6. openFDA Recalls & Shortages
    try:
        for r in (get_json("https://api.fda.gov/drug/enforcement.json?limit=5&sort=report_date:desc").get("results") or [])[:5]:
            rd = str(r.get("report_date") or "")
            iso_rd = f"{rd[:4]}-{rd[4:6]}-{rd[6:8]}" if (len(rd) == 8 and rd.isdigit()) else today
            out["fda"].append(
                {
                    "date": iso_rd,
                    "title": f"{r.get('recalling_firm')} — {str(r.get('product_description') or '')[:80]}",
                    "meta": f"{r.get('classification') or 'Recall'} • {r.get('status') or 'Ongoing'}",
                }
            )
    except Exception:
        pass

    return out


def render_markdown(today: str, data: dict[str, list[dict[str, str]]]) -> str:
    lines = [
        f"# Daily US Public-Registry Filings Digest ({today})",
        "",
        "Automated daily preview of live **SEC Form D private raises**, **SEC 8-K corporate events**, **USASpending GovCon recompete contracts**, **USPTO/USITC Section 337 IP notices**, **SEC Form 4 insider filings**, and **openFDA recalls & shortages**.",
        "",
        "Use the full **Apify API / MCP / n8n Actors** below for historical amendment diffs, GLEIF LEI & OFAC name-overlap checks, contract burn rates, and AI structured summaries.",
        "",
        "## Live API & MCP Tools (Pay-Per-Event, Zero Subscriptions)",
        "| Tool | Best For | Live Endpoint |",
        "| :--- | :--- | :--- |",
    ]
    for key, info in ACTORS.items():
        lines.append(f"| **{info['name']}** | `{info['mcp_id']}` | [Open on Apify Store]({info['url']}) |")
    lines.append("")

    sections = [
        ("form_d", "1. Latest SEC Form D / D/A Private Capital Raises"),
        ("sec_8k", "2. Latest SEC 8-K Executive & Material Corporate Events"),
        ("govcon", "3. Mid-Market Federal Contracts ($250k–$25M) & Recompete Dates"),
        ("us_ip", "4. Latest USPTO & USITC Section 337 IP Notices"),
        ("form_4", "5. Latest SEC Form 4 Insider Ownership Filings"),
        ("fda", "6. Latest FDA Recalls, Drug Shortages & 510(k) Clearances"),
    ]
    for key, heading in sections:
        info = ACTORS[key]
        lines.append(f"## {heading}")
        for row in data.get(key) or []:
            lines.append(f"- **{row['date']}** — {row['title']} *({row['meta']})*")
        lines.append(f"\n-> **Get full enriched JSON + AI briefs via API / MCP / n8n:** [{info['name']}]({info['url']})\n")

    lines.append("---")
    lines.append(
        "*Independent public-registry preview; not affiliated with or endorsed by the SEC, GSA/USASpending, USPTO, USITC, or FDA. "
        "Informational only — not investment, legal, compliance, or medical advice. "
        "Do not rely on openFDA to make decisions regarding medical care; always speak to your health provider about FDA-regulated products. "
        "Contact: jonathan6036@gmail.com.*"
    )
    return "\n".join(lines) + "\n"


def render_html(today: str, data: dict[str, list[dict[str, str]]]) -> str:
    cards = []
    sections = [
        ("form_d", "SEC Form D Private Raises & Amendment Diffs"),
        ("sec_8k", "SEC 8-K C-Suite, M&A & Material Contracts"),
        ("govcon", "GovCon Federal Awards & Recompete Countdowns"),
        ("us_ip", "USPTO & USITC Section 337 IP Docket Notices"),
        ("form_4", "SEC Form 4 Insider Filings & Cluster Activity"),
        ("fda", "FDA Recalls, Drug Shortages & 510(k) MedTech"),
    ]
    for key, heading in sections:
        info = ACTORS[key]
        lis = "".join(
            f"<li><span class='dt'>{html.escape(r['date'])}</span> <strong>{html.escape(r['title'])}</strong> <span class='meta'>({html.escape(r['meta'])})</span></li>"
            for r in (data.get(key) or [])
        )
        cards.append(
            f"""
            <section class="card">
              <h2>{html.escape(heading)}</h2>
              <ul>{lis or '<li>No new items in window.</li>'}</ul>
              <a class="cta" href="{info['url']}" target="_blank" rel="noopener">Run Full Enriched API / MCP Tool &rarr;</a>
            </section>
            """
        )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Daily US Public-Registry Filings Digest — SEC, GovCon, US IP &amp; FDA ({today})</title>
  <meta name="description" content="Automated daily previews of SEC Form D private raises, SEC 8-K corporate filings, USASpending GovCon recompetes, USPTO/USITC Section 337 IP notices, SEC Form 4 filings, and openFDA updates." />
  <link rel="alternate" type="application/rss+xml" title="Daily Public-Registry Filings RSS" href="./feed.xml" />
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; background: #0b1020; color: #e8ecf3; margin: 0; padding: 2rem 1rem; line-height: 1.5; }}
    .wrap {{ max-width: 960px; margin: 0 auto; }}
    h1 {{ font-size: 1.9rem; margin-bottom: 0.4rem; }}
    .sub {{ color: #9aa7c0; margin-bottom: 2rem; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 1.25rem; }}
    .card {{ background: #141b33; border: 1px solid #243055; border-radius: 12px; padding: 1.25rem; }}
    .card h2 {{ font-size: 1.1rem; margin-top: 0; color: #7dd3fc; }}
    ul {{ padding-left: 1.1rem; }}
    li {{ margin-bottom: 0.65rem; font-size: 0.92rem; }}
    .dt {{ color: #94a3b8; font-family: monospace; }}
    .meta {{ color: #94a3b8; }}
    .cta {{ display: inline-block; margin-top: 0.6rem; background: #2563eb; color: #fff; text-decoration: none; padding: 0.5rem 0.9rem; border-radius: 8px; font-weight: 600; font-size: 0.9rem; }}
    .cta:hover {{ background: #1d4ed8; }}
    footer {{ margin-top: 2rem; color: #64748b; font-size: 0.82rem; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>Daily US Public-Registry Filings Digest</h1>
    <p class="sub">Updated automatically on <strong>{today} UTC</strong> • Powered by keyless government APIs + Pay-Per-Event Apify / MCP / n8n tools</p>
    <div class="grid">{"".join(cards)}</div>
    <footer>Independent public-registry previews; not affiliated with SEC, GSA/USASpending, USPTO, USITC, or FDA. Not legal, investment, or medical advice. Do not rely on openFDA to make decisions regarding medical care. Contact: jonathan6036@gmail.com. <a href="./feed.xml" style="color:#7dd3fc">RSS Feed</a></footer>
  </div>
</body>
</html>
"""


def render_rss(today: str, data: dict[str, list[dict[str, str]]]) -> str:
    pub_date = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    items_xml = []
    for key, rows in data.items():
        info = ACTORS[key]
        for r in rows[:3]:
            items_xml.append(
                f"""    <item>
      <title>{html.escape(f"[{info['name']}] {r['title']}")}</title>
      <link>{html.escape(info['url'])}</link>
      <description>{html.escape(f"{r['date']} — {r['meta']}. Full enriched JSON + AI brief available via Apify/MCP.")}</description>
      <pubDate>{pub_date}</pubDate>
    </item>"""
            )
    return f"""<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0">
  <channel>
    <title>Daily US Public-Registry Filings Digest</title>
    <link>https://apify.com/gdz</link>
    <description>Daily previews of SEC Form D raises, SEC 8-K events, GovCon recompetes, USPTO/USITC Section 337 IP notices, Form 4 filings, and openFDA updates.</description>
    <lastBuildDate>{pub_date}</lastBuildDate>
{chr(10).join(items_xml)}
  </channel>
</rss>
"""


def main() -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    DIGESTS_DIR.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    data = fetch_daily_previews()

    md = render_markdown(today, data)
    (DIGESTS_DIR / f"{today}.md").write_text(md, encoding="utf-8")
    (ROOT / "README.md").write_text(md, encoding="utf-8")
    (DOCS_DIR / "index.html").write_text(render_html(today, data), encoding="utf-8")
    (DOCS_DIR / "feed.xml").write_text(render_rss(today, data), encoding="utf-8")

    site_base = "https://ponsukedev.github.io/us-public-registry-daily-digest"
    (DOCS_DIR / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {site_base}/sitemap.xml\n",
        encoding="utf-8",
    )
    (DOCS_DIR / "sitemap.xml").write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>{site_base}/</loc><lastmod>{today}</lastmod><changefreq>daily</changefreq><priority>1.0</priority></url>
  <url><loc>{site_base}/feed.xml</loc><lastmod>{today}</lastmod><changefreq>daily</changefreq><priority>0.8</priority></url>
</urlset>
""",
        encoding="utf-8",
    )

    counts = {k: len(v) for k, v in data.items()}
    print(f"Generated daily SEO site, RSS feed, sitemap, and Markdown digest for {today}: {counts}")


if __name__ == "__main__":
    main()
