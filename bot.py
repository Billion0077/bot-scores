import concurrent.futures
import datetime
import io
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # sans Pillow, les recaps partent en texte seul
    Image = None

PAGE_ID = os.environ["FB_PAGE_ID"]
PAGE_TOKEN = os.environ["FB_PAGE_TOKEN"]
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"
TEST_POST = os.environ.get("TEST_POST", "false").lower() == "true"

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
GRAPH_URL = "https://graph.facebook.com/v27.0"
MAX_CHARS = 60000  # Facebook accepte environ 63 000 caracteres par post
MAX_SUMMARIES = 1000  # statistiques pour tous les matchs détectés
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
BRAND_TAGS = "#INFOscore #INFOscoreLive #LiveScore"
MAX_LEAGUE_TAGS = 6


def bold(text):
    """Chiffres et lettres en gras (comme sur ScoreZone)."""
    out = []
    for ch in str(text):
        if "0" <= ch <= "9":
            out.append(chr(0x1D7CE + ord(ch) - 48))
        elif "A" <= ch <= "Z":
            out.append(chr(0x1D400 + ord(ch) - 65))
        elif "a" <= ch <= "z":
            out.append(chr(0x1D41A + ord(ch) - 97))
        else:
            out.append(ch)
    return "".join(out)


def hashtag(name):
    """'German 2. Bundesliga' -> '#German2Bundesliga'."""
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    words = re.sub(r"[^0-9A-Za-z ]", "", plain).split()
    tag = "".join(w[:1].upper() + w[1:] for w in words)
    return "#" + tag if tag else ""


def hashtags_for(items):
    """Marques + une etiquette par competition presente dans le post."""
    tags = []
    for it in items:
        tag = hashtag(it["league"])
        if tag and tag not in tags and it["league"] != UNNAMED:
            tags.append(tag)
    return BRAND_TAGS + (" " + " ".join(tags[:MAX_LEAGUE_TAGS]) if tags else "")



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


def goals_first_half(comp, hid, aid, th, ta):
    """Buts de la 1re mi-temps (domicile, exterieur), d'apres les buts du match.

    On range chaque but selon sa minute (45' ou moins = 1re mi-temps) et on verifie
    que le total correspond bien au score affiche. Sinon, on ne renvoie rien.
    """
    goals = [d for d in comp.get("details", []) if d.get("scoringPlay")]
    if not goals:
        return None
    for flip in (False, True):  # 2e essai : csc comptes pour l'adversaire
        first, total, ok = [0, 0], [0, 0], True
        for d in goals:
            tid = (d.get("team") or {}).get("id")
            idx = 0 if tid == hid else 1 if tid == aid else None
            m = re.match(r"\s*(\d+)", (d.get("clock") or {}).get("displayValue") or "")
            if idx is None or not m:
                ok = False
                break
            if flip and d.get("ownGoal"):
                idx = 1 - idx
            total[idx] += 1
            if int(m.group(1)) <= 45:
                first[idx] += 1
        if ok and total == [th, ta]:
            return first
    return None


def half_scores(home, away, comp, item, name):
    """Renvoie (1re mi-temps, 2e mi-temps) ; chacun est (dom, ext) ou None."""
    hid, aid = home["team"]["id"], away["team"]["id"]
    th, ta = to_int(home.get("score")), to_int(away.get("score"))
    if name == "STATUS_FIRST_HALF":
        return None, None
    if name == "STATUS_HALFTIME":  # a la pause, la 1re mi-temps = le score actuel
        return (th, ta), None

    first = (0, 0) if th == 0 and ta == 0 else None
    saved = item.get("ht_score")
    if first is None and saved:  # score releve a la mi-temps (le plus fiable)
        first = (saved[0], saved[1])
    if first is None:
        r = goals_first_half(comp, hid, aid, th, ta)
        if r:
            first = (r[0], r[1])
    if first is None:  # dernier recours : le decoupage par periode d'ESPN
        hl = [to_int(x.get("value")) for x in home.get("linescores", [])]
        al = [to_int(x.get("value")) for x in away.get("linescores", [])]
        if not (hl and al) and item.get("ls"):
            hl = item["ls"].get("home") or []
            al = item["ls"].get("away") or []
        if hl and al and sum(hl) == th and sum(al) == ta:
            first = (hl[0], al[0])
    if first is None:
        return None, None

    extra_time = any(k in name for k in ("EXTRA", "AET", "PEN", "SHOOTOUT"))
    if extra_time:
        return first, None
    second = (th - first[0], ta - first[1])
    if min(second) < 0:
        return None, None
    return first, second


def match_block(item, stats):
    ev = item["ev"]
    comp = ev["competitions"][0]
    home = next(c for c in comp["competitors"] if c.get("homeAway") == "home")
    away = next(c for c in comp["competitors"] if c.get("homeAway") == "away")
    hid, aid = home["team"]["id"], away["team"]["id"]
    name = ev["status"]["type"].get("name", "")
    score = bold(f"{home.get('score', 0)}-{away.get('score', 0)}")
    lines = [
        f"◉ {bold(clock_label(ev))} | {home['team']['displayName']} {score} "
        f"{away['team']['displayName']}"
    ]

    first, second = half_scores(home, away, comp, item, name)
    if first:
        half = f"➡ 1re MT : {first[0]}-{first[1]}"
        if second:
            half += f" | 2e MT : {second[0]}-{second[1]}"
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
    reserve = len(LEGEND) + 200  # place pour la legende et les hashtags
    groups, cur, cur_items, last = [], header + top, [], None
    for it in items:
        title = f"\n{it['title']}\n"
        block = match_block(it, stats) + "\n"
        add = (title if it["title"] != last else "") + block
        if len(cur) + len(add) + reserve > MAX_CHARS:
            groups.append((cur, cur_items))
            cur, cur_items = header + title + block, [it]
        else:
            cur += add
            cur_items.append(it)
        last = it["title"]
    groups.append((cur, cur_items))

    posts = []
    for i, (text, its) in enumerate(groups):
        tail = "\n" + LEGEND if i == len(groups) - 1 else ""
        posts.append(text.rstrip() + tail + "\n\n" + hashtags_for(its))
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



# ---------------------------------------------------------------- recap apres-match
MAX_RECAPS = None  # publier tous les matchs termines detectes
FONT_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]


def teams_of(ev):
    comp = ev["competitions"][0]
    home = next(c for c in comp["competitors"] if c.get("homeAway") == "home")
    away = next(c for c in comp["competitors"] if c.get("homeAway") == "away")
    return comp, home, away


def goal_list(comp, hid, aid, th, ta):
    """Buts du match : liste de (0 = domicile / 1 = exterieur, minute, buteur)."""
    goals = [d for d in comp.get("details", []) if d.get("scoringPlay")]
    first = None
    for flip in (False, True):  # 2e essai : csc comptes pour l'adversaire
        out, total = [], [0, 0]
        for d in goals:
            tid = (d.get("team") or {}).get("id")
            idx = 1 if tid == aid else 0
            if flip and d.get("ownGoal"):
                idx = 1 - idx
            total[idx] += 1
            who = ((d.get("athletesInvolved") or [{}])[0]).get("displayName", "?")
            minute = (d.get("clock") or {}).get("displayValue", "")
            tag = " (pen.)" if d.get("penaltyKick") else " (csc)" if d.get("ownGoal") else ""
            out.append((idx, minute, who + tag))
        if first is None:
            first = out
        if total == [th, ta]:
            return out
    return first or []


def red_cards(comp, aid):
    out = []
    for d in comp.get("details", []):
        if d.get("redCard"):
            who = ((d.get("athletesInvolved") or [{}])[0]).get("displayName", "?")
            minute = (d.get("clock") or {}).get("displayValue", "")
            out.append((1 if (d.get("team") or {}).get("id") == aid else 0, minute, who))
    return out


def stat_pair(stats, eid, hid, aid, key):
    st = stats.get(eid) or {}
    h = (st.get(hid) or {}).get(key)
    a = (st.get(aid) or {}).get(key)
    return h, a


def recap_sentences(h, a, hs, as_, stats, eid, hid, aid):
    if hs == as_:
        text = (f"Match nul et vierge entre {h} et {a} (0-0)." if hs == 0
                else f"Match nul {hs}-{as_} entre {h} et {a}.")
    else:
        if hs > as_:
            w, l, ws, ls_, where = h, a, hs, as_, "à domicile"
        else:
            w, l, ws, ls_, where = a, h, as_, hs, "à l'extérieur"
        if ws - ls_ >= 3:
            text = f"{w} écrase {l} {ws}-{ls_} {where} !"
        elif ls_ == 0:
            text = f"{w} s'impose {ws}-0 {where} face à {l}, sans encaisser."
        elif ws + ls_ >= 4:
            text = f"Match à buts : {w} l'emporte {ws}-{ls_} {where} face à {l}."
        else:
            text = f"{w} s'impose {ws}-{ls_} {where} face à {l}."
    try:  # une phrase sur la domination
        ph, pa = stat_pair(stats, eid, hid, aid, "possessionPct")
        sh, sa = stat_pair(stats, eid, hid, aid, "totalShots")
        ph, pa, sh, sa = float(ph), float(pa), to_int(sh), to_int(sa)
        dom, pos, tirs, autre = (h, ph, sh, sa) if ph >= pa else (a, pa, sa, sh)
        if pos >= 58:
            text += f" {dom} a dominé la possession ({round(pos)}%) avec {tirs} tirs contre {autre}."
    except (TypeError, ValueError):
        pass
    return text


def recap_caption(it, stats):
    ev = it["ev"]
    comp, home, away = teams_of(ev)
    hid, aid = home["team"]["id"], away["team"]["id"]
    h, a = home["team"]["displayName"], away["team"]["displayName"]
    hs, as_ = to_int(home.get("score")), to_int(away.get("score"))
    eid = ev["id"]
    label = clock_label(ev)
    lines = [
        f"🏁 {bold(label)} | 🏆 {it['league']}",
        f"{h} {bold(f'{hs}-{as_}')} {a}",
        "",
        recap_sentences(h, a, hs, as_, stats, eid, hid, aid),
    ]
    names = (h, a)
    goals = goal_list(comp, hid, aid, hs, as_)
    if goals:
        lines += ["", "⚽ Buteurs :"]
        lines += [f"⚽ {m} {who} ({names[i]})" for i, m, who in goals]
    reds = red_cards(comp, aid)
    if reds:
        lines += [f"🟥 {m} {who} ({names[i]})" for i, m, who in reds]

    rows = []
    for label2, key, pct in (("Possession", "possessionPct", True), ("Tirs", "totalShots", False),
                             ("Cadrés", "shotsOnTarget", False), ("Corners", "wonCorners", False),
                             ("Fautes", "foulsCommitted", False)):
        x, y = stat_pair(stats, eid, hid, aid, key)
        x, y = fmt(key, x), fmt(key, y)
        if x is not None and y is not None:
            rows.append(f"{label2} {x}-{y}")
    if rows:
        lines += ["", "📊 " + " | ".join(rows)]
    tags = " ".join(
        t for t in ("#INFOscore", hashtag(it["league"]), hashtag(h), hashtag(a), "#FullTime") if t
    )
    lines += ["", tags]
    return "\n".join(lines)


def _font(size):
    for p in FONT_PATHS:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def _fit(d, text, size, maxw):
    while size > 20 and d.textlength(text, font=_font(size)) > maxw:
        size -= 2
    return _font(size)


def _shield(d, cx, cy, w, h, label):
    pts = [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy + h * 0.12),
           (cx, cy + h / 2), (cx - w / 2, cy + h * 0.12)]
    d.polygon(pts, fill=(255, 255, 255), outline=(255, 214, 64))
    d.text((cx, cy - h * 0.05), label, font=_fit(d, label, 84, w - 40), fill=(8, 24, 64), anchor="mm")


def recap_image(it):
    """Carte du match (PNG) dessinee par le bot : ecussons neutres, score, buteurs."""
    if Image is None:
        return None
    ev = it["ev"]
    comp, home, away = teams_of(ev)
    hid, aid = home["team"]["id"], away["team"]["id"]
    hs, as_ = to_int(home.get("score")), to_int(away.get("score"))
    size = 1080
    img = Image.new("RGB", (size, size))
    d = ImageDraw.Draw(img)
    for y in range(size):
        t = y / size
        d.line([(0, y), (size, y)], fill=(int(8 + 14 * t), int(24 + 70 * t), int(64 + 150 * t)))

    d.text((size / 2, 80), "FULL TIME", font=_font(72), fill=(255, 255, 255), anchor="mm")
    d.text((size / 2, 160), it["league"], font=_fit(d, it["league"], 48, 980),
           fill=(255, 214, 64), anchor="mm")

    for cx, side in ((270, home), (810, away)):
        team = side["team"]
        abbr = (team.get("abbreviation") or team["displayName"][:3]).upper()
        _shield(d, cx, 330, 210, 250, abbr)
        words = team["displayName"].split()
        rows, cur = [], ""
        for w in words:
            if len(cur) + len(w) + 1 > 14 and cur:
                rows.append(cur)
                cur = w
            else:
                cur = (cur + " " + w).strip()
        rows.append(cur)
        for i, row in enumerate(rows[:2]):
            d.text((cx, 500 + i * 50), row, font=_fit(d, row, 44, 440), fill=(255, 255, 255), anchor="mm")

    d.text((size / 2, 680), f"{hs} - {as_}", font=_font(180), fill=(255, 255, 255), anchor="mm")
    d.text((size / 2, 785), clock_label(ev), font=_font(56), fill=(255, 214, 64), anchor="mm")

    cols = {0: [], 1: []}
    for idx, minute, who in goal_list(comp, hid, aid, hs, as_):
        cols[idx].append(f"{who.split(' (')[0]} {minute}")
    for cx, idx in ((270, 0), (810, 1)):
        for i, row in enumerate(cols[idx][:4]):
            d.text((cx, 870 + i * 40), row, font=_fit(d, row, 32, 440),
                   fill=(255, 255, 255), anchor="mm")

    d.text((size / 2, 1040), "INFOscore", font=_font(44), fill=(255, 255, 255), anchor="mm")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def post_photo(png, caption, eid):
    """Publie une image avec sa legende sur la page."""
    global errors
    if DRY_RUN:
        name = f"recap_{eid}.png"
        with open(name, "wb") as f:
            f.write(png)
        print(f"[TEST] image {name} ({len(png)} octets)\n{caption}\n")
        return True
    boundary = "----infoscore" + hex(abs(hash(eid)))[2:]
    body = b""
    for key, value in (("access_token", PAGE_TOKEN), ("message", caption)):
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n"
                 f"{value}\r\n").encode()
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"source\"; "
             f"filename=\"recap.png\"\r\nContent-Type: image/png\r\n\r\n").encode()
    body += png + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        f"{GRAPH_URL}/{PAGE_ID}/photos", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60):
            print(f"Image publiée ({len(png)} octets)")
            return True
    except urllib.error.HTTPError as e:
        print("Erreur Facebook (image) :", e.read().decode())
    except Exception as e:
        print("Erreur (image) :", e)
    errors += 1
    return False


def run_recaps(items, stats, done):
    """Poste le recap des matchs prioritaires termines (une seule fois par match)."""
    done = list(done)
    todo = [it for it in items
            if state_of(it["ev"]) == "post" and it["ev"]["id"] not in done]
    for it in todo:
        caption = recap_caption(it, stats)
        png = None
        try:
            png = recap_image(it)
        except Exception as e:
            print(f"Image impossible ({e}) : recap en texte seul")
        ok = post_photo(png, caption, it["ev"]["id"]) if png else publish(caption)
        if ok and not DRY_RUN:
            done.append(it["ev"]["id"])
    return done


def remember_halftime(items, state):
    """Retient le score de chaque match vu a la mi-temps (pour afficher '1re MT' ensuite)."""
    saved = state.get("ht", {})
    ht = {}
    for it in items:
        ev = it["ev"]
        eid = ev["id"]
        comp = ev["competitions"][0]
        if (ev["status"]["type"].get("name") == "STATUS_HALFTIME"):
            home = next(c for c in comp["competitors"] if c.get("homeAway") == "home")
            away = next(c for c in comp["competitors"] if c.get("homeAway") == "away")
            ht[eid] = [to_int(home.get("score")), to_int(away.get("score"))]
        elif eid in saved:
            ht[eid] = saved[eid]
        if eid in ht:
            it["ht_score"] = ht[eid]
    return ht



def publish_daily_schedule(state):
    """Publie une fois par jour à 08:00 UTC la liste des matchs du jour."""
    now = datetime.datetime.now(datetime.timezone.utc)
    today_key = now.date().isoformat()
    if now.hour != 8 or now.minute > 4 or state.get("daily_schedule_date") == today_key:
        return state.get("daily_schedule_date")

    try:
        data = fetch_scoreboard("all")
    except Exception as e:
        print(f"Programme du jour : erreur ESPN : {e}")
        return state.get("daily_schedule_date")

    leagues = {str(x.get("id")): x.get("name") for x in data.get("leagues", [])}
    fixtures = []
    for ev in data.get("events", []):
        if state_of(ev) != "pre":
            continue
        try:
            kickoff = datetime.datetime.fromisoformat((ev.get("date") or "").replace("Z", "+00:00"))
            if kickoff.date() != now.date():
                continue
            comp = ev["competitions"][0]
            home = next(c for c in comp["competitors"] if c.get("homeAway") == "home")
            away = next(c for c in comp["competitors"] if c.get("homeAway") == "away")
            league = league_name(ev, leagues)
            fixtures.append((kickoff, league, home["team"]["displayName"], away["team"]["displayName"]))
        except (KeyError, IndexError, StopIteration, TypeError, ValueError):
            continue

    fixtures.sort(key=lambda x: (x[0], x[1]))
    if not fixtures:
        message = f"📅 PROGRAMME FOOTBALL — {now:%d/%m/%Y}\n\nAucun match programmé trouvé dans le flux ESPN aujourd'hui.\n\n#INFOscore"
    else:
        lines = [f"📅 PROGRAMME FOOTBALL — {now:%d/%m/%Y}", "", "Les rencontres du jour :"]
        last_league = None
        for kickoff, league, home, away in fixtures:
            if league != last_league:
                lines.append(f"\n🏆 {league}")
                last_league = league
            lines.append(f"{kickoff:%H:%M} GMT | {home} – {away}")
        lines += ["", "#INFOscore #Football"]
        message = "\n".join(lines)

        if publish(message):
            return today_key
    return state.get("daily_schedule_date")

def main():
    if TEST_POST:
        ok = publish("✅ Test : le bot INFOscore fonctionne.")
        sys.exit(0 if ok else 1)

    state = load_state()
    daily_date = publish_daily_schedule(state)
    items = collect()
    recap_ids = state.get("recap", [])
    ht = state.get("ht", {})

    if items:
        stats, extra = fetch_details(items)
        enrich(items, extra)
        ht = remember_halftime(items, state)
        try:
            recap_ids = run_recaps(items, stats, recap_ids)
        except Exception as e:
            print(f"Récap après-match : erreur {e}")
    else:
        print("Aucun match en cours ou terminé récemment.")

    if not DRY_RUN:
        save_state({
            "goals": {},  # les alertes de buts en direct sont désactivées
            "ht": ht,
            "recap": recap_ids[-3000:],
            "daily_schedule_date": daily_date,
        })
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
