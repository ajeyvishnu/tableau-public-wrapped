"""Build the Tableau Wrapped data for a large group of Tableau Public authors in one run.

Who gets pulled:
  Runs in batches (BATCH_SIZE, default 500) and never pulls anyone already in data/pulled_profiles.csv
  or data/skipped_profiles.csv. Order: last year's Visionaries and Ambassadors, current Visionaries,
  Hall of Fame and Ambassadors, Viz of the Day authors, every author in the Discover home page sections
  (featured authors, trending, Business Dashboards and the other viz channels), then the wider network.
  Each batch is added to data/carousel_rows.csv.

Writes data/carousel_rows.csv, the table the carousel workbook reads, and data/pulled_profiles.csv.
Uses Tableau Public's public web endpoints (no key needed). They are unofficial and can change.

Usage:
  python pipeline/fetch_wrapped.py            live pull
  python pipeline/fetch_wrapped.py --sample   made up sample data
"""
import csv, datetime as dt, json, os, random, re, sys, time, threading
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from wrapped_stats import add_stat_rows, SHOWN
from sample_tags import TAGS as SAMPLE_TAGS
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "wrapped_rows.csv"
CAROUSEL = ROOT / "data" / "carousel_rows.csv"
PULLED = ROOT / "data" / "pulled_profiles.csv"
SKIPPED = ROOT / "data" / "skipped_profiles.csv"
BATCH = int(os.environ.get("BATCH_SIZE") or 500)
CAROUSEL_TYPES = {"stat", "hour", "weekday", "month", "top", "badge", "tag", "project", "day", "bar", "card"}
ROSTER = ROOT / "pipeline" / "roster.csv"
TP = "https://public.tableau.com"
YEAR = int(os.environ.get("WRAPPED_YEAR") or dt.date.today().year)
MAX_PROFILES = int(os.environ.get("MAX_PROFILES") or 5000)
TIME_BUDGET = float(os.environ.get("TIME_BUDGET_MIN") or 300) * 60
THREADS = 8
COLS = ["row_id", "row_type", "profile_name", "display_name", "profile_title", "organization", "location",
        "followers", "following", "followers_last_year", "item_title", "description", "views", "favorites",
        "first_publish", "last_publish", "votd_date", "fav_author", "tags", "month_rank", "avatar_url", "image_url", "bar_x", "viz_url"]

# rough local time zone from the profile address, so "night owl" means night where the author lives
US_TZ = {"America/New_York": "CT DE DC FL GA IN KY ME MD MA MI NH NJ NY NC OH PA RI SC TN VT VA WV Connecticut Delaware Florida Georgia Indiana Kentucky Maine Maryland Massachusetts Michigan New Hampshire New Jersey New York North Carolina Ohio Pennsylvania Rhode Island South Carolina Vermont Virginia West Virginia District of Columbia",
         "America/Chicago": "AL AR IL IA KS LA MN MS MO NE ND OK SD TX WI Alabama Arkansas Illinois Iowa Kansas Louisiana Minnesota Mississippi Missouri Nebraska North Dakota Oklahoma South Dakota Texas Wisconsin",
         "America/Denver": "CO MT NM UT WY ID Colorado Montana New Mexico Utah Wyoming Idaho",
         "America/Phoenix": "AZ Arizona",
         "America/Los_Angeles": "CA NV OR WA California Nevada Oregon Washington",
         "America/Anchorage": "AK Alaska", "Pacific/Honolulu": "HI Hawaii"}
COUNTRY_TZ = {"united kingdom": "Europe/London", "uk": "Europe/London", "ireland": "Europe/Dublin", "india": "Asia/Kolkata",
              "canada": "America/Toronto", "australia": "Australia/Sydney", "new zealand": "Pacific/Auckland",
              "germany": "Europe/Berlin", "france": "Europe/Paris", "spain": "Europe/Madrid", "italy": "Europe/Rome",
              "netherlands": "Europe/Amsterdam", "belgium": "Europe/Brussels", "switzerland": "Europe/Zurich",
              "sweden": "Europe/Stockholm", "norway": "Europe/Oslo", "denmark": "Europe/Copenhagen", "finland": "Europe/Helsinki",
              "poland": "Europe/Warsaw", "portugal": "Europe/Lisbon", "austria": "Europe/Vienna", "greece": "Europe/Athens",
              "japan": "Asia/Tokyo", "china": "Asia/Shanghai", "singapore": "Asia/Singapore", "philippines": "Asia/Manila",
              "indonesia": "Asia/Jakarta", "malaysia": "Asia/Kuala_Lumpur", "south korea": "Asia/Seoul", "pakistan": "Asia/Karachi",
              "bangladesh": "Asia/Dhaka", "sri lanka": "Asia/Colombo", "nepal": "Asia/Kathmandu", "united arab emirates": "Asia/Dubai",
              "saudi arabia": "Asia/Riyadh", "israel": "Asia/Jerusalem", "turkey": "Europe/Istanbul", "egypt": "Africa/Cairo",
              "nigeria": "Africa/Lagos", "kenya": "Africa/Nairobi", "south africa": "Africa/Johannesburg", "ghana": "Africa/Accra",
              "brazil": "America/Sao_Paulo", "mexico": "America/Mexico_City", "argentina": "America/Argentina/Buenos_Aires",
              "chile": "America/Santiago", "colombia": "America/Bogota", "peru": "America/Lima", "united states": "America/New_York"}

_lock = threading.Lock()
_started = time.time()


def get(url, tries=4):
    import requests
    for attempt in range(tries):
        try:
            r = requests.get(url, timeout=30, headers={"User-Agent": "tableau-public-wrapped (github.com/ajeyvishnu/tableau-public-wrapped)"})
            if r.status_code == 200:
                return r.json()
            if r.status_code in (404, 400):
                return None
        except Exception:
            pass
        time.sleep(2 * (attempt + 1) + random.random())
    return None


def address(p):
    a = p.get("address")
    if isinstance(a, str):
        try:
            a = json.loads(a)
        except ValueError:
            a = None
    return a if isinstance(a, dict) else {}


def location(p):
    a = address(p)
    return ", ".join(x for x in [a.get("city"), a.get("state"), a.get("country")] if x)


def tz_for(p):
    a = address(p)
    country = (a.get("country") or "").strip().lower()
    state = (a.get("state") or "").strip()
    if country in ("united states", "usa", "us", "united states of america"):
        for tz, names in US_TZ.items():
            if state and (f" {state} " in f" {names} "):
                return ZoneInfo(tz)
        return ZoneInfo("America/New_York")
    return ZoneInfo(COUNTRY_TZ.get(country, "UTC"))


def local(ms, tz):
    """Author's local timestamp from epoch milliseconds."""
    if not ms:
        return ""
    return dt.datetime.fromtimestamp(int(ms) / 1000, tz).strftime("%Y-%m-%d %H:%M:%S")


def hashtags(*texts):
    out = []
    for t in re.findall(r"#(\w+)", " ".join(x or "" for x in texts)):
        if t.lower() not in [o.lower() for o in out] and not t.isdigit():
            out.append(t)
    return "|".join(out[:8])


def viz_link(name, repo_view):
    """The viz page on Tableau Public, from 'Repo/sheets/View'."""
    parts = (repo_view or "").split("/sheets/")
    if len(parts) != 2:
        return ""
    return f"{TP}/app/profile/{name}/viz/{parts[0]}/{parts[1]}"


def thumb(repo_view):
    """Static 4:3 thumbnail for a workbook's default view, from 'Repo/sheets/View'."""
    parts = (repo_view or "").split("/sheets/")
    if len(parts) != 2:
        return ""
    return f"{TP}/static/images/{parts[0][:2]}/{parts[0]}/{parts[1]}/4_3.png"


def names_in(j):
    """Every profile name found anywhere in a JSON response."""
    found = []
    def walk(x):
        if isinstance(x, dict):
            n = x.get("profileName") or x.get("authorProfileName")
            if n and (x.get("visibleWorkbookCount") is None or x.get("visibleWorkbookCount", 0) > 0):
                found.append(n)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(j)
    return found


def people(kind, name, max_pages):
    out = []
    for page in range(max_pages):
        j = get(f"{TP}/profile/api/{kind}/{name}?count=24&index={page * 24}")
        if not j:
            break
        out += [a["profileName"] for a in j.get("authorFeedInfos", []) if a.get("visibleWorkbookCount", 0) > 0]
        if not j.get("hasMoreResults"):
            break
    return out


def votd_this_year():
    """Every Viz of the Day this year: author -> [(date, title)]."""
    wins, seen = {}, set()
    for page in range(80):
        j = get(f"{TP}/public/apis/bff/discover/v2/vizzes/viz-of-the-day?startIndex={page * 12}&limit=12")
        vizzes = (j or {}).get("contents") or (j or {}).get("vizzes") or []
        fresh = [v for v in vizzes if (v.get("workbookRepoUrl"), v.get("curatedAt")) not in seen]
        if not fresh:
            break
        for v in fresh:
            seen.add((v.get("workbookRepoUrl"), v.get("curatedAt")))
            when = v.get("curatedAt", "")
            if when[:4] == str(YEAR):
                wins.setdefault(v.get("authorProfileName"), []).append(
                    (when[:10] + " 09:00:00", v.get("title", ""), viz_link(v.get("authorProfileName"), v.get("defaultViewRepoUrl"))))
        if fresh[-1].get("curatedAt", "")[:4] < str(YEAR):
            break
    return wins


def channel_authors(slug):
    """Every author in a Discover author channel. The endpoint reshuffles each page, so pass the authors already seen."""
    seen = []
    for _ in range(80):
        extra = f"&seenAuthors={','.join(seen)}" if seen else ""
        j = get(f"{TP}/public/apis/bff/discover/v3/authors/{slug}?startIndex={len(seen)}&limit=12{extra}")
        fresh = [n for n in names_in(j) if n not in seen]
        if not fresh:
            break
        seen += fresh
        if (j or {}).get("next", -1) < 0:
            break
    return seen


def viz_channel_authors(slug, pages=200):
    """Authors of every viz in a Discover viz channel (Business Dashboards, Sports and Fitness, ...)."""
    out, start = [], 0
    for _ in range(pages):
        j = get(f"{TP}/public/apis/bff/discover/v2/vizzes/{slug}?startIndex={start}&limit=12")
        if not j:
            break
        out += [v.get("authorProfileName") for v in j.get("contents") or [] if v]
        start = j.get("next", -1)
        if start is None or start < 0:
            break
    return out


AMBASSADOR_CHANNELS = ["tableau-ambassadors-north-america", "tableau-ambassadors-asia-pacific",
                       "tableau-ambassadors-europe-middle-east-and-africa"]


def priority_groups(wins):
    """Who to pull, most important first, as (group name, profiles)."""
    yr = YEAR - 1
    groups = [("roster", roster_names()), ("last year's Visionaries", channel_authors(f"tableau-visionaries-{yr}")),
              ("last year's Ambassadors", sum((channel_authors(f"{c}-{yr}") for c in AMBASSADOR_CHANNELS), []))]
    groups.append(("Visionaries and Ambassadors", sum((channel_authors(c) for c in
                   ["tableau-visionaries", "hall-of-fame-visionaries"] + AMBASSADOR_CHANNELS), [])))
    groups.append(("Viz of the Day authors", list(wins.keys())))
    home = channel_authors("featured-authors")
    for c in (get(f"{TP}/public/apis/bff/discover/v2/featured_channels") or {}).get("authorChannels", []):
        home += channel_authors(c["channelId"])
    home += [v.get("authorProfileName") for v in get(f"{TP}/public/apis/bff/v1/trending") or []]
    for c in get(f"{TP}/public/apis/bff/discover/v1/featured_viz_channels") or []:
        home += viz_channel_authors(c["channelId"])
    groups.append(("home page sections", home))
    return groups


def done_before():
    out = set()
    for f in (PULLED, SKIPPED):
        if f.exists():
            with f.open() as fh:
                out |= {r["profile_name"].strip().lower() for r in csv.DictReader(fh)}
    return out


def next_batch(wins, size):
    """The next profiles nobody has pulled yet, in priority order. When the named groups run out,
    widen to the people that already pulled authors follow and are followed by."""
    skip, order = done_before(), []
    def add(ns, label):
        before = len(order)
        for n in ns:
            n = (n or "").strip().lower()
            if n and n not in skip and n not in order and len(order) < size:
                order.append(n)
        print(f"{label}: {len(order) - before} new")
    for label, ns in priority_groups(wins):
        add(ns, label)
    pulled = sorted(skip)
    random.Random(len(pulled)).shuffle(pulled)
    for s in pulled:
        if len(order) >= size:
            break
        add(people("following", s, 20) + people("followers", s, 20), f"network of {s}")
    return order


def workbooks(name):
    out, start = [], 0
    while start < 2000:
        j = get(f"{TP}/public/apis/workbooks?profileName={name}&start={start}&count=50&visibility=NON_HIDDEN")
        items = (j or {}).get("contents") or []
        out += items
        nxt = (j or {}).get("next")
        if not items or not nxt or nxt <= start:
            break
        start = nxt
    return out


def pull(name, wins):
    p = get(f"{TP}/profile/api/{name}")
    if not p:
        return []
    tz = tz_for(p)
    head = dict(profile_name=name, display_name=(p.get("name") or name).strip(), profile_title=p.get("title") or "",
                organization=p.get("organization") or "", location=location(p),
                followers=p.get("totalNumberOfFollowers") or 0, following=p.get("totalNumberOfFollowing") or 0,
                followers_last_year="", avatar_url=p.get("avatarUrl") or "")
    out = []
    for w in workbooks(name):
        d = get(f"{TP}/profile/api/single_workbook/{w.get('workbookRepoUrl')}?") or {}
        first = d.get("firstPublishDate")
        if not first:
            continue
        desc = re.sub(r"<[^>]+>", " ", d.get("description") or "")
        out.append({**head, "row_type": "workbook", "item_title": w.get("title", ""),
                    "description": desc[:300], "views": w.get("viewCount") or 0,
                    "favorites": w.get("numberOfFavorites") or 0,
                    "first_publish": local(first, tz), "last_publish": local(d.get("lastPublishDate") or first, tz),
                    "tags": hashtags(w.get("title"), desc), "image_url": thumb(w.get("defaultViewRepoUrl")),
                    "viz_url": viz_link(name, w.get("defaultViewRepoUrl"))})
    fav = get(f"{TP}/profile/api/favorite/{name}/workbook?")
    for f in (fav if isinstance(fav, list) else (fav or {}).get("contents", []))[:100]:
        out.append({**head, "row_type": "favorite", "item_title": f.get("title", ""),
                    "fav_author": f.get("authorDisplayName") or f.get("authorProfileName") or ""})
    for when, title, link in wins.get(name, []):
        out.append({**head, "row_type": "votd", "item_title": title, "votd_date": when, "viz_url": link})
    if not any(r["row_type"] == "workbook" for r in out):
        out.append({**head, "row_type": "profile"})
    return out


def sample_rows():
    """Three made up authors so the workbook can be built before the pipeline runs."""
    rnd = random.Random(7)
    words = ["Transit Rhythms", "Beer Sales", "Snowfall Since 1950", "Shot Atlas | #SportsVizSunday", "Museum Visitors",
             "Coffee Origins | Makeover Monday W12", "Radial Progress | Workout Wednesday W08", "Fantasy Recap",
             "Ocean Plastics | Viz for Social Good", "Bridges Map", "Movie Runtimes", "Holiday Lights",
             "Iron Viz Qualifier | Food Deserts", "Superstore Returns | B2VB W14", "Marathon Pacing", "Bird Migration",
             "Housing Costs | Makeover Monday W30", "Coffee Shop RWFD", "Weather Whiplash", "Murals Map",
             "Daily Steps", "Run Rates", "Turnout Patterns", "Library Checkouts", "KPI Cards | Workout Wednesday W40"]
    LONG = [f"{w} | A Very Long Viz Title About {w} That Keeps Going Well Past Any Sensible Length" for w in words]
    # name, display name, title, location, followers, following, followers last year,
    # vizzes this year, publishing hours, weekend share
    people = [("sample.author", "Sample Author", "Analytics Consultant", "Philadelphia, Pennsylvania", 214, 301, 151, 11, [19, 20, 21, 22, 23, 10, 13], .25),
              ("demo.vizzer", "Demo Vizzer", "Data Analyst", "Madison, Wisconsin", 1260, 540, 720, 28, [8, 9, 10, 11, 13, 14, 15], .1),
              ("test.storyteller", "Test Storyteller", "BI Developer", "Newark, New Jersey", 412, 250, 390, 14, [10, 11, 14, 16, 19], .7),
              ("first.timer", "First Timer", "Student", "Austin, Texas", 9, 64, 0, 2, [12, 15, 18], .3),
              ("quiet.explorer", "Quiet Explorer", "Marketing Analyst", "Leeds, England", 31, 112, 30, 0, [12], 0),
              ("long.names.test", "Maximiliana Alexandra Wolfeschlegelstein Hausenberger", "Senior Principal Business Intelligence and Analytics Architect",
               "Rancho Santa Margarita, California", 12873, 1904, 9420, 4, [20, 21, 22, 23, 1], .2)]
    extra = [f"Workout Wednesday {YEAR} W{k:02d}" for k in range(1, 40)]
    rows = []
    for pn, dn, ti, loc, fol, fing, fly, n_now, hours, wk in people:
        head = dict(profile_name=pn, display_name=dn, profile_title=ti, organization="Sample Co", location=loc,
                    followers=fol, following=fing, followers_last_year=fly)
        pool = LONG if pn == "long.names.test" else words + extra
        titles = rnd.sample(pool, 9 + n_now)
        for i, t in enumerate(titles):
            y = YEAR - 2 if i < 4 else YEAR - 1 if i < 9 else YEAR
            day = dt.date(y, 1, 1) + dt.timedelta(days=rnd.randint(0, 340))
            if y == YEAR and rnd.random() < wk:
                day += dt.timedelta(days=(5 - day.weekday()) % 7 + rnd.choice([0, 1]))
            first = dt.datetime(day.year, day.month, day.day, rnd.choice(hours), rnd.randint(0, 59))
            last = first
            if y < YEAR and rnd.random() < .35:
                last = dt.datetime(YEAR, rnd.randint(1, 11), rnd.randint(1, 27), 21)
            v = rnd.randint(150, 2600) if y == YEAR else rnd.randint(600, 4800)
            rows.append({**head, "row_type": "workbook", "item_title": t, "views": v, "favorites": v // rnd.randint(40, 100),
                         "tags": "|".join(SAMPLE_TAGS.get(t.split(" | A Very Long")[0], ["WorkoutWednesday"] if t.startswith("Workout") else [])),
                         "first_publish": first.strftime("%Y-%m-%d %H:%M:%S"), "last_publish": last.strftime("%Y-%m-%d %H:%M:%S")})
        for a in rnd.choices(["Author One", "Author Two", "Author Three", "Author Four"], k=8):
            rows.append({**head, "row_type": "favorite", "fav_author": a})
        if pn == "long.names.test":
            rows.append({**head, "row_type": "votd", "item_title": LONG[0], "votd_date": f"{YEAR}-06-02 09:00:00"})
            for a in ["Authorina With An Exceptionally Long Display Name", "Second Author Who Also Has Quite A Long Name"] * 3:
                rows.append({**head, "row_type": "favorite", "fav_author": a})
        if pn == "sample.author":
            rows.append({**head, "row_type": "votd", "item_title": "Iron Viz Qualifier | Food Deserts", "votd_date": f"{YEAR}-09-18 09:00:00"})
        if pn == "demo.vizzer":
            for when in [f"{YEAR}-03-04 09:00:00", f"{YEAR}-07-21 09:00:00"]:
                rows.append({**head, "row_type": "votd", "item_title": titles[-1], "votd_date": when})
    return rows


def add_day_rows(rows, full=True):
    """One row per day of the year per profile (or only active days when full is False)."""
    out = list(rows)
    by = {}
    for r in rows:
        by.setdefault(r["profile_name"], []).append(r)
    keys = ["profile_name", "display_name", "profile_title", "organization", "location", "followers", "following", "followers_last_year", "avatar_url"]
    for name, rs in by.items():
        head = {k: rs[0].get(k, "") for k in keys}
        new, upd, votd, link, vlink, picks = {}, {}, {}, {}, {}, []
        for r in rs:
            if r["row_type"] == "workbook":
                f, l = r.get("first_publish", "")[:10], r.get("last_publish", "")[:10]
                k = f if f[:4] == str(YEAR) else l if l[:4] == str(YEAR) else None
                if f[:4] == str(YEAR):
                    new[f] = new.get(f, 0) + 1
                elif l[:4] == str(YEAR):
                    upd[l] = upd.get(l, 0) + 1
                if k:                   # each day links to its most viewed viz, and lists every title
                    link.setdefault(k, []).append((int(r.get("views") or 0), r.get("item_title", ""), r.get("viz_url", "")))
            elif r["row_type"] == "votd":
                picks.append((r.get("votd_date", "")[:10], r.get("item_title", ""), r.get("viz_url", "")))
        # a Viz of the Day lights up the day the viz was published, when that was this year;
        # the day it was picked goes in votd_date for the tooltip
        live = {t: k for k, items in link.items() for _, t, _ in items}
        for picked, title, url in picks:
            k = live.get(title, picked)
            votd[k] = picked
            vlink[k] = (title, url)
        d = dt.date(YEAR, 1, 1)
        while d.year == YEAR:
            k = d.isoformat()
            if full or k in new or k in upd or k in votd:
                ls = sorted(link.get(k, []), key=lambda x: -x[0])
                if k in vlink:          # a Viz of the Day day links to that viz first
                    ls = [(0, *vlink[k])] + [x for x in ls if x[1] != vlink[k][0]]
                out.append({**head, "row_type": "day", "first_publish": k + " 00:00:00", "views": new.get(k, 0),
                            "favorites": upd.get(k, 0), "votd_date": (votd[k] + " 00:00:00") if k in votd else "",
                            "item_title": " · ".join(t for _, t, _ in ls)[:200], "viz_url": ls[0][2] if ls else ""})
            d += dt.timedelta(days=1)
    return out


def write(rows):
    OUT.parent.mkdir(exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        for i, r in enumerate(rows, 1):
            w.writerow({**{c: "" for c in COLS}, **r, "row_id": i})
    print(f"wrote {len(rows)} rows to {OUT}")


def finish(rows, badges=None):
    """Last pass over every row, old batches included.
    Viz of the Day days that came without a title or link are matched, in date order, to the person's gold card
    titles; the day the viz was published lights up and links to it. Then the 2026 badge rows are rebuilt."""
    by = {}
    for i, r in enumerate(rows):
        by.setdefault(r["profile_name"], []).append(i)
    drop = set()
    for idx in by.values():
        picks = sorted((i for i in idx if rows[i]["row_type"] == "day" and rows[i].get("votd_date") and not rows[i].get("viz_url")),
                       key=lambda i: rows[i]["votd_date"])
        if not picks:
            continue
        cards = sorted((i for i in idx if rows[i]["row_type"] == "card" and rows[i].get("viz_url")
                        and not rows[i].get("item_title", "").startswith("and ")), key=lambda i: int(rows[i].get("views") or 0))
        for pi, ci in zip(picks, cards):
            title, link, pick = rows[ci]["item_title"], rows[ci]["viz_url"], rows[pi]
            home = [i for i in idx if i != pi and rows[i]["row_type"] == "day" and title in (rows[i].get("item_title") or "").split(" · ")]
            if home:
                rows[home[0]]["votd_date"], rows[home[0]]["viz_url"] = pick["votd_date"], link
                if pick.get("item_title") or int(pick.get("views") or 0):
                    pick["votd_date"] = ""
                else:
                    drop.add(pi)
            else:
                pick["item_title"], pick["viz_url"] = pick.get("item_title") or title, link
    rows = [r for i, r in enumerate(rows) if i not in drop]
    if badges:                          # only when the badge channels answered; otherwise keep the rows already there
        people = {r["profile_name"] for r in rows}
        rows = [r for r in rows if not (r["row_type"] == "stat" and r.get("item_title", "").startswith("badge_"))]
        head = {}                       # badge rows repeat the person's name fields like every other row
        for r in rows:
            head.setdefault(r["profile_name"], {k: r.get(k, "") for k in ("display_name", "profile_title", "organization", "location", "followers", "following", "followers_last_year")})
        for label, names in badges.items():
            rows += [{**head[n], "row_type": "stat", "profile_name": n, "item_title": label, "description": "true"} for n in sorted(names & people)]
    return rows


def badge_lists():
    """This year's Ambassadors, Visionaries and Hall of Famers, from the Discover channels. Empty if any channel fails."""
    out = {"badge_ambassador": set(sum((channel_authors(c) for c in AMBASSADOR_CHANNELS), [])),
           "badge_visionary": set(channel_authors("tableau-visionaries")),
           "badge_hall_of_fame": set(channel_authors("hall-of-fame-visionaries"))}
    return {k: {n.lower() for n in v} for k, v in out.items()} if all(out.values()) else None


def write_carousel(rows, append=False, badges=None):
    """Compact table for the carousel: drawn rows only, active days only, plus one shared calendar grid.
    With append, earlier batches already in the file are kept and this batch is added."""
    keep = [r for r in rows if r["row_type"] in CAROUSEL_TYPES and not (r["row_type"] == "day" and not (
        int(r.get("views") or 0) or int(r.get("favorites") or 0) or r.get("votd_date")))]
    if append and CAROUSEL.exists():
        new = {r["profile_name"] for r in keep}
        with CAROUSEL.open(newline="", encoding="utf-8") as f:
            old = [r for r in csv.DictReader(f) if r["profile_name"] != "_calendar" and r["profile_name"] not in new
                   and not (r["row_type"] == "stat" and r["item_title"] not in SHOWN)]
        keep = old + keep
    keep = finish(keep, badges)
    d, grid = dt.date(YEAR, 1, 1), []
    while d.year == YEAR:
        grid.append({"row_type": "day", "profile_name": "_calendar", "first_publish": d.isoformat() + " 00:00:00", "views": 0, "favorites": 0})
        d += dt.timedelta(days=1)
    with CAROUSEL.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        for i, r in enumerate(grid + keep, 1):
            r = {**{c: "" for c in COLS}, **r, "row_id": i}
            if not (r["row_type"] == "stat" and r["item_title"] == "name"):
                r["avatar_url"] = ""          # the photo link only needs to be on one row per person
            w.writerow(r)
    print(f"wrote {len(grid) + len(keep)} rows to {CAROUSEL}")


def roster_names():
    with ROSTER.open() as f:
        return [r["profile_name"].strip().lower() for r in csv.DictReader(f) if r["profile_name"].strip()]


if __name__ == "__main__":
    if "--sample" in sys.argv:
        rows = add_stat_rows(add_day_rows(sample_rows()))
        write(rows)
        write_carousel(rows)
        sys.exit()
    wins = votd_this_year()
    print(f"{sum(len(v) for v in wins.values())} Vizzes of the Day in {YEAR}")
    if os.environ.get("REFRESH") == "true":     # pull everyone already in the data again, for new fields
        with PULLED.open() as fh:
            names = [r["profile_name"].strip().lower() for r in csv.DictReader(fh)]
    else:
        names = next_batch(wins, BATCH)
    print(f"this batch: {len(names)} profiles")
    rows, done, skipped = [], [], []
    def one(n):
        if time.time() - _started > TIME_BUDGET:
            return n, None
        try:
            return n, pull(n, wins)
        except Exception as e:          # one odd profile should never stop the whole run
            print(f"skipped {n}: {e}")
            return n, None
    with ThreadPoolExecutor(THREADS) as ex:
        for i, (n, r) in enumerate(ex.map(one, names), 1):
            if r:
                rows += r
                done.append(n)
            elif time.time() - _started <= TIME_BUDGET:
                skipped.append(n)       # no profile or no public vizzes: not worth asking again
            if i % 100 == 0:
                print(f"{i}/{len(names)} checked, {len(done)} pulled, {round((time.time() - _started) / 60)} min")
    rows = add_stat_rows(add_day_rows(rows, full=False))
    write_carousel(rows, append=True, badges=badge_lists())
    for f, ns in ((PULLED, done), (SKIPPED, skipped)):
        old = set()
        if f.exists():
            with f.open() as fh:
                old = {r["profile_name"] for r in csv.DictReader(fh)}
        with f.open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["profile_name"])
            w.writerows([[n] for n in sorted(old | set(ns))])
    print(f"batch done: {len(done)} pulled, {len(skipped)} had nothing to pull")
