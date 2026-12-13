"""
Post new products to Reddit r/AmazonDealsHome via PRAW.
"""
import logging
import os
import time

logger = logging.getLogger(__name__)

CLIENT_ID     = os.environ.get("REDDIT_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("REDDIT_CLIENT_SECRET", "")
USERNAME      = os.environ.get("REDDIT_USERNAME", "")
PASSWORD      = os.environ.get("REDDIT_PASSWORD", "")
# One or more subreddits (comma-separated). Each deal is posted to all of them.
SUBREDDITS    = [s.strip() for s in os.environ.get("REDDIT_SUBREDDIT", "AmazonHomeDealz").split(",") if s.strip()]
# Subreddits that get only the FIRST N deals of the run (gentler cadence for
# newer/smaller subs, e.g. ConvertingDeals at 4/day while mains get the full 8).
LIMITED_SUBS  = [s.strip() for s in os.environ.get("REDDIT_SUBREDDIT_LIMITED", "").split(",") if s.strip()]
LIMITED_COUNT = int(os.environ.get("REDDIT_LIMITED_COUNT", "4"))
# Per-subreddit link-flair template id (some subs require flair on every post).
# Format: REDDIT_FLAIR_MAP="ConvertingDeals:<flair_id>,OtherSub:<id>"
FLAIR_IDS = {}
for _pair in os.environ.get("REDDIT_FLAIR_MAP", "").split(","):
    if ":" in _pair:
        _name, _fid = _pair.split(":", 1)
        FLAIR_IDS[_name.strip()] = _fid.strip()

# Link posts have no body, so the "follow our group" call-to-action goes in a
# first comment on each submission. Override the URL with FOLLOW_URL if needed.
FOLLOW_URL = os.environ.get(
    "FOLLOW_URL", "https://www.facebook.com/groups/7590351997684293?locale=en_US")
FOLLOW_COMMENT = f"Join our group for daily Amazon deals: {FOLLOW_URL}"
# Subreddits that must NOT get the group follow-up comment (case-insensitive).
NO_FOLLOW_SUBS = {s.strip().lower() for s in os.environ.get(
    "NO_FOLLOW_SUBS", "ConvertingDeals").split(",") if s.strip()}
# Instagram follow line, appended to the comment ONLY on the subs listed in
# IG_SUBS (case-insensitive). Default: just r/AmazonDealsHome.
IG_URL = os.environ.get("IG_URL", "https://www.instagram.com/amazonb3stdealz/")
IG_SUBS = {s.strip().lower() for s in os.environ.get(
    "IG_SUBS", "AmazonDealsHome,AmazonHomeDealz").split(",") if s.strip()}
YT_URL = "https://www.youtube.com/@AmazonTrending-e4b"


def _follow_comment_for(sub: str) -> str:
    """Group follow-up comment, plus Instagram and YouTube lines on IG_SUBS."""
    lines = [FOLLOW_COMMENT]
    if sub.lower() in IG_SUBS:
        lines.append(f"Follow us on Instagram for daily Amazon deals: {IG_URL}")
    lines.append(f"Subscribe for video reviews & 24/7 live deal streams: {YT_URL}")
    return "\n\n".join(lines)
# Allow resubmitting the same URL (needed so the ConvertingDeals repost-fallback
# actually posts). Off by default so the main subs never double-post a deal.
RESUBMIT = str(os.environ.get("REDDIT_RESUBMIT", "")).strip().lower() in ("1", "true", "yes", "on")


def _client():
    import praw
    return praw.Reddit(
        client_id=CLIENT_ID, client_secret=CLIENT_SECRET,
        username=USERNAME, password=PASSWORD,
        user_agent=f"homedeals/1.0 by u/{USERNAME}",
        redirect_uri="http://localhost:8080")


def _title_for(p: dict) -> str:
    title = p.get("title", ""); price = p.get("price"); sp = p.get("savings_percent")
    t = title
    if price:
        t = f"{title} ${price:.2f} + Free Shipping - Amazon"
        if sp:
            t = f"{title} ${price:.2f} ({int(sp)}% off) + Free Shipping - Amazon"
    return t[:300]


def _url_for(p: dict) -> str:
    asin = p.get("asin", "")
    return p.get("url") or (f"https://www.amazon.com/dp/{asin}/?tag=nicdav09-20" if asin else "")


def count_recent_posts(sub: str, hours: float = 3.0, limit: int = 25) -> int:
    """How many posts this account made to `sub` in the last `hours` — so a
    caller can respect the sub's flood limit (e.g. 2 posts / 3 hours)."""
    try:
        reddit = _client()
        now = time.time()
        n = 0
        for s in reddit.redditor(USERNAME).submissions.new(limit=limit):
            if s.subreddit.display_name.lower() != sub.lower():
                continue
            if (now - s.created_utc) / 3600 <= hours:
                n += 1
        return n
    except Exception as e:
        logger.warning(f"count_recent_posts failed: {e}")
        return 0


def post_watch_repost(products: list[dict], sub: str, want: int = 1,
                      watch_secs: int = 90, max_attempts: int = 2,
                      on_posted=None) -> list[str]:
    """Post to ONE sub, watch each submission for `watch_secs`, and if the mod
    bot removes it, try the next candidate — until `want` posts are confirmed
    live, or `max_attempts` posts are made (the flood-limit cap), or candidates
    run out. Returns the permalinks that stayed live. `on_posted(asin)` fires
    when a submission is created (use it to record dedup)."""
    try:
        reddit = _client()
    except Exception as e:
        logger.error(f"Reddit login failed: {e}")
        return []
    live, attempts, i = [], 0, 0
    while len(live) < want and attempts < max_attempts and i < len(products):
        p = products[i]; i += 1
        asin = p.get("asin", "")
        try:
            submission = reddit.subreddit(sub).submit(
                title=_title_for(p), url=_url_for(p),
                resubmit=RESUBMIT, flair_id=FLAIR_IDS.get(sub))
        except Exception as e:
            err = str(e)
            if "DUPLICATE" in err or "already been submitted" in err.lower():
                print(f"  {asin} already on sub, skipping"); continue
            logger.error(f"submit failed {asin}: {err}"); continue
        attempts += 1
        if on_posted:
            on_posted(asin)
        if sub.lower() not in NO_FOLLOW_SUBS:
            try:
                submission.reply(_follow_comment_for(sub))
            except Exception:
                pass
        print(f"  posted {asin}; watching {watch_secs}s for removal...")
        time.sleep(watch_secs)
        try:
            submission._fetch()
            removed = getattr(submission, "removed_by_category", None)
        except Exception:
            removed = None
        if removed:
            print(f"  [REMOVED: {removed}] {asin} -> trying next deal")
        else:
            print(f"  [LIVE] {asin} -> {submission.permalink}")
            live.append("https://reddit.com" + submission.permalink)
    return live


def post_products(products: list[dict]) -> int:
    if not products:
        return 0
    try:
        import praw
    except ImportError:
        logger.error("Run: pip install praw")
        return 0

    try:
        reddit = praw.Reddit(
            client_id=CLIENT_ID,
            client_secret=CLIENT_SECRET,
            username=USERNAME,
            password=PASSWORD,
            user_agent=f"homedeals/1.0 by u/{USERNAME}",
            redirect_uri="http://localhost:8080",
        )
    except Exception as e:
        logger.error(f"Reddit login failed: {e}")
        return 0

    posted = 0
    for i, p in enumerate(products):
        asin = p.get("asin", "")
        title = p.get("title", "")
        price = p.get("price")
        savings_pct = p.get("savings_percent")
        # Link directly to the Amazon affiliate URL (homedeals site is retired).
        url = p.get("url") or (f"https://www.amazon.com/dp/{asin}/?tag=nicdav09-20" if asin else "")

        # Build title: match Slickdeals style
        post_title = title
        if price:
            post_title = f"{title} ${price:.2f} + Free Shipping - Amazon"
            if savings_pct:
                post_title = f"{title} ${price:.2f} ({int(savings_pct)}% off) + Free Shipping - Amazon"
        post_title = post_title[:300]

        # Main subs get every deal; limited subs only get the first N.
        subs_for_this = list(SUBREDDITS)
        if i < LIMITED_COUNT:
            subs_for_this += LIMITED_SUBS

        any_ok = False
        for sub in subs_for_this:
            try:
                print(f"[{i+1}/{len(products)}] r/{sub}: {post_title[:55]}")
                submission = reddit.subreddit(sub).submit(
                    title=post_title, url=url, resubmit=RESUBMIT,
                    flair_id=FLAIR_IDS.get(sub))
                # Follow-our-group call-to-action as a first comment, except on
                # subs opted out via NO_FOLLOW_SUBS (e.g. ConvertingDeals).
                if sub.lower() not in NO_FOLLOW_SUBS:
                    try:
                        submission.reply(_follow_comment_for(sub))
                    except Exception as ce:
                        logger.warning(f"[{i+1}] r/{sub} follow-comment failed: {ce}")
                any_ok = True
                time.sleep(12)  # Reddit rate limit between submissions
            except Exception as e:
                err = str(e)
                if "DUPLICATE" in err or "already been submitted" in err.lower():
                    any_ok = True  # already there = fine
                else:
                    logger.error(f"[{i+1}] r/{sub} failed {asin}: {err}")
        if any_ok:
            posted += 1  # count the deal as done once it landed on >=1 sub

    return posted
