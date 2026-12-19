"""Derived Wrapped metrics, ported from the data app so both versions show identical numbers and wording.

add_stat_rows(rows) appends, per profile:
  stat     item_title = stat key, description = display text
  hour     favorites = hour 0..23, views = publish events in that hour this year
  weekday  favorites = 0 (Sun) .. 6 (Sat), views = publish events on that weekday
  month    favorites = 1..12, views = new vizzes published that month
  tag      item_title = tag used on this year's vizzes (with #), views = number of vizzes
  project  item_title = community project, views = vizzes this year
  badge    item_title = badge name, views = display order
  top      this year's vizzes by views: item_title, views, favorites, description = rank, month_rank = rank within its month, first_publish
"""
import datetime as dt
import re

YEAR = int(__import__("os").environ.get("WRAPPED_YEAR") or dt.date.today().year)
DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
PROJ = [("Makeover Monday", r"makeover ?monday|#mom\b|\bmm ?w\d"), ("Workout Wednesday", r"workout ?wednesday|#wow|\bwow ?\d"),
        ("Back 2 Viz Basics", r"b2vb|back ?2 ?viz"), ("Iron Viz", r"iron ?viz"), ("Viz for Social Good", r"viz ?for ?social|vfsg"),
        ("Real World Fake Data", r"rwfd|real world fake"), ("Sports Viz Sunday", r"sports ?viz|#svs"), ("Data Plus", r"#?data ?plus"),
        ("Preppin Data", r"preppin")]
STOP = set("the a an of and in on for to with by from my your our is are vs at as how what why who week w data viz dashboard tableau 2024 2025 2026 2027 makeover monday workout wednesday b2vb part new".split())
# Only these stat lines are written out: the ones the carousel shows. Nothing that compares a person
# with last year or with anyone else, and no judgement of their numbers, ever reaches the data.
SHOWN = {"name", "head_n", "year", "persona", "k0", "k1", "k1_sub", "k2", "k3", "d2_note", "cal_h", "s0", "s2",
         "rhy_h", "hl_lbl", "hl_t", "peak_hour", "night_pct"}
KEYS = ["profile_name", "display_name", "profile_title", "organization", "location", "followers", "following", "followers_last_year", "avatar_url"]


def ts(s):
    return dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S") if s else None


def fmt(n):
    return f"{int(round(n)):,}"


def short(t, n):
    """Keep long names to a fixed number of lines on the cards: cut at a word and add an ellipsis."""
    t = str(t or "")
    if len(t) <= n:
        return t
    cut = t[:n - 1].rsplit(" ", 1)[0].rstrip(" |,·-")
    return (cut or t[:n - 1]) + "…"


def h12(h):
    return f"{h % 12 or 12}{'am' if h < 12 else 'pm'}"


def delta(a, b):
    if b in (None, "", 0):
        return ("", "")
    a, b = int(a), int(b)
    return (f"Up {fmt(a - b)}", "") if a >= b else ("", f"Down {fmt(b - a)}")


def stats_for(rs):
    p = rs[0]
    w = [dict(t=r["item_title"], desc=r.get("description", ""), v=int(r["views"] or 0), f=int(r["favorites"] or 0),
              d=ts(r["first_publish"]), u=ts(r["last_publish"]) or ts(r["first_publish"]),
              tags=[t for t in (r.get("tags") or "").split("|") if t], img=r.get("image_url", ""), url=r.get("viz_url", "")) for r in rs if r["row_type"] == "workbook" and r["first_publish"]]
    yr = [x for x in w if x["d"].year == YEAR]
    prev = [x for x in w if x["d"].year == YEAR - 1]
    upd = [x for x in w if x["d"].year < YEAR and x["u"].year == YEAR]
    ev = sorted([(x["d"], x) for x in yr] + [(x["u"], x) for x in upd], key=lambda e: e[0])
    votd = [(ts(r["votd_date"]), r["item_title"], r.get("viz_url", "")) for r in rs if r["row_type"] == "votd" and r["votd_date"]]
    votd = [v for v in votd if v[0].year == YEAR]
    dow = [0] * 7
    hr = [0] * 24
    for t, _ in ev:
        dow[(t.weekday() + 1) % 7] += 1
        hr[t.hour] += 1
    mon = [0] * 12
    for x in yr:
        mon[x["d"].month - 1] += 1
    start = dt.datetime(YEAR, 1, 1)
    wks = sorted({(t - start).days // 7 for t, _ in ev})
    best = run = 0
    last = -9
    for k in wks:
        run = run + 1 if k == last + 1 else 1
        best = max(best, run)
        last = k
    gap, gap_end = 0, None
    for i in range(1, len(ev)):
        g = (ev[i][0] - ev[i - 1][0]).total_seconds() / 86400
        if g > gap:
            gap, gap_end = g, ev[i][1]
    active = len({t.date() for t, _ in ev})
    night = sum(1 for t, _ in ev if t.hour >= 21 or t.hour < 4)
    wkend = sum(1 for t, _ in ev if t.weekday() >= 5)
    pk = max(range(24), key=lambda i: (hr[i], -i)) if ev else 0
    pkd = max(range(7), key=lambda i: (dow[i], -i)) if ev else 0
    n, n_prev = len(yr), len(prev)
    yr_v, yr_f, prev_f = sum(x["v"] for x in yr), sum(x["f"] for x in yr), sum(x["f"] for x in prev)
    tot_v = sum(x["v"] for x in w)
    top = sorted(yr, key=lambda x: -x["v"])
    loved = sorted([x for x in yr if x["v"] >= 100], key=lambda x: -(x["f"] / x["v"]))
    sleeper = sorted([x for x in w if x["d"].year < YEAR], key=lambda x: -x["v"])
    first = min(w, key=lambda x: x["d"]) if w else None
    proj = [(name, sum(1 for x in yr if re.search(rx, x["t"] + " " + x["desc"], re.I))) for name, rx in PROJ]
    proj = sorted([p_ for p_ in proj if p_[1]], key=lambda p_: -p_[1])
    wc = {}
    for x in yr:
        for k in x["tags"]:
            k = "#" + k.lstrip("#")
            wc[k] = wc.get(k, 0) + 1
    words = sorted(wc.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:14]
    fa = {}
    for r in rs:
        if r["row_type"] == "favorite" and r["fav_author"]:
            fa[r["fav_author"]] = fa.get(r["fav_author"], 0) + 1
    fav = sorted(fa.items(), key=lambda kv: -kv[1])[:3]
    days = (dt.datetime.now() - first["d"]).days if first else 0
    # one persona per person: the first rule that matches wins
    is_night = len(ev) >= 5 and night / len(ev) >= .4
    is_weekend = len(ev) >= 5 and wkend / len(ev) >= .4
    community = sum(c for _, c in proj)
    hits = dict(proj)
    early = sum(1 for t, _ in ev if 5 <= t.hour < 9)
    is_early = len(ev) >= 5 and early / len(ev) >= .4
    best_ratio = max((x["f"] / x["v"] for x in yr if x["v"] >= 100), default=0)
    span_years = (YEAR - first["d"].year) if first else 0
    months_on = len({t.month for t, _ in ev})
    rules = [   # first match wins; rarer, more distinctive patterns come first
        (len(votd) >= 2, "The Repeat Headliner", f"{len(votd)} Vizzes of the Day in one year."),
        (bool(votd), "The Spotlight Star", "Your work made Viz of the Day this year."),
        (n >= 40, "The Viz Machine", "More vizzes than most people publish in a lifetime."),
        (hits.get("Iron Viz"), "The Iron Contender", "You stepped into the Iron Viz arena."),
        (n >= 24, "The Weekly Ritualist", "Publishing was part of your week, every week."),
        (best >= 8, "The Streak Keeper", f"{best} weeks in a row with something new."),
        (hits.get("Makeover Monday", 0) >= 3, "The Makeover Maven", "Monday makeovers were your training ground."),
        (hits.get("Workout Wednesday", 0) >= 3, "The Workout Warrior", "You kept showing up for the Wednesday workouts."),
        (hits.get("Back 2 Viz Basics", 0) >= 2, "The Basics Builder", "Strong foundations, one chart at a time."),
        (hits.get("Viz for Social Good"), "The Data Do Gooder", "You put your skills to work for a cause."),
        (hits.get("Sports Viz Sunday", 0) >= 2, "The Game Day Analyst", "Sports and data, your favorite pairing."),
        (bool(top) and top[0]["v"] >= 1000, "The Crowd Pleaser", "One of your vizzes pulled a real crowd."),
        (best_ratio >= .05, "The Fan Favorite", "People did not just look, they saved your work."),
        (len(ev) >= 5 and night / len(ev) >= .4, "The Night Owl", "Most of your work went live after dark."),
        (is_early, "The Early Bird", "Your vizzes went live before most people had coffee."),
        (len(ev) >= 5 and wkend / len(ev) >= .4, "The Weekend Warrior", "Weekends were for building vizzes."),
        (bool(first) and first["d"].year == YEAR and n >= 1, "The Fresh Face", "Your very first vizzes went live this year."),
        (gap >= 120 and n >= 2, "The Comeback Story", f"A {round(gap)} day break, then right back at it."),
        (len(upd) >= 3 and len(upd) >= n, "The Polisher", "You kept making your older work even better."),
        (span_years >= 6 and n >= 1, "The Seasoned Pro", f"Publishing on Tableau Public since {first['d'].year if first else ''}."),
        (months_on >= 6, "The Steady Hand", f"Something new in {months_on} different months."),
        (n >= 4, "The Storyteller", "A handful of vizzes, each with something to say."),
        (n >= 1, "The Thoughtful Curator", "Fewer vizzes, each one given room to breathe."),
        (bool(upd), "The Tinkerer", "No new vizzes, but you kept refining the old ones."),
        (True, "The Quiet Explorer", "A year of learning and looking around."),
    ]
    persona = next((nm, why) for ok, nm, why in rules if ok)
    is_night = len(ev) >= 5 and night / len(ev) >= .4
    is_weekend = len(ev) >= 5 and wkend / len(ev) >= .4
    # the yellow card on slide 4: every Viz of the Day (up to three), else most loved, else an older favourite, else a nudge
    hl = (("VIZ OF THE DAY" if len(votd) == 1 else f"{len(votd)} VIZZES OF THE DAY", short(votd[0][1], 56)) if votd else
          ("MOST LOVED, PER VIEW", short(loved[0]["t"], 56)) if loved else
          ("STILL PULLING VIEWS", short(sleeper[0]["t"], 56)) if sleeper else
          ("NEXT UP", "Your first viz starts here"))
    card = ([(short(t, 48), u) for _, t, u in sorted(votd)][:3] + ([(f"and {len(votd) - 3} more", "")] if len(votd) > 3 else [])
            if votd else [(short(loved[0]["t"], 48), loved[0]["url"])] if loved else
            [(short(sleeper[0]["t"], 48), sleeper[0]["url"])] if sleeper else [("Your first viz starts here", "")])
    badges = []
    if votd: badges.append("Viz of the Day")
    if best >= 4: badges.append(f"{best} week streak")
    if ev and night / len(ev) >= .4: badges.append("Night owl")
    if ev and wkend / len(ev) >= .4: badges.append("Weekend warrior")
    if sum(c for _, c in proj) >= 3: badges.append("Community regular")
    if len(upd) >= 3: badges.append("The polisher")
    if top and top[0]["v"] >= 1000: badges.append("Crowd pleaser")
    if len(w) >= 50: badges.append("50 club")
    fol, fing = int(p["followers"] or 0), int(p["following"] or 0)
    fol_prev = p.get("followers_last_year")
    pct = round((n - n_prev) / n_prev * 100) if n_prev else None
    S = {
        "initials": "".join(x[0] for x in p["display_name"].split()[:2]).upper(),
        "name": short(p["display_name"], 40),
        "meta": " · ".join(x for x in [p["profile_title"], p["organization"], p["location"]] if x) + (f" · Publishing for {days // 365}y {days % 365 // 30}m" if first else ""),
        "head_n": f"{n} {'viz' if n == 1 else 'vizzes'}", "year": str(YEAR), "prev_year": str(YEAR - 1),
        "lede": ((f"That is {pct}% more than {YEAR - 1}. " if pct >= 0 else f"That is {-pct}% fewer than {YEAR - 1}. ") if pct is not None else "")
                + f"They drew {fmt(yr_v)} views and {fmt(yr_f)} favorites, and you were active on {active} different days.",
        "persona": persona[0], "persona_why": persona[1],
        "k0": fmt(n), "k1": fmt(yr_v), "k2": fmt(yr_f), "k3": fmt(fol), "k4": fmt(len(upd)), "k5": fmt(len(votd)),
        "k1_sub": f"{fmt(tot_v)} across your portfolio", "k4_sub": "older vizzes refreshed",
        "k5_sub": short(votd[0][1], 40) if votd else "Keep going",
        "cal_h": f"{active} active {'day' if active == 1 else 'days'} in {YEAR}",
        "s0": f"{best} {'week' if best == 1 else 'weeks'}", "s0_l": "Longest run of weeks in a row with something published",
        "s1": f"{round(gap)} {'day' if round(gap) == 1 else 'days'}", "s1_l": f"Longest break, ended by “{short(gap_end['t'], 44)}”" if gap_end else "Longest break between publishes",
        "s2": DAYS[pkd], "s2_l": "Your busiest publishing day",
        "rhy_h": ("A true night owl" if is_night else "A weekend vizzer" if is_weekend else "A daytime builder" if len(ev) >= 5
                  else "Your 2026 rhythm" if ev else "A quiet year on the canvas"),
        "hl_lbl": hl[0], "hl_t": hl[1],
        "peak_hour": h12(pk), "night_pct": f"{round(night / len(ev) * 100) if ev else 0}%", "weekend_pct": f"{round(wkend / len(ev) * 100) if ev else 0}%",
        "f0": short(top[0]["t"], 56) if top else "None yet", "f0_s": f"{fmt(top[0]['v'])} views and {fmt(top[0]['f'])} favorites" if top else "",
        "f1": short(loved[0]["t"], 56) if loved else "None yet", "f1_s": f"One favorite for every {max(1, round(loved[0]['v'] / max(1, loved[0]['f'])))} views" if loved else "",
        "f2": short(sleeper[0]["t"], 56) if sleeper else "None yet", "f2_s": f"Published in {sleeper[0]['d'].year} and still your most viewed older viz at {fmt(sleeper[0]['v'])} views" if sleeper else "",
        "f3": short(", ".join(a for a, _ in fav), 56) if fav else "None yet", "f3_s": f"{fmt(fav[0][1])} favorites for {short(fav[0][0], 40)}" if fav else "",
        "f4": short(first["t"], 56) if first else "None yet", "f4_s": f"Your first viz, published {first['d'].strftime('%B %Y')}" if first else "",
        "f5": f"{fmt(fol)} followers",
        "f5_s": f"You follow {fmt(fing)}. " + ("More people follow you than you follow. That is reach." if fol >= fing else "Plenty of inspiration in your feed."),
    }
    mw = words[0][1] if words else 1
    tiers = {1: [], 2: [], 3: [], 4: []}
    for k, v in words:
        r = v / mw
        tiers[1 if r >= .99 else 2 if r >= .66 else 3 if r >= .33 else 4].append(k)
    for t, ks in tiers.items():
        S[f"words_t{t}"] = ("   ".join(ks) + "   ") if ks else ""
    if not words:
        S["words_t4"] = "Tag your vizzes on Tableau Public to see them here."
    for i, (a, b) in enumerate([(n, n_prev), (yr_f, prev_f), (fol, fol_prev)]):
        up, dn = delta(a, b if b not in ("", None) else None)
        S[f"d{i}_up"], S[f"d{i}_dn"] = up, dn
    S["d2_note"] = f"You follow {fmt(fing)}"
    S["_max_v"] = top[0]["v"] if top else 0
    return S, dict(card=card, hour=hr, weekday=dow, month=mon, word=words, project=proj, badge=badges, top=top)


def add_stat_rows(rows):
    out = list(rows)
    by = {}
    for r in rows:
        by.setdefault(r["profile_name"], []).append(r)
    for name, rs in by.items():
        head = {k: rs[0].get(k, "") for k in KEYS}
        try:
            S, L = stats_for(rs)
        except Exception as e:          # skip a profile with odd data rather than lose the whole run
            print(f"no stats for {name}: {e}")
            continue
        mx = S.pop("_max_v") or 1
        for k, v in S.items():
            if k in SHOWN:
                out.append({**head, "row_type": "stat", "item_title": k, "description": v})
        for i, v in enumerate(L["hour"]): out.append({**head, "row_type": "hour", "favorites": i, "views": v})
        for i, v in enumerate(L["weekday"]): out.append({**head, "row_type": "weekday", "favorites": i, "views": v})
        for i, v in enumerate(L["month"]): out.append({**head, "row_type": "month", "favorites": i + 1, "views": v})
        for k, v in L["word"]: out.append({**head, "row_type": "tag", "item_title": k, "views": v})
        for k, v in L["project"]: out.append({**head, "row_type": "project", "item_title": k, "views": v})
        for i, (t, u) in enumerate(L["card"]): out.append({**head, "row_type": "card", "item_title": t, "views": i + 1, "viz_url": u})
        for i, k in enumerate(L["badge"]): out.append({**head, "row_type": "badge", "item_title": k, "views": i + 1})
        for i, x in enumerate(L["top"][:5]):     # rounded bars: two points per line, a full width track and the bar
            for series, end in (("Track", 1.0), ("Bar", x["v"] / mx)):
                for pt, bx in ((0, 0.0), (1, end)):
                    out.append({**head, "row_type": "bar", "description": series, "views": i + 1, "favorites": pt, "bar_x": round(bx, 4)})
        month_seen = {}
        for i, x in enumerate(L["top"]):
            m = x["d"].month
            month_seen[m] = month_seen.get(m, 0) + 1
            out.append({**head, "row_type": "top", "item_title": short(x["t"], 60), "views": x["v"], "favorites": x["f"],
                        "description": str(i + 1), "month_rank": month_seen[m], "image_url": x["img"], "first_publish": x["d"].strftime("%Y-%m-%d %H:%M:%S")})
    return out
