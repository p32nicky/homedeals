"""Scrape fresh Amazon home deals into the DB (no posting). Refills the queue the
reddit poster draws from. Runs in GitHub Actions with DATABASE_URL (cloud DB)."""
import os

_env = os.path.join(os.path.dirname(__file__), ".env")
if os.path.exists(_env):
    for line in open(_env):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

from app.config import get_settings
from app.db import init_db, upsert_products
from app.scraper import scrape_deals


def main():
    s = get_settings()
    init_db(s.db_path)
    print("Scraping Amazon home deals...")
    items = scrape_deals(s.amazon_access_key, s.amazon_secret_key, s.amazon_associate_tag)
    print(f"Scraped {len(items)} products")
    if items:
        inserted = upsert_products(s.db_path, items)
        print(f"Inserted {inserted} NEW products into the queue.")
    else:
        print("Scraped 0 — Amazon likely blocked the runner IP (datacenter). "
              "Needs a home-IP scrape or a proxy.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
