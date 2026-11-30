import concurrent.futures
import datetime
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

PAGE_ID = os.environ["FB_PAGE_ID"]
PAGE_TOKEN = os.environ["FB_PAGE_TOKEN"]
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"
TEST_POST = os.environ.get("TEST_POST", "false").lower() == "true"

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
GRAPH_URL = "https://graph.facebook.com/v27.0"
MAX_CHARS = 60000  # Facebook accepte environ 63 000 caracteres par post
MAX_SUMMARIES = 400  # nombre max de matchs dont on lit les statistiques
FINISHED_WINDOW_MIN = 130  # un match termine reste affiche ~40 min (depuis le coup d'envoi)
STATE_FILE = "state_goals.json"
UNNAMED = "Autres compétitions"

# Competitions prioritaires (affichees en haut) : (code ESPN, drapeau, pays, competition)
PRIORITY = [
    ("uefa.champions", "🇪🇺", "Europe", "UEFA Champions League"),
    ("uefa.europa", "🇪🇺", "Europe", "UEFA Europa League"),
    ("uefa.europa.conf", "🇪🇺", "Europe", "UEFA Conference League"),
    ("eng.1", "🇬🇧", "England", "Premier League"),
    ("esp.1", "🇪🇸", "Spain", "LaLiga"),
    ("ita.1", "🇮🇹", "Italy", "Serie A"),
    ("ger.1", "🇩🇪", "Germany", "Bundesliga"),
    ("fra.1", "🇫🇷", "France", "Ligue 1"),
]

# Pays selon le debut du code de la competition (ex. "ger.2" -> Germany)
COUNTRIES = {
    "eng": ("🇬🇧", "England"), "sco": ("🇬🇧", "Scotland"), "wal": ("🇬🇧", "Wales"),
    "nir": ("🇬🇧", "Northern Ireland"), "esp": ("🇪🇸", "Spain"), "ita": ("🇮🇹", "Italy"),
    "ger": ("🇩🇪", "Germany"), "fra": ("🇫🇷", "France"), "ned": ("🇳🇱", "Netherlands"),
    "por": ("🇵🇹", "Portugal"), "tur": ("🇹🇷", "Turkey"), "rus": ("🇷🇺", "Russia"),
    "chn": ("🇨🇳", "China"), "ksa": ("🇸🇦", "Saudi Arabia"), "bra": ("🇧🇷", "Brazil"),
    "arg": ("🇦🇷", "Argentina"), "usa": ("🇺🇸", "USA"), "mex": ("🇲🇽", "Mexico"),
    "bel": ("🇧🇪", "Belgium"), "gre": ("🇬🇷", "Greece"), "swe": ("🇸🇪", "Sweden"),
    "nor": ("🇳🇴", "Norway"), "den": ("🇩🇰", "Denmark"), "sui": ("🇨🇭", "Switzerland"),
    "aut": ("🇦🇹", "Austria"), "cze": ("🇨🇿", "Czechia"), "pol": ("🇵🇱", "Poland"),
    "ukr": ("🇺🇦", "Ukraine"), "jpn": ("🇯🇵", "Japan"), "kor": ("🇰🇷", "South Korea"),
    "aus": ("🇦🇺", "Australia"), "col": ("🇨🇴", "Colombia"), "chi": ("🇨🇱", "Chile"),
    "uru": ("🇺🇾", "Uruguay"), "ecu": ("🇪🇨", "Ecuador"), "par": ("🇵🇾", "Paraguay"),
    "per": ("🇵🇪", "Peru"), "ven": ("🇻🇪", "Venezuela"), "bol": ("🇧🇴", "Bolivia"),
    "egy": ("🇪🇬", "Egypt"), "mar": ("🇲🇦", "Morocco"), "alg": ("🇩🇿", "Algeria"),
    "tun": ("🇹🇳", "Tunisia"), "rsa": ("🇿🇦", "South Africa"), "irn": ("🇮🇷", "Iran"),
    "qat": ("🇶🇦", "Qatar"), "uae": ("🇦🇪", "UAE"), "isr": ("🇮🇱", "Israel"),
    "cro": ("🇭🇷", "Croatia"), "srb": ("🇷🇸", "Serbia"), "rou": ("🇷🇴", "Romania"),
    "hun": ("🇭🇺", "Hungary"), "bul": ("🇧🇬", "Bulgaria"), "svk": ("🇸🇰", "Slovakia"),
    "svn": ("🇸🇮", "Slovenia"), "fin": ("🇫🇮", "Finland"), "irl": ("🇮🇪", "Ireland"),
    "ind": ("🇮🇳", "India"), "tha": ("🇹🇭", "Thailand"), "idn": ("🇮🇩", "Indonesia"),
    "vie": ("🇻🇳", "Vietnam"), "cyp": ("🇨🇾", "Cyprus"), "alb": ("🇦🇱", "Albania"),
    "geo": ("🇬🇪", "Georgia"), "arm": ("🇦🇲", "Armenia"), "aze": ("🇦🇿", "Azerbaijan"),
    "kaz": ("🇰🇿", "Kazakhstan"), "blr": ("🇧🇾", "Belarus"), "lva": ("🇱🇻", "Latvia"),
    "ltu": ("🇱🇹", "Lithuania"), "est": ("🇪🇪", "Estonia"), "isl": ("🇮🇸", "Iceland"),
    "mlt": ("🇲🇹", "Malta"), "lux": ("🇱🇺", "Luxembourg"), "bih": ("🇧🇦", "Bosnia"),
    "mne": ("🇲🇪", "Montenegro"), "mkd": ("🇲🇰", "North Macedonia"), "mda": ("🇲🇩", "Moldova"),
    "gua": ("🇬🇹", "Guatemala"), "crc": ("🇨🇷", "Costa Rica"), "hon": ("🇭🇳", "Honduras"),
    "slv": ("🇸🇻", "El Salvador"), "pan": ("🇵🇦", "Panama"), "jam": ("🇯🇲", "Jamaica"),
    "can": ("🇨🇦", "Canada"), "nzl": ("🇳🇿", "New Zealand"), "gha": ("🇬🇭", "Ghana"),
    "nga": ("🇳🇬", "Nigeria"), "ken": ("🇰🇪", "Kenya"), "sen": ("🇸🇳", "Senegal"),
}

# (emoji, nom ESPN, afficher meme si 0-0 ?)
STATS = [
    ("⛳", "wonCorners", True),
    ("🟨", "yellowCards", True),
    ("🟥", "redCards", False),
    ("⛔", "offsides", True),
    ("🧤", "saves", True),
    ("🏹", "totalShots", True),
    ("🎯", "shotsOnTarget", True),
    ("⚠️", "foulsCommitted", True),
    ("⚖️", "penaltyKickShots", False),
    ("🅿️", "possessionPct", True),
]

LEGEND = (
    "\n──────────\n"
    "⛳ Corner kicks | Corners\n"
    "⚠️ Fouls | Fautes\n"
    "⛔ Offsides | Hors-jeu\n"
    "🎯 Shots on target | Tirs cadrés\n"
    "🏹 Total shots | Total tirs\n"
    "🅿️ Ball possession | Possession\n"
    "🧤 Saves | Arrêts\n"
    "🟨 Yellow cards | Cartons jaunes\n"
    "🟥 Red cards | Cartons rouges\n"
    "⚖️ Penalties | Penalty\n"
    "──────────"
)

TEMPLATES = ["dates={d}&limit=1000", "dates={d}", ""]  # essayes dans cet ordre
QUERY = {}  # format retenu apres le premier succes
errors = 0


# ---------------------------------------------------------------- reseau
def get(url):
    last = None
    for _ in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code == 400:
                raise
            last = e
        except Exception as e:
            last = e
    raise last


def publish(message):
    """Publie sur la page Facebook. Renvoie True si c'est reussi."""
    global errors
    if DRY_RUN:
        print("[TEST]\n" + message + "\n")
        return True
    data = urllib.parse.urlencode(
        {"message": message, "access_token": PAGE_TOKEN}
    ).encode()
    req = urllib.request.Request(f"{GRAPH_URL}/{PAGE_ID}/feed", data=data)
    try:
        with urllib.request.urlopen(req, timeout=30):
            print(f"Publié ({len(message)} caractères)")
            return True
    except urllib.error.HTTPError as e:
        print("Erreur Facebook :", e.read().decode())
    except Exception as e:
        print("Erreur :", e)
    errors += 1
    return False


def fetch_scoreboard(slug):
    """Matchs d'hier et d'aujourd'hui (UTC). Essaie plusieurs formats si ESPN refuse."""
    kind = "all" if slug == "all" else "league"
    templates = [QUERY[kind]] if kind in QUERY else TEMPLATES
    today = datetime.datetime.now(datetime.timezone.utc).date()
    days = [today - datetime.timedelta(days=1), today]
    last = None
    for tpl in templates:
        try:
            events, leagues, seen = [], [], set()
            for d in days if tpl else [None]:
                q = tpl.replace("{d}", f"{d:%Y%m%d}") if d else tpl
                data = get(f"{BASE}/{slug}/scoreboard" + (f"?{q}" if q else ""))
                leagues += data.get("leagues", [])
                for ev in data.get("events", []):
                    if ev["id"] not in seen:
                        seen.add(ev["id"])
                        events.append(ev)
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 400:
                continue
            raise
        if kind not in QUERY:
            QUERY[kind] = tpl
            print(f"Format ESPN retenu ({kind}) : {tpl or 'aucun'}")
        return {"events": events, "leagues": leagues}
    raise last


# ---------------------------------------------------------------- etat
def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)


# ---------------------------------------------------------------- matchs
def to_int(x):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return 0


def state_of(ev):
    return (ev.get("status") or {}).get("type", {}).get("state")


def is_live(ev):
    return state_of(ev) == "in"


def wanted(ev):
    """Match en cours, ou termine recemment."""
    s = state_of(ev)
    if s == "in":
        return True
    if s != "post":
        return False
    try:
        d = datetime.datetime.fromisoformat((ev.get("date") or "").replace("Z", "+00:00"))
    except ValueError:
        return False
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    age = (datetime.datetime.now(datetime.timezone.utc) - d).total_seconds() / 60
    return 0 <= age <= FINISHED_WINDOW_MIN


def league_name(ev, names):
    lg = ev.get("league")
    if isinstance(lg, dict) and lg.get("name"):
        return lg["name"]
    for part in (ev.get("uid") or "").split("~"):
        if part.startswith("l:") and names.get(part[2:]):
            return names[part[2:]]
    return UNNAMED


def collect():
    found = {}
    for i, (slug, flag, country, league) in enumerate(PRIORITY):
        try:
            data = fetch_scoreboard(slug)
        except Exception as e:
            print(f"{slug} : erreur {e}")
            continue
        for ev in data["events"]:
            if wanted(ev) and ev["id"] not in found:
                found[ev["id"]] = {
                    "ev": ev, "priority": True, "order": i, "slug": slug,
                    "flag": flag, "country": country, "league": league,
                }
    n_priority = len(found)
    try:
        data = fetch_scoreboard("all")
        names = {str(lg.get("id")): lg.get("name") for lg in data["leagues"]}
        for ev in data["events"]:
            if wanted(ev) and ev["id"] not in found:
                found[ev["id"]] = {
                    "ev": ev, "priority": False, "order": 99, "slug": None,
                    "flag": "🌍", "country": None, "league": league_name(ev, names),
                }
    except Exception as e:
        print(f"all : erreur {e}")
    print(f"{n_priority} match(s) dans les compétitions prioritaires, "
          f"{len(found) - n_priority} autre(s).")
    return list(found.values())


def read_summary(it):
    eid = it["ev"]["id"]
    try:
        data = get(f"{BASE}/{it['slug'] or 'all'}/summary?event={eid}")
    except Exception:
        return eid, None, None
    teams = {}
    for t in (data.get("boxscore") or {}).get("teams", []):
        tid = (t.get("team") or {}).get("id")
        teams[tid] = {s.get("name"): s.get("displayValue") for s in t.get("statistics", [])}
    info = {}
    header = data.get("header") or {}
    lg = header.get("league") or {}
    info["league"] = lg.get("name")
    info["slug"] = lg.get("slug")
    try:
        comps = (header.get("competitions") or [{}])[0].get("competitors", [])
        info["ls"] = {
            c.get("homeAway"): [to_int(x.get("value")) for x in c.get("linescores", [])]
            for c in comps
        }
    except (TypeError, AttributeError):
        pass
    return eid, teams, info


def fetch_details(items):
    """Lit en parallele les statistiques, mi-temps et nom de competition."""
    stats, extra = {}, {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
        for eid, teams, info in ex.map(read_summary, items[:MAX_SUMMARIES]):
            if teams:
                stats[eid] = teams
            if info is not None:
                extra[eid] = info
    print(f"Détails lus pour {len(extra)} match(s), statistiques pour {len(stats)}.")
    return stats, extra


def enrich(items, extra):
    for it in items:
        info = extra.get(it["ev"]["id"]) or {}
        it["ls"] = info.get("ls")
        if not it["priority"]:
            if info.get("league") and it["league"] == UNNAMED:
                it["league"] = info["league"]
            code = (info.get("slug") or "").split(".")[0]
            it["flag"], it["country"] = COUNTRIES.get(code, ("🌍", None))
        if it["country"]:
            it["title"] = f"{it['flag']} {it['country']} ➤ {it['league']}"
        else:
            it["title"] = f"{it['flag']} {it['league']}"
        if it["priority"]:
            it["sort"] = (0, it["order"], "")
        elif it["league"] == UNNAMED:
            it["sort"] = (2, 0, it["title"])
        else:
            it["sort"] = (1, 0, it["title"])
    items.sort(key=lambda it: it["sort"])


# ---------------------------------------------------------------- buts
def goal_alerts(items, state):
    """Detecte les nouveaux buts des matchs prioritaires en direct."""
    old = state.get("goals", {})
    new, lines = {}, []
    for it in items:
        ev = it["ev"]
        if not (it["priority"] and is_live(ev)):
            continue
        comp = ev["competitions"][0]
        home = next(c for c in comp["competitors"] if c.get("homeAway") == "home")
        away = next(c for c in comp["competitors"] if c.get("homeAway") == "away")
        total = to_int(home.get("score")) + to_int(away.get("score"))
        eid = ev["id"]
        if eid in old:
            base = old[eid]
        else:  # match vu pour la premiere fois : pas d'alerte pour les buts deja anciens
            base = total if (ev["status"].get("clock") or 0) > 600 else 0
        new[eid] = total
        if total <= base:
            continue
        goals = [d for d in comp.get("details", []) if d.get("scoringPlay")]
        lines.append(
            f"⚽ BUT ! {clock_label(ev)} | {home['team']['displayName']} "
            f"{home.get('score', 0)}-{away.get('score', 0)} {away['team']['displayName']}"
            f" ({it['league']})"
        )
        for d in goals[-(total - base):]:
            who = ((d.get("athletesInvolved") or [{}])[0]).get("displayName", "?")
            extra = " (pen.)" if d.get("penaltyKick") else " (csc)" if d.get("ownGoal") else ""
            minute = (d.get("clock") or {}).get("displayValue", "")
            lines.append(f"   ⚽ {minute} {who}{extra}")
    return lines, new


# ---------------------------------------------------------------- texte
def clock_label(ev):
    st = ev["status"]
    name = st["type"].get("name", "")
    if state_of(ev) == "post":
        return {"STATUS_FINAL_AET": "AET", "STATUS_FINAL_PEN": "PEN"}.get(name, "FT")
    if name == "STATUS_HALFTIME":
        return "MT"
    if name == "STATUS_SHOOTOUT":
        return "TAB"
    return st.get("displayClock") or st["type"].get("shortDetail") or "?"


def fmt(name, value):
    if value is None:
        return None
    if name == "possessionPct":
        try:
            return f"{round(float(value))}%"
        except ValueError:
            return None
    return value


def card_counts(comp, team_id, flag):
    return sum(
        1
        for d in comp.get("details", [])
        if d.get(flag) and (d.get("team") or {}).get("id") == team_id
    )


def half_scores(home, away, item):
    hl = [to_int(x.get("value")) for x in home.get("linescores", [])]
    al = [to_int(x.get("value")) for x in away.get("linescores", [])]
    if not (hl and al) and item.get("ls"):
        hl = item["ls"].get("home") or []
        al = item["ls"].get("away") or []
    return hl, al


def match_block(item, stats):
    ev = item["ev"]
    comp = ev["competitions"][0]
    home = next(c for c in comp["competitors"] if c.get("homeAway") == "home")
    away = next(c for c in comp["competitors"] if c.get("homeAway") == "away")
    hid, aid = home["team"]["id"], away["team"]["id"]
    name = ev["status"]["type"].get("name", "")
    lines = [
        f"◉ {clock_label(ev)} | {home['team']['displayName']} {home.get('score', 0)}-"
        f"{away.get('score', 0)} {away['team']['displayName']}"
    ]

    hl, al = half_scores(home, away, item)
    consistent = (
        bool(hl and al)
        and sum(hl) == to_int(home.get("score"))
        and sum(al) == to_int(away.get("score"))
    )
    if consistent and name != "STATUS_FIRST_HALF":
        half = f"➡ 1re MT : {hl[0]}-{al[0]}"
        if name != "STATUS_HALFTIME" and len(hl) > 1 and len(al) > 1:
            half += f" | 2e MT : {hl[1]}-{al[1]}"
        lines.append("   " + half)

    st = stats.get(ev["id"])
    parts = []
    if st:
        for emoji, key, always in STATS:
            h = fmt(key, (st.get(hid) or {}).get(key))
            a = fmt(key, (st.get(aid) or {}).get(key))
            if h is None and a is None:
                continue
            h, a = h or "0", a or "0"
            if not always and h == "0" and a == "0":
                continue
            parts.append(f"{emoji}{h}-{a}")
    else:  # pas de statistiques : on compte les cartons dans les evenements
        yh, ya = card_counts(comp, hid, "yellowCard"), card_counts(comp, aid, "yellowCard")
        rh, ra = card_counts(comp, hid, "redCard"), card_counts(comp, aid, "redCard")
        if yh or ya:
            parts.append(f"🟨{yh}-{ya}")
        if rh or ra:
            parts.append(f"🟥{rh}-{ra}")
    if parts:
        lines.append("   " + " ".join(parts))
    return "\n".join(lines)


def build_posts(items, stats, banners):
    now = datetime.datetime.now(datetime.timezone.utc)
    header = f"⚽🚩 LIVE SCORE ➤ {now:%H:%M} - GMT\n"
    top = ("\n" + "\n".join(banners) + "\n") if banners else ""
    posts, cur, last = [], header + top, None
    for it in items:
        title = f"\n{it['title']}\n"
        block = match_block(it, stats) + "\n"
        add = (title if it["title"] != last else "") + block
        if len(cur) + len(add) + len(LEGEND) > MAX_CHARS:
            posts.append(cur.rstrip())
            cur = header + title + block
        else:
            cur += add
        last = it["title"]
    posts.append(cur.rstrip() + "\n" + LEGEND)
    return posts


# Equipes vues sur un autre site de scores (pour verifier la couverture d'ESPN)
KEYWORDS = ["Persiku", "PSMS", "Persipani", "Persinab", "Pasuruan", "Persibangga",
            "Thitsar", "Odishi", "Aragvi", "Donggala", "Persikutim", "Persiba"]


def coverage_report():
    """Rapport de couverture d'ESPN (affiche seulement en mode test)."""
    try:
        data = fetch_scoreboard("all")
    except Exception as e:
        print(f"Rapport : erreur {e}")
        return
    events = data["events"]
    counts = {}
    for ev in events:
        counts[state_of(ev) or "?"] = counts.get(state_of(ev) or "?", 0) + 1
    print(f"RAPPORT ESPN : {len(events)} match(s) hier+aujourd'hui, par etat : {counts}")
    names = [lg.get("name") for lg in data.get("leagues", []) if lg.get("name")]
    print(f"Competitions listees : {len(names)}")
    print("; ".join(names[:40]))
    live = [ev for ev in events if is_live(ev)]
    print(f"En direct chez ESPN : {len(live)}")
    for ev in live[:10]:
        c = ev["competitions"][0]["competitors"]
        print("  -", " vs ".join(x["team"]["displayName"] for x in c))
    found = []
    for ev in events:
        for c in ev["competitions"][0]["competitors"]:
            n = c["team"]["displayName"]
            if any(k.lower() in n.lower() for k in KEYWORDS):
                found.append(f"{n} ({state_of(ev)})")
    print("Equipes de l'autre site trouvees chez ESPN :", ", ".join(found) or "aucune")



def main():
    if TEST_POST:
        ok = publish("✅ Test : le bot de scores fonctionne.")
        sys.exit(0 if ok else 1)

    if DRY_RUN:
        coverage_report()
    state = load_state()
    items = collect()
    if not items:
        print("Aucun match en direct ni récent.")
        if state.get("goals") and not DRY_RUN:
            save_state({"goals": {}})
        return

    stats, extra = fetch_details(items)
    enrich(items, extra)
    banners, new_goals = goal_alerts(items, state)
    if banners:
        print(f"{len([b for b in banners if b.startswith('⚽ BUT')])} nouveau(x) but(s) prioritaire(s).")

    ok = True
    for post in build_posts(items, stats, banners):
        ok = publish(post) and ok
    if ok and not DRY_RUN:
        save_state({"goals": new_goals})
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
