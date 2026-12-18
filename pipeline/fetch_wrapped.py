"""Build the Tableau Wrapped data table for every profile in roster.csv.

Writes data/wrapped_rows.csv: one tidy table that feeds BOTH the native Tableau
dashboard and the data app (viz extension). Row types:
  workbook  one row per published workbook
  favorite  one row per workbook the author favorited (powers "authors you favorite most")
  votd      one row per Viz of the Day win in the current year
  day       one row per day of the current year (views = new vizzes that day,
            favorites = republished vizzes that day, votd_date set on a VOTD day)

Also writes data/carousel_rows.csv, the compact table the carousel workbook reads
(through a Google Sheet that pulls it from GitHub every day). It keeps only the rows
Tableau draws, one row per active day per profile, and one shared set of 365
"_calendar" rows for the empty calendar grid, so the sheet can hold thousands of people.

Who gets pulled: everyone in pipeline/roster.csv plus everyone who signed up through
the Google Form, when the ROSTER_CSV_URL environment variable points at the form
responses published as CSV.

Usage:
  python pipeline/fetch_wrapped.py            live pull for the roster
  python pipeline/fetch_wrapped.py --sample   write made up sample data
"""
import csv, datetime as dt, json, os, random, re, sys, time
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from wrapped_stats import add_stat_rows
from sample_tags import TAGS as SAMPLE_TAGS
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "wrapped_rows.csv"
CAROUSEL = ROOT / "data" / "carousel_rows.csv"
CAROUSEL_TYPES = {"stat", "hour", "weekday", "month", "top", "badge", "tag", "project", "day"}
SNAP = ROOT / "data" / "follower_snapshots.csv"
ROSTER = ROOT / "pipeline" / "roster.csv"
BASE = "https://public.tableau.com/profile/api/"
VOTD = "https://public.tableau.com/public/apis/bff/discover/v1/vizzes/viz-of-the-day?page={}&limit=12"
YEAR = dt.date.today().year
COLS = ["row_id", "row_type", "profile_name", "display_name", "profile_title", "organization", "location",
        "followers", "following", "followers_last_year", "item_title", "description", "views", "favorites",
        "first_publish", "last_publish", "votd_date", "fav_author", "tags", "month_rank"]


def iso(ms):
    """Tableau friendly local timestamp from epoch milliseconds."""
    if not ms:
        return ""
    return dt.datetime.fromtimestamp(int(ms) / 1000).strftime("%Y-%m-%d %H:%M:%S")


def get(url):
    import requests
    for attempt in range(3):
        r = requests.get(url, timeout=30, headers={"User-Agent": "tableau-wrapped"})
        if r.status_code == 200:
            return r.json()
        time.sleep(2 * (attempt + 1))
    return None


def tags_of(w):
    """Tags for one workbook: the API tag list when Tableau Public returns one, otherwise hashtags in the title and description."""
    raw = w.get("tags") or w.get("tagNames") or []
    tags = [t if isinstance(t, str) else (t.get("name") or t.get("label") or "") for t in raw]
    if not tags:
        tags = re.findall(r"#(\w+)", f"{w.get('title', '')} {w.get('description') or ''}")
    out = []
    for t in tags:
        t = t.strip().lstrip("#")
        if t and t.lower() not in [o.lower() for o in out]:
            out.append(t)
    return "|".join(out)


def as_list(j):
    return j if isinstance(j, list) else (j or {}).get("contents", [])


def location(p):
    a = p.get("address")
    if isinstance(a, str):
        try:
            a = json.loads(a)
        except ValueError:
            a = None
    return ", ".join(x for x in [(a or {}).get("city"), (a or {}).get("state"), (a or {}).get("country")] if x)


def votd_wins():
    """Scan this year's Viz of the Day feed once; map author -> wins."""
    wins = {}
    for page in range(40):
        j = get(VOTD.format(page))
        vizzes = (j or {}).get("vizzes", [])
        if not vizzes:
            break
        for v in vizzes:
            when = v.get("curatedAt", "")
            if when[:4] == str(YEAR):
                wins.setdefault(v.get("authorProfileName"), []).append((when[:19].replace("T", " "), v.get("title", "")))
        if vizzes[-1].get("curatedAt", "")[:4] < str(YEAR):
            break
    return wins


def followers_last_year(name):
    """Latest snapshot taken before this year, if the pipeline has been running."""
    if not SNAP.exists():
        return ""
    best = ""
    with SNAP.open() as f:
        for r in csv.DictReader(f):
            if r["profile_name"] == name and r["date"][:4] < str(YEAR):
                best = r["followers"]
    return best


def snapshot(rows):
    new = not SNAP.exists()
    with SNAP.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["date", "profile_name", "followers"])
        for name, fol in rows:
            w.writerow([dt.date.today().isoformat(), name, fol])


def pull(name, wins):
    p = get(BASE + name)
    if not p:
        print(f"skip {name}: profile not found")
        return [], None
    head = dict(profile_name=name, display_name=p.get("name") or name, profile_title=p.get("title") or "",
                organization=p.get("organization") or "", location=location(p),
                followers=p.get("totalNumberOfFollowers") or 0, following=p.get("totalNumberOfFollowing") or 0,
                followers_last_year=followers_last_year(name))
    out = []
    for index in range(0, 1500, 300):
        page = as_list(get(f"{BASE}{name}/workbooks?count=300&index={index}&visibility=NON_HIDDEN"))
        for w in page:
            out.append({**head, "row_type": "workbook", "item_title": w.get("title", ""),
                        "description": (w.get("description") or "")[:300], "views": w.get("viewCount") or 0,
                        "favorites": w.get("numberOfFavorites") or 0,
                        "first_publish": iso(w.get("firstPublishDate")), "last_publish": iso(w.get("lastPublishDate")),
                        "tags": tags_of(w)})
        if len(page) < 300:
            break
    for f in as_list(get(f"{BASE}favorite/{name}/workbook?count=300&index=0")):
        out.append({**head, "row_type": "favorite", "item_title": f.get("title", ""),
                    "fav_author": f.get("authorDisplayName") or f.get("authorProfileName") or ""})
    for when, title in wins.get(name, []):
        out.append({**head, "row_type": "votd", "item_title": title, "votd_date": when})
    return out, (name, head["followers"])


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


def add_day_rows(rows):
    """One row per day of the year per profile, with that day's activity, so the calendar shows a full grid."""
    out = list(rows)
    by = {}
    for r in rows:
        by.setdefault(r["profile_name"], []).append(r)
    keys = ["profile_name", "display_name", "profile_title", "organization", "location", "followers", "following", "followers_last_year"]
    for name, rs in by.items():
        head = {k: rs[0].get(k, "") for k in keys}
        new, upd, votd = {}, {}, set()
        for r in rs:
            if r["row_type"] == "workbook":
                f, l = r.get("first_publish", "")[:10], r.get("last_publish", "")[:10]
                if f[:4] == str(YEAR):
                    new[f] = new.get(f, 0) + 1
                elif l[:4] == str(YEAR):
                    upd[l] = upd.get(l, 0) + 1
            elif r["row_type"] == "votd":
                votd.add(r.get("votd_date", "")[:10])
        d = dt.date(YEAR, 1, 1)
        while d.year == YEAR:
            k = d.isoformat()
            out.append({**head, "row_type": "day", "first_publish": k + " 00:00:00", "views": new.get(k, 0),
                        "favorites": upd.get(k, 0), "votd_date": (k + " 00:00:00") if k in votd else ""})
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


def write_carousel(rows):
    """Compact table for the carousel: drawn rows only, active days only, plus one shared calendar grid."""
    keep = [r for r in rows if r["row_type"] in CAROUSEL_TYPES and not (r["row_type"] == "day" and not (
        int(r.get("views") or 0) or int(r.get("favorites") or 0) or r.get("votd_date")))]
    d, grid = dt.date(YEAR, 1, 1), []
    while d.year == YEAR:
        grid.append({"row_type": "day", "profile_name": "_calendar", "first_publish": d.isoformat() + " 00:00:00", "views": 0, "favorites": 0})
        d += dt.timedelta(days=1)
    with CAROUSEL.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        for i, r in enumerate(grid + keep, 1):
            w.writerow({**{c: "" for c in COLS}, **r, "row_id": i})
    print(f"wrote {len(grid) + len(keep)} rows to {CAROUSEL}")


def roster_names():
    """roster.csv plus everyone who signed up through the Google Form (published responses CSV)."""
    names = []
    with ROSTER.open() as f:
        names += [r["profile_name"] for r in csv.DictReader(f)]
    url = os.environ.get("ROSTER_CSV_URL")
    if url:
        import io, requests
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        for r in csv.reader(io.StringIO(resp.text)):
            for cell in r[1:]:          # first column is the form's timestamp
                if "/profile/" in cell or (cell and " " not in cell.strip() and len(cell.strip()) < 60):
                    names.append(cell)
                    break
    out = []
    for n in names:
        n = n.strip().rstrip("/").split("/profile/")[-1].split("/")[0].split("?")[0].strip().lower()
        if n and n not in ("tableau public username", "your_profile_name") and n not in out and re.fullmatch(r"[a-z0-9._\-]+", n):
            out.append(n)
    return out


if __name__ == "__main__":
    if "--sample" in sys.argv:
        rows = add_stat_rows(add_day_rows(sample_rows()))
        write(rows)
        write_carousel(rows)
        sys.exit()
    names = roster_names()
    print(f"{len(names)} profiles on the roster")
    wins = votd_wins()
    rows, snaps = [], []
    for n in names:
        r, s = pull(n, wins)
        rows += r
        if s:
            snaps.append(s)
        time.sleep(1)
    rows = add_stat_rows(add_day_rows(rows))
    write(rows)
    write_carousel(rows)
    snapshot(snaps)
