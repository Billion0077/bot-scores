#!/usr/bin/env python3
"""
INFOscore bot — version corrigée (26 déc 2026) + mise à jour 26 déc 2026 (soir)
Nouveautés de cette version :
  - Un seul post LIVE SCORE, MODIFIÉ sur place toutes les 5 min (plus de
    nouveau post toutes les 5 min), supprimé quand plus aucun match en direct
  - Récaps après-match gardés 15 à 30 minutes puis SUPPRIMÉS (délai pour
    corriger les statistiques)
  - Programme du matin (8 h, GMT) limité aux grands championnats, par ordre
    de priorité
  - Mode test (DRY_RUN) : n'écrit plus dans le fichier d'état
Fonctionnalités :
  - Scores live toutes les ~5 min (cron-job.org)
  - Alertes buts en direct pour les matchs prioritaires (buteur + score en tête)
  - Récaps image des matchs terminés (logos réels ESPN, une seule fois)
  - Programme quotidien à partir de 08h UTC
Corrections :
  - Fenêtre de détection élargie (36 h, plus de filtre 130 min trop court)
  - Programme 08h robuste (heure >= 08h + pas encore publié aujourd'hui)
  - Tous les matchs terminés publiés (MAX_RECAPS = None)
  - État propre (goals / recap / ht / daily_schedule_date)
  - Gratuit (ESPN + Pillow uniquement)
"""

import concurrent.futures
import datetime
import hashlib
import io
import json
import os
import random
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    Image = None

PAGE_ID = os.environ.get("FB_PAGE_ID", "")
PAGE_TOKEN = os.environ.get("FB_PAGE_TOKEN", "")
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"
TEST_POST = os.environ.get("TEST_POST", "false").lower() == "true"

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
GRAPH_URL = "https://graph.facebook.com/v27.0"
MAX_CHARS = 60000
MAX_SUMMARIES = 1000
# Ancienne valeur 130 min trop restrictive → on accepte tous les matchs "post"
# dont le coup d'envoi date d'au plus 36 h (sécurité anti-anciens matchs)
FINISHED_MAX_AGE_HOURS = 36
STATE_FILE = "state_goals.json"

# Deuxième source, gratuite elle aussi : TheSportsDB (clé de test publique "123").
# ESPN ne couvre pas tous les championnats du monde (Thaïlande, Indonésie,
# Éthiopie, Pays de Galles, Syrie, Cambodge…) ; pour les matchs en direct de
# ces championnats, le bot complète avec TheSportsDB (score + minute + logos).
TSDB_BASE = "https://www.thesportsdb.com/api/v1/json/123"
TSDB_COUNTRIES = [
    ("welsh", ("🏴󠁧󠁢󠁷󠁬󠁳󠁿", "Wales")), ("cymru", ("🏴󠁧󠁢󠁷󠁬󠁳󠁿", "Wales")),
    ("thai", ("🇹🇭", "Thailand")), ("indonesian", ("🇮🇩", "Indonesia")),
    ("ethiopian", ("🇪🇹", "Ethiopia")), ("syrian", ("🇸🇾", "Syria")),
    ("cambodian", ("🇰🇭", "Cambodia")), ("ghanaian", ("🇬🇭", "Ghana")),
    ("tunisian", ("🇹🇳", "Tunisia")), ("egyptian", ("🇪🇬", "Egypt")),
    ("algerian", ("🇩🇿", "Algeria")), ("moroccan", ("🇲🇦", "Morocco")),
    ("nigerian", ("🇳🇬", "Nigeria")), ("kenyan", ("🇰🇪", "Kenya")),
    ("tanzania", ("🇹🇿", "Tanzania")), ("uganda", ("🇺🇬", "Uganda")),
    ("zimbabwe", ("🇿🇼", "Zimbabwe")), ("zambia", ("🇿🇲", "Zambia")),
    ("burkina", ("🇧🇫", "Burkina Faso")), ("senegal", ("🇸🇳", "Senegal")),
    ("japanese", ("🇯🇵", "Japan")), ("korean", ("🇰🇷", "South Korea")),
    ("chinese", ("🇨🇳", "China")), ("vietnam", ("🇻🇳", "Vietnam")),
    ("indian", ("🇮🇳", "India")), ("saudi", ("🇸🇦", "Saudi Arabia")),
    ("qatari", ("🇶🇦", "Qatar")), ("iraqi", ("🇮🇶", "Iraq")),
    ("jordan", ("🇯🇴", "Jordan")), ("kuwait", ("🇰🇼", "Kuwait")),
    ("oman", ("🇴🇲", "Oman")), ("bahrain", ("🇧🇭", "Bahrain")),
    ("emirates", ("🇦🇪", "UAE")), ("uae", ("🇦🇪", "UAE")), ("qatar", ("🇶🇦", "Qatar")), ("rwandan", ("🇷🇼", "Rwanda")), ("rwanda", ("🇷🇼", "Rwanda")), ("sudan", ("🇸🇩", "Sudan")), ("ghana", ("🇬🇭", "Ghana")), ("zambia", ("🇿🇲", "Zambia")), ("tanzanian", ("🇹🇿", "Tanzania")), ("ugandan", ("🇺🇬", "Uganda")), ("malawi", ("🇲🇼", "Malawi")), ("mozambiq", ("🇲🇿", "Mozambique")), ("angola", ("🇦🇴", "Angola")), ("congo", ("🇨🇬", "Congo")), ("ivory", ("🇨🇮", "Ivory Coast")), ("cameroon", ("🇨🇲", "Cameroon")), ("mali", ("🇲🇱", "Mali")), ("guinea", ("🇬🇳", "Guinea")), ("libya", ("🇱🇾", "Libya")), ("bangladesh", ("🇧🇩", "Bangladesh")),
    ("pakistan", ("🇵🇰", "Pakistan")), ("singapore", ("🇸🇬", "Singapore")),
    ("malaysia", ("🇲🇾", "Malaysia")), ("myanmar", ("🇲🇲", "Myanmar")),
    ("philippine", ("🇵🇭", "Philippines")), ("hong kong", ("🇭🇰", "Hong Kong")),
    ("taiwan", ("🇹🇼", "Taiwan")), ("australian", ("🇦🇺", "Australia")),
    ("scottish", ("🏴󠁧󠁢󠁳󠁣󠁴󠁿", "Scotland")), ("english", ("🏴󠁧󠁢󠁥󠁮󠁧󠁿", "England")),
    ("irish", ("🇮🇪", "Ireland")), ("icelandic", ("🇮🇸", "Iceland")),
    ("faroese", ("🇫🇴", "Faroe Islands")), ("latvian", ("🇱🇻", "Latvia")),
    ("lithuanian", ("🇱🇹", "Lithuania")), ("estonian", ("🇪🇪", "Estonia")),
    ("belarus", ("🇧🇾", "Belarus")), ("kazakh", ("🇰🇿", "Kazakhstan")),
    ("uzbek", ("🇺🇿", "Uzbekistan")), ("georgian", ("🇬🇪", "Georgia")),
    ("armenian", ("🇦🇲", "Armenia")), ("azerbaijan", ("🇦🇿", "Azerbaijan")),
    ("moldov", ("🇲🇩", "Moldova")), ("albanian", ("🇦🇱", "Albania")),
    ("kosov", ("🇽🇰", "Kosovo")), ("macedon", ("🇲🇰", "North Macedonia")),
    ("montenegr", ("🇲🇪", "Montenegro")), ("bosnian", ("🇧🇦", "Bosnia")),
    ("serbian", ("🇷🇸", "Serbia")), ("croatian", ("🇭🇷", "Croatia")),
    ("slovenian", ("🇸🇮", "Slovenia")), ("slovak", ("🇸🇰", "Slovakia")),
    ("czech", ("🇨🇿", "Czechia")), ("polish", ("🇵🇱", "Poland")),
    ("hungarian", ("🇭🇺", "Hungary")), ("romanian", ("🇷🇴", "Romania")),
    ("bulgarian", ("🇧🇬", "Bulgaria")), ("greek", ("🇬🇷", "Greece")),
    ("turkish", ("🇹🇷", "Turkey")), ("israeli", ("🇮🇱", "Israel")),
    ("cypriot", ("🇨🇾", "Cyprus")), ("malta", ("🇲🇹", "Malta")),
    ("luxembourg", ("🇱🇺", "Luxembourg")), ("austrian", ("🇦🇹", "Austria")),
    ("swiss", ("🇨🇭", "Switzerland")), ("dutch", ("🇳🇱", "Netherlands")),
    ("portuguese", ("🇵🇹", "Portugal")), ("belgian", ("🇧🇪", "Belgium")),
    ("french", ("🇫🇷", "France")), ("german", ("🇩🇪", "Germany")),
    ("italian", ("🇮🇹", "Italy")), ("spanish", ("🇪🇸", "Spain")),
    ("brazilian", ("🇧🇷", "Brazil")), ("argentin", ("🇦🇷", "Argentina")),
    ("mexican", ("🇲🇽", "Mexico")), ("colombian", ("🇨🇴", "Colombia")),
    ("chile", ("🇨🇱", "Chile")), ("uruguay", ("🇺🇾", "Uruguay")),
    ("ecuador", ("🇪🇨", "Ecuador")), ("peruvian", ("🇵🇪", "Peru")),
    ("venezuel", ("🇻🇪", "Venezuela")), ("bolivian", ("🇧🇴", "Bolivia")),
    ("paraguay", ("🇵🇾", "Paraguay")), ("usa", ("🇺🇸", "USA")),
    ("american", ("🇺🇸", "USA")), ("canada", ("🇨🇦", "Canada")),
    ("costa rican", ("🇨🇷", "Costa Rica")), ("hondur", ("🇭🇳", "Honduras")),
    ("guatemal", ("🇬🇹", "Guatemala")), ("salvador", ("🇸🇻", "El Salvador")),
    ("panama", ("🇵🇦", "Panama")), ("jamaica", ("🇯🇲", "Jamaica")),
    ("new zealand", ("🇳🇿", "New Zealand")), ("south africa", ("🇿🇦", "South Africa")),
]
TSDB_TRACKED_FILE = "state_tsdb.json"
RECAP_MIN_MINUTES = 15      # temps minimum d'affichage d'un récap après la fin du match
RECAP_MAX_MINUTES = 30      # temps maximum (tirage aléatoire entre les deux)
LIVE_MIN_MINUTES = 15       # durée de vie d'un post LIVE SCORE (nouveau toutes les 5 min)
LIVE_MAX_MINUTES = 30
FT_HOLD_MIN_MINUTES = 10
FT_HOLD_MAX_MINUTES = 10
UNNAMED = "Autres compétitions"

PRIORITY = [
    ("uefa.champions", "🇪🇺", "Europe", "UEFA Champions League"),
    ("uefa.europa", "🇪🇺", "Europe", "UEFA Europa League"),
    ("uefa.europa.conf", "🇪🇺", "Europe", "UEFA Conference League"),
    ("caf.nations", "🌍", "Afrique", "Coupe d'Afrique des Nations (CAN)"),
    ("eng.1", "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "England", "Premier League"),
    ("esp.1", "🇪🇸", "Spain", "LaLiga"),
    ("ita.1", "🇮🇹", "Italy", "Serie A"),
    ("ger.1", "🇩🇪", "Germany", "Bundesliga"),
    ("fra.1", "🇫🇷", "France", "Ligue 1"),
    ("eng.fa", "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "England", "FA Cup"),
    ("eng.league_cup", "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "England", "Carabao Cup"),
    ("esp.copa_del_rey", "🇪🇸", "Spain", "Copa del Rey"),
    ("ita.coppa_italia", "🇮🇹", "Italy", "Coppa Italia"),
    ("ger.dfb_pokal", "🇩🇪", "Germany", "DFB Pokal"),
    ("fra.coupe_de_france", "🇫🇷", "France", "Coupe de France"),
    ("uefa.super_cup", "🇪🇺", "Europe", "UEFA Super Cup"),
    ("fifa.cwc", "🌍", "World", "FIFA Club World Cup"),
]

# Championnats « importants » (grands championnats, Ligue des Champions, Ligue
# Europa, Ligue Conférence, CAN) : affiche publiée systématiquement dès la fin
# du match, à toute heure.
IMPORTANT_SLUGS = {
    "uefa.champions", "uefa.europa", "uefa.europa.conf", "caf.nations",
    "eng.1", "esp.1", "ita.1", "ger.1", "fra.1",
}
# Coupes : affichage prioritaire, mais UNE SEULE affiche par intervalle de
# 5 minutes (les coupes ont beaucoup de matchs, pas de publication pour tous).
CUP_SLUGS = {
    "eng.fa", "eng.league_cup", "esp.copa_del_rey", "ita.coppa_italia",
    "ger.dfb_pokal", "fra.coupe_de_france", "uefa.super_cup", "fifa.cwc",
}

# Ordre de préférence des autres championnats (en bas du post).
# Les championnats non listés viennent après, par ordre alphabétique.
OTHER_ORDER = [
    "eng.2", "ita.2", "esp.2", "ger.2", "fra.2",
    "sco.1", "bel.1", "por.1", "ned.1", "tur.1", "gre.1", "sui.1", "aut.1",
    "bra.1", "arg.1", "mex.1", "usa.1", "ksa.1", "jpn.1", "chn.1", "kor.1",
    "crc.1", "aus.1", "ind.1", "idn.1", "tha.1", "vie.1", "egy.1", "mar.1",
]

COUNTRIES = {
    "eng": ("🏴󠁧󠁢󠁥󠁮󠁧󠁿", "England"), "sco": ("🏴󠁧󠁢󠁳󠁣󠁴󠁿", "Scotland"), "wal": ("🏴󠁧󠁢󠁷󠁬󠁳󠁿", "Wales"),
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

# (emoji, clé ESPN, libellé anglais, libellé français)
STATS = [
    ("⛳", "wonCorners", "Corner kicks", "Corners"),
    ("🟨", "yellowCards", "Yellow cards", "Cartons jaunes"),
    ("🟥", "redCards", "Red cards", "Cartons rouges"),
    ("⛔", "offsides", "Offsides", "Hors-jeu"),
    ("🔁", "substitutions", "Substitutions", "Remplacements"),
    ("🧤", "saves", "Saves", "Arrêts"),
    ("🏹", "totalShots", "Total shots", "Total des tirs"),
    ("🎯", "shotsOnTarget", "Shots on target", "Tirs cadrés"),
    ("⚖️", "penaltyKickShots", "Penalties", "Penalty"),
    ("⚠️", "foulsCommitted", "Fouls", "Fautes"),
    ("🅿️", "possessionPct", "Possession", "Possession"),
]

LEGEND = (
    "\n━━━━━━━━━━━━━━\n"
    + "".join(f"{e} {en}" + (f" ({fr})" if fr != en else "") + "\n" for e, _k, en, fr in STATS)
    + "━━━━━━━━━━━━━━"
)

TEMPLATES = ["dates={d}&limit=1000", "dates={d}", ""]
QUERY = {}
errors = 0


# ---------------------------------------------------------------- réseau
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
    """Publie un texte sur la page Facebook. Renvoie l'id du post (ou None)."""
    global errors
    if DRY_RUN:
        print("[TEST]\n" + message[:500] + ("..." if len(message) > 500 else "") + "\n")
        return "dry-run"
    if not PAGE_ID or not PAGE_TOKEN:
        print("FB_PAGE_ID / FB_PAGE_TOKEN manquants")
        errors += 1
        return None
    data = urllib.parse.urlencode(
        {"message": message, "access_token": PAGE_TOKEN}
    ).encode()
    req = urllib.request.Request(f"{GRAPH_URL}/{PAGE_ID}/feed", data=data)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.load(resp)
        post_id = payload.get("id")
        print(f"Publié ({len(message)} caractères) -> {post_id}")
        return post_id
    except urllib.error.HTTPError as e:
        print("Erreur Facebook :", e.read().decode())
    except Exception as e:
        print("Erreur :", e)
    errors += 1
    return None


def update_post(post_id, message):
    """Modifie le texte d'un post existant (même post, pas de nouveau)."""
    global errors
    if not post_id:
        return False
    if DRY_RUN:
        print(f"[TEST] mise à jour du post {post_id}\n{message[:300]}...\n")
        return True
    if not PAGE_TOKEN:
        return False
    data = urllib.parse.urlencode(
        {"message": message, "access_token": PAGE_TOKEN}
    ).encode()
    req = urllib.request.Request(f"{GRAPH_URL}/{post_id}", data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30):
            print(f"Post {post_id} mis à jour ({len(message)} caractères)")
            return True
    except urllib.error.HTTPError as e:
        print("Erreur Facebook (mise à jour) :", e.read().decode())
    except Exception as e:
        print("Erreur (mise à jour) :", e)
    errors += 1
    return False


def delete_post(post_id):
    """Supprime un post de la page."""
    global errors
    if not post_id:
        return False
    if DRY_RUN:
        print(f"[TEST] suppression du post {post_id}")
        return True
    if not PAGE_TOKEN:
        return False
    query = urllib.parse.urlencode({"access_token": PAGE_TOKEN})
    req = urllib.request.Request(f"{GRAPH_URL}/{post_id}?{query}", method="DELETE")
    try:
        with urllib.request.urlopen(req, timeout=30):
            print(f"Post {post_id} supprimé")
            return True
    except urllib.error.HTTPError as e:
        print("Erreur Facebook (suppression) :", e.read().decode())
    except Exception as e:
        print("Erreur (suppression) :", e)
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
            for d in (days if tpl else [None]):
                q = tpl.replace("{d}", f"{d:%Y%m%d}") if d else tpl
                data = get(f"{BASE}/{slug}/scoreboard" + (f"?{q}" if q else ""))
                leagues += data.get("leagues", [])
                for ev in data.get("events", []):
                    if ev["id"] not in seen:
                        seen.add(ev["id"])
                        events.append(ev)
            if kind not in QUERY:
                QUERY[kind] = tpl
                print(f"Format ESPN retenu ({kind}) : {tpl or 'aucun'}")
            return {"events": events, "leagues": leagues}
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 400:
                continue
            raise
    raise last


# ---------------------------------------------------------------- état
def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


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
    """
    Match en cours OU match terminé récemment.
    Correction : on n'utilise plus la fenêtre restrictive de 130 min
    basée uniquement sur l'heure de coup d'envoi.
    On accepte tout match 'post' dont le coup d'envoi date de moins de 36 h.
    """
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
    age_h = (datetime.datetime.now(datetime.timezone.utc) - d).total_seconds() / 3600
    return 0 <= age_h <= FINISHED_MAX_AGE_HOURS


def league_name(ev, names):
    lg = ev.get("league")
    if isinstance(lg, dict) and lg.get("name"):
        return lg["name"]
    for part in (ev.get("uid") or "").split("~"):
        if part.startswith("l:") and names.get(part[2:]):
            return names[part[2:]]
    return UNNAMED


def _norm_name(text):
    plain = unicodedata.normalize("NFKD", (text or "").lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", plain)


def _tsdb_country(league):
    low = (league or "").lower()
    for key, value in TSDB_COUNTRIES:
        if key in low:
            return value
    return ("🏳️", None)


def _tsdb_event(raw, state="in", status_name="STATUS_SECOND_HALF", clock=None):
    """Convertit un match TheSportsDB au format ESPN utilisé par le reste du code."""
    home = (raw.get("strHomeTeam") or "").strip()
    away = (raw.get("strAwayTeam") or "").strip()
    league = (raw.get("strLeague") or UNNAMED).strip()
    flag, country = _tsdb_country(league)
    title = f"{flag} {country} ❥ {league}" if country else f"{flag} {league}"
    ts = raw.get("strTimestamp") or raw.get("dateEvent") or ""
    if ts and not ts.endswith("Z"):
        ts += "Z"
    return {
        "ev": {
            "id": f"tsdb{raw.get('idEvent')}",
            "uid": f"tsdb:{raw.get('idEvent')}",
            "date": ts or None,
            "name": f"{home} vs {away}",
            "status": {
                "type": {"state": state, "name": status_name, "detail": status_name,
                         "shortDetail": clock or status_name},
                "displayClock": clock or "",
                "clock": None,
            },
            "competitions": [{
                "competitors": [
                    {"homeAway": "home", "score": raw.get("intHomeScore") or "0",
                     "team": {"id": f"tsdb{raw.get('idHomeTeam')}", "displayName": home,
                              "logo": raw.get("strHomeTeamBadge")}},
                    {"homeAway": "away", "score": raw.get("intAwayScore") or "0",
                     "team": {"id": f"tsdb{raw.get('idAwayTeam')}", "displayName": away,
                              "logo": raw.get("strAwayTeamBadge")}},
                ],
                "details": [],
            }],
        },
        "priority": False, "order": 99, "slug": "tsdb",
        "flag": flag, "country": country, "league": league,
        "title": title, "sort": (1, 700, league.lower()), "ls": None,
        "no_halves": False, "important": False, "cup": False,
    }


def _same_team(a, b):
    """Vrai si deux noms désignent la même équipe (ex. « Royal Charleroi SC » / « Charleroi »)."""
    a, b = _norm_name(a), _norm_name(b)
    if not a or not b:
        return False
    return a == b or a in b or b in a


def _minutes_since(stamp):
    """Minutes écoulées depuis le coup d'envoi (UTC), ou None."""
    try:
        d = datetime.datetime.fromisoformat((stamp or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return (datetime.datetime.now(datetime.timezone.utc) - d).total_seconds() / 60


def fetch_tsdb_live(existing_pairs):
    """Matchs en direct des championnats que ESPN ne couvre pas (TheSportsDB)."""
    try:
        data = get(f"{TSDB_BASE}/livescore.php?s=Soccer")
    except Exception as e:
        print(f"TheSportsDB : erreur {e}")
        return [], {}
    items, tracking = [], {}
    for raw in data.get("livescore") or []:
        if (raw.get("strSport") or "").lower() != "soccer":
            continue
        home, away = (raw.get("strHomeTeam") or "").strip(), (raw.get("strAwayTeam") or "").strip()
        if not home or not away:
            continue
        if any(
            (_same_team(home, eh) and _same_team(away, ea))
            or (_same_team(home, ea) and _same_team(away, eh))
            for eh, ea in existing_pairs
        ):
            continue  # déjà couvert par ESPN
        status = (raw.get("strStatus") or "").strip().upper()
        age = _minutes_since(raw.get("strTimestamp"))
        over = status in ("FT", "AET", "MATCH FINISHED") and age is not None and age <= 360
        # bloqué en 2e mi-temps plus de 2 h 30 après le coup d'envoi : terminé
        stuck = status in ("2H", "2ND HALF") and age is not None and 150 <= age <= 360
        if over or stuck:
            items.append(_tsdb_event(raw, "post", "STATUS_FULL_TIME", "FT"))
            continue
        if status not in ("1H", "2H", "HT", "ET", "PEN", "LIVE", "1ST HALF", "2ND HALF"):
            continue
        progress = str(raw.get("strProgress") or "").strip()
        if status == "HT":
            name, clock = "STATUS_HALFTIME", "HT"
        elif status in ("ET", "PEN"):
            name, clock = "STATUS_OVERTIME", status
        else:
            name = "STATUS_FIRST_HALF" if status in ("1H", "1ST HALF") else "STATUS_SECOND_HALF"
            clock = progress + "'" if progress.isdigit() else "LIVE"
        items.append(_tsdb_event(raw, "in", name, clock))
        tracking[str(raw.get("idEvent"))] = {
            k: raw.get(k) for k in (
                "idEvent", "idHomeTeam", "idAwayTeam", "strHomeTeam", "strAwayTeam",
                "strHomeTeamBadge", "strAwayTeamBadge", "strLeague", "strTimestamp",
            )
        }
    print(f"TheSportsDB : {len(items)} match(s) en direct hors ESPN.")
    return items, tracking


def fetch_tsdb_finished(previous_tracking, current_tracking):
    """Un match suivi en direct qui a disparu du livescore → score final."""
    done = []
    for eid, raw in (previous_tracking or {}).items():
        if eid in current_tracking:
            continue
        try:
            data = get(f"{TSDB_BASE}/lookupevent.php?id={eid}")
            events = data.get("events") or data.get("event") or []
        except Exception as e:
            print(f"TheSportsDB (fin {eid}) : erreur {e}")
            continue
        if not events:
            continue
        ev = events[0]
        status = (ev.get("strStatus") or "").strip().upper()
        if status in ("1H", "2H", "HT", "ET", "PEN", "LIVE", "NS", "NOT STARTED", ""):
            continue
        if ev.get("intHomeScore") is None or ev.get("intAwayScore") is None:
            continue
        done.append(_tsdb_event(ev, "post", "STATUS_FULL_TIME", "FT"))
    return done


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
                    "important": slug in IMPORTANT_SLUGS, "cup": slug in CUP_SLUGS,
                }
    n_priority = len(found)
    try:
        data = fetch_scoreboard("all")
        names = {str(lg.get("id")): lg.get("name") for lg in data["leagues"]}
        for ev in data["events"]:
            if wanted(ev) and ev["id"] not in found:
                found[ev["id"]] = {
                    "ev": ev, "priority": False, "order": 99, "slug": None,
                    "flag": "🏳️", "country": None, "league": league_name(ev, names),
                    "important": False, "cup": False,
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
    subs = {}
    for e in data.get("keyEvents") or []:
        if "substitution" in ((e.get("type") or {}).get("type") or "").lower():
            tid = (e.get("team") or {}).get("id")
            subs[tid] = subs.get(tid, 0) + 1
    if subs:
        for tid in teams:
            teams[tid]["substitutions"] = str(subs.get(tid, 0))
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


TSDB_MAX_STATS = 20  # limite gratuite : 30 requêtes/minute pour tout le bot
TSDB_STAT_KEYS = {
    "cornerkicks": "wonCorners", "corners": "wonCorners",
    "yellowcards": "yellowCards", "redcards": "redCards", "offsides": "offsides",
    "substitutions": "substitutions", "goalkeepersaves": "saves", "saves": "saves",
    "totalshots": "totalShots", "shotsongoal": "shotsOnTarget",
    "shotsontarget": "shotsOnTarget", "penalties": "penaltyKickShots",
    "fouls": "foulsCommitted", "ballpossession": "possessionPct", "possession": "possessionPct",
}


def fetch_tsdb_stats(items):
    """Statistiques TheSportsDB (5 lignes maximum par match avec la clé gratuite)."""
    out = {}
    # à chaque passage, les matchs terminés ou à la pause en premier
    due = sorted(
        (x for x in items if x.get("slug") == "tsdb"),
        key=lambda x: not (state_of(x["ev"]) == "post"
                           or x["ev"]["status"]["type"]["name"] == "STATUS_HALFTIME"))
    for it in due[:TSDB_MAX_STATS]:
        ev = it["ev"]
        eid = ev["id"]
        try:
            data = get(f"{TSDB_BASE}/lookupeventstats.php?id={eid[4:]}")
        except Exception as e:
            print(f"TheSportsDB (stats {eid[4:]}) : erreur {e}")
            if getattr(e, "code", None) == 429:
                break  # limite atteinte : on reprendra au prochain passage
            continue
        _comp, home, away = teams_of(ev)
        h, a = {}, {}
        for row in data.get("eventstats") or []:
            key = TSDB_STAT_KEYS.get(_norm_name(row.get("strStat")))
            if not key:
                continue
            for side, field in ((h, "intHome"), (a, "intAway")):
                value = row.get(field)
                if value not in (None, ""):
                    side[key] = str(value).rstrip("%")
        if h or a:
            out[eid] = {home["team"]["id"]: h, away["team"]["id"]: a}
    print(f"TheSportsDB : statistiques pour {len(out)} match(s).")
    return out


def fetch_details(items):
    """Lit en parallèle les statistiques, mi-temps et nom de compétition."""
    stats, extra = fetch_tsdb_stats(items), {}
    items = [it for it in items if it.get("slug") != "tsdb"]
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
        if it.get("slug") == "tsdb":
            continue
        info = extra.get(it["ev"]["id"]) or {}
        it["ls"] = info.get("ls")
        if not it["priority"]:
            if info.get("league") and it["league"] == UNNAMED:
                it["league"] = info["league"]
            code = (info.get("slug") or "").split(".")[0]
            it["flag"], it["country"] = COUNTRIES.get(code, ("🏳️", None))
        if it["country"]:
            it["title"] = f"{it['flag']} {it['country']} ❥ {it['league']}"
        else:
            it["title"] = f"{it['flag']} {it['league']}"
        if it["priority"]:
            it["sort"] = (0, it["order"], "")
        elif it["league"] == UNNAMED:
            it["sort"] = (2, 999, it["title"])
        else:
            slug = info.get("slug") or ""
            if slug in IMPORTANT_SLUGS:
                it["important"] = True
            if slug in CUP_SLUGS:
                it["cup"] = True
            rank = OTHER_ORDER.index(slug) if slug in OTHER_ORDER else 500
            it["sort"] = (1, rank, it["title"].lstrip("🏳️ ").strip().lower())
    items.sort(key=lambda it: it["sort"])


# ---------------------------------------------------------------- buts (désactivé dans main)
def goal_alerts(items, state):
    """Détecte les nouveaux buts des matchs prioritaires en direct (non utilisé)."""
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
        else:
            base = total if (ev["status"].get("clock") or 0) > 600 else 0
        new[eid] = total
        if total <= base:
            continue
        goals = sorted(
            (d for d in comp.get("details", []) if d.get("scoringPlay")),
            key=lambda d: (d.get("clock") or {}).get("value") or 0,
        )
        hname, aname = home["team"]["displayName"], away["team"]["displayName"]
        hid, aid = home["team"]["id"], away["team"]["id"]
        # Reconstituer le score à chaque but (pour afficher le nouveau score exact)
        timeline, running = [], [0, 0]
        for d in goals:
            tid = (d.get("team") or {}).get("id")
            idx = 0 if tid == hid else 1 if tid == aid else None
            if idx is None:
                continue
            running[idx] += 1
            timeline.append((d, running[0], running[1]))
        for d, sh, sa in timeline[-(total - base):]:
            who = ((d.get("athletesInvolved") or [{}])[0]).get("displayName", "?")
            extra = " (pen.)" if d.get("penaltyKick") else " (csc)" if d.get("ownGoal") else ""
            minute = (d.get("clock") or {}).get("displayValue", "") or clock_label(ev)
            tid = (d.get("team") or {}).get("id")
            team = hname if tid == hid else aname if tid == aid else ""
            if not timeline:
                sh, sa = to_int(home.get("score")), to_int(away.get("score"))
            head = f"⚽ BUT ! {minute}" + (f" — {team}" if team else "")
            lines.append(
                head + "\n"
                f"Buteur : {who}{extra}" + "\n"
                f"Nouveau score : {hname} {sh}-{sa} {aname}  ({it['league']})"
            )
    return lines, new


# ---------------------------------------------------------------- texte
BRAND_TAGS = "#INFOscore #INFOscoreLive #LiveScore"
MAX_LEAGUE_TAGS = 6


def bold(text):
    """Chiffres et lettres en gras."""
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
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    words = re.sub(r"[^0-9A-Za-z ]", "", plain).split()
    tag = "".join(w[:1].upper() + w[1:] for w in words)
    return "#" + tag if tag else ""


def hashtags_for(items):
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
        return "HT"
    if name == "STATUS_SHOOTOUT":
        return "TAB"
    minute = st.get("displayClock") or st["type"].get("shortDetail") or "?"
    return minute.replace("'+", "+")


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
    goals = [d for d in comp.get("details", []) if d.get("scoringPlay")]
    if not goals:
        return None
    for flip in (False, True):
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
    if item.get("no_halves"):
        return None, None
    hid, aid = home["team"]["id"], away["team"]["id"]
    th, ta = to_int(home.get("score")), to_int(away.get("score"))
    if name == "STATUS_FIRST_HALF":
        return None, None
    if name == "STATUS_HALFTIME":
        return (th, ta), None

    first = (0, 0) if th == 0 and ta == 0 else None
    saved = item.get("ht_score")
    if first is None and saved:
        first = (saved[0], saved[1])
    if first is None:
        r = goals_first_half(comp, hid, aid, th, ta)
        if r:
            first = (r[0], r[1])
    if first is None:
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


def stats_lines(st, hid, aid):
    """Statistiques d'un match sur une ligne, symboles seuls (voir la légende)."""
    parts = []
    for emoji, key, _en, _fr in STATS:
        h = fmt(key, (st.get(hid) or {}).get(key))
        a = fmt(key, (st.get(aid) or {}).get(key))
        if h is None and a is None:
            continue
        h, a = h or "0", a or "0"
        if key in ("redCards", "penaltyKickShots") and h == "0" and a == "0":
            continue
        parts.append(f"{emoji}{h}-{a}")
    return ["     " + "  ".join(parts)] if parts else []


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
        half = f"➨ 1st Half : {first[0]}-{first[1]}"
        if second:
            half += f" | 2nd Half : {second[0]}-{second[1]}"
        lines.append("     " + half)

    st = stats.get(ev["id"])
    if st:
        lines += stats_lines(st, hid, aid)
    else:
        for emoji, key in (("🟨", "yellowCard"), ("🟥", "redCard")):
            h, a = card_counts(comp, hid, key), card_counts(comp, aid, key)
            if h or a:
                lines.append(f"     {emoji}{h}-{a}")
    return "\n".join(lines)


def build_posts(items, stats, banners):
    now = datetime.datetime.now(datetime.timezone.utc)
    header = f"LIVE SCORE › {now:%H:%M} - GMT\n"
    top = ("\n\n".join(banners) + "\n\n") if banners else ""
    reserve = len(LEGEND) + 200
    groups, cur, cur_items, last = [], top + header, [], None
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
        tail = LEGEND if i == len(groups) - 1 else ""
        posts.append(text.rstrip() + tail + "\n\n" + hashtags_for(its))
    return posts


KEYWORDS = ["Persiku", "PSMS", "Persipani", "Persinab", "Pasuruan", "Persibangga",
            "Thitsar", "Odishi", "Aragvi", "Donggala", "Persikutim", "Persiba"]


def coverage_report():
    try:
        data = fetch_scoreboard("all")
    except Exception as e:
        print(f"Rapport : erreur {e}")
        return
    events = data["events"]
    counts = {}
    for ev in events:
        counts[state_of(ev) or "?"] = counts.get(state_of(ev) or "?", 0) + 1
    print(f"RAPPORT ESPN : {len(events)} match(s) hier+aujourd'hui, par état : {counts}")
    names = [lg.get("name") for lg in data.get("leagues", []) if lg.get("name")]
    print(f"Compétitions listées : {len(names)}")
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
    print("Équipes de l'autre site trouvées chez ESPN :", ", ".join(found) or "aucune")


# ---------------------------------------------------------------- récap après-match
MAX_RECAPS = None  # publier tous les matchs terminés détectés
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
    goals = [d for d in comp.get("details", []) if d.get("scoringPlay")]
    first = None
    for flip in (False, True):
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
        text = (f"Match nul : {h} et {a} se quittent sans but (0-0)." if hs == 0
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
    try:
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
        f"{bold(label)} | 🏆 {it['league']}",
        f"{h} {bold(f'{hs}-{as_}')} {a}",
        "",
        recap_sentences(h, a, hs, as_, stats, eid, hid, aid),
    ]
    names = (h, a)
    goals = goal_list(comp, hid, aid, hs, as_)
    if goals:
        lines += ["", "Buteurs :"]
        lines += [f"• {m} {who} ({names[i]})" for i, m, who in goals]
    reds = red_cards(comp, aid)
    if reds:
        lines += [f"🟥 {m} {who} ({names[i]})" for i, m, who in reds]

    rows = stats_lines(stats.get(eid) or {}, hid, aid)
    if rows:
        lines += [""] + rows + [LEGEND]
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


def _download_logo(team):
    """
    Télécharge le vrai logo d'équipe depuis le CDN ESPN (gratuit, public).
    Retourne une Image RGBA ou None.
    """
    if Image is None:
        return None
    urls = []
    logo = team.get("logo")
    if logo:
        urls.append(logo)
    tid = team.get("id")
    if tid:
        urls.append(f"https://a.espncdn.com/i/teamlogos/soccer/500/{tid}.png")
        urls.append(f"https://a.espncdn.com/combiner/i?img=/i/teamlogos/soccer/500/{tid}.png&h=200&w=200")
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = resp.read()
            logo_img = Image.open(io.BytesIO(data)).convert("RGBA")
            return logo_img
        except Exception:
            continue
    return None


def _paste_logo(base, logo, cx, cy, max_size=200):
    """Colle un logo centré, redimensionné, avec fond transparent conservé."""
    if logo is None:
        return
    logo = logo.copy()
    logo.thumbnail((max_size, max_size), Image.LANCZOS)
    x = int(cx - logo.width / 2)
    y = int(cy - logo.height / 2)
    base.paste(logo, (x, y), logo if logo.mode == "RGBA" else None)


def _shield(d, cx, cy, w, h, label):
    """Écusson neutre (fallback si logo indisponible) — style proche ScoreZone."""
    pts = [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy + h * 0.12),
           (cx, cy + h / 2), (cx - w / 2, cy + h * 0.12)]
    d.polygon(pts, fill=(255, 255, 255), outline=(200, 200, 200))
    d.text((cx, cy - h * 0.05), label, font=_fit(d, label, 64, w - 40), fill=(40, 40, 40), anchor="mm")


def recap_image(it):
    """
    Carte du match (PNG) :
    - Vrais logos d'équipes ESPN quand disponibles (gratuit)
    - Fallback écussons neutres style ScoreZone
    - Score, ligue, buteurs
    """
    if Image is None:
        return None
    ev = it["ev"]
    comp, home, away = teams_of(ev)
    hid, aid = home["team"]["id"], away["team"]["id"]
    hs, as_ = to_int(home.get("score")), to_int(away.get("score"))
    size = 1080
    img = Image.new("RGB", (size, size), (255, 255, 255))
    d = ImageDraw.Draw(img)

    # Bandeau haut sombre
    d.rectangle([0, 0, size, 140], fill=(15, 23, 42))
    d.text((size / 2, 50), "FULL TIME", font=_font(56), fill=(255, 255, 255), anchor="mm")
    d.text((size / 2, 110), it["league"], font=_fit(d, it["league"], 36, 980),
           fill=(250, 204, 21), anchor="mm")

    # Zone logos + noms
    home_logo = _download_logo(home["team"])
    away_logo = _download_logo(away["team"])

    for cx, side, logo in ((270, home, home_logo), (810, away, away_logo)):
        team = side["team"]
        abbr = (team.get("abbreviation") or team["displayName"][:3]).upper()
        if logo is not None:
            _paste_logo(img, logo, cx, 320, max_size=180)
        else:
            _shield(d, cx, 320, 160, 190, abbr)
        # nom d'équipe sous le logo
        words = team["displayName"].split()
        rows, cur = [], ""
        for w in words:
            if len(cur) + len(w) + 1 > 16 and cur:
                rows.append(cur)
                cur = w
            else:
                cur = (cur + " " + w).strip()
        rows.append(cur)
        for i, row in enumerate(rows[:2]):
            d.text((cx, 440 + i * 42), row, font=_fit(d, row, 36, 400),
                   fill=(15, 23, 42), anchor="mm")

    # Score central
    d.text((size / 2, 560), f"{hs}  -  {as_}", font=_font(120), fill=(15, 23, 42), anchor="mm")
    d.text((size / 2, 650), clock_label(ev), font=_font(44), fill=(100, 116, 139), anchor="mm")

    # Ligne séparatrice
    d.line([(80, 700), (size - 80, 700)], fill=(226, 232, 240), width=2)

    # Buteurs
    cols = {0: [], 1: []}
    for idx, minute, who in goal_list(comp, hid, aid, hs, as_):
        short = who.split(" (")[0]
        cols[idx].append(f"{minute}  {short}")
    d.text((270, 730), "Buteurs", font=_font(28), fill=(100, 116, 139), anchor="mm")
    d.text((810, 730), "Buteurs", font=_font(28), fill=(100, 116, 139), anchor="mm")
    for cx, idx in ((270, 0), (810, 1)):
        for i, row in enumerate(cols[idx][:5]):
            d.text((cx, 770 + i * 36), row, font=_fit(d, row, 28, 400),
                   fill=(30, 41, 59), anchor="mm")

    # Pied de page + code promo (coin bas droit)
    d.rectangle([0, 1000, size, size], fill=(15, 23, 42))
    d.text((60, 1040), "INFOscore", font=_font(36), fill=(255, 255, 255), anchor="lm")
    d.rounded_rectangle([520, 1002, size - 16, size - 8], radius=14, fill=(250, 204, 21))
    d.text(((520 + size - 16) // 2, 1026), "CODE PROMO : DROP 007",
           font=_fit(d, "CODE PROMO : DROP 007", 32, 500), fill=(15, 23, 42), anchor="mm")
    d.text(((520 + size - 16) // 2, 1058), "1xBet • Melbet • BetWinner",
           font=_font(19), fill=(15, 23, 42), anchor="mm")

    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def post_photo(png, caption, eid):
    """Publie une image avec sa légende sur la page. Renvoie l'id du post."""
    global errors
    if DRY_RUN:
        name = f"recap_{eid}.png"
        with open(name, "wb") as f:
            f.write(png)
        print(f"[TEST] image {name} ({len(png)} octets)\n{caption[:300]}...\n")
        return "dry-run"
    if not PAGE_ID or not PAGE_TOKEN:
        print("FB_PAGE_ID / FB_PAGE_TOKEN manquants")
        errors += 1
        return None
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
        with urllib.request.urlopen(req, timeout=60) as resp:
            payload = json.load(resp)
        post_id = payload.get("post_id") or payload.get("id")
        print(f"Image publiée ({len(png)} octets) -> {post_id}")
        return post_id
    except urllib.error.HTTPError as e:
        print("Erreur Facebook (image) :", e.read().decode())
    except Exception as e:
        print("Erreur (image) :", e)
    errors += 1
    return None


def result_line(it):
    """Une ligne « Équipe A 2-1 Équipe B (Championnat) » pour un match terminé."""
    try:
        comp, home, away = teams_of(it["ev"])
        hs, as_ = to_int(home.get("score")), to_int(away.get("score"))
        return (f"• {home['team']['displayName']} {hs}-{as_} {away['team']['displayName']}"
                f" ({it['league']})")
    except Exception:
        return ""


def recap_expire_at(now):
    """Heure de suppression du récap : 15 à 30 minutes après la fin du match."""
    minutes = random.randint(RECAP_MIN_MINUTES, RECAP_MAX_MINUTES)
    return now + datetime.timedelta(minutes=minutes)


def run_recaps(items, stats, state):
    """Publie l'affiche de chaque match terminé (une seule fois). Les affiches
    restent en ligne (plus de suppression)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    published = state.get("recap") or {}
    if isinstance(published, list):
        # ancien format (liste d'ids) : on le convertit sans pouvoir supprimer
        # les posts déjà en ligne (leur id n'était pas enregistré)
        published = {eid: {"post_id": None, "deleted": True} for eid in published}

    # 1) Les affiches ne sont PLUS supprimées : elles restent en ligne.
    #    (L'ancien comportement retirait l'affiche 15-30 min après la fin du match.)

    # 2) Publier les récaps des nouveaux matchs terminés :
    #    - championnats prioritaires (LDC, Ligue Europa, Ligue Conférence, grands
    #      championnats et grandes coupes) : publication systématique ;
    #    - autres championnats : UNE SEULE publication par passage (toutes les
    #      5 minutes), en choisissant un seul match parmi ceux terminés ; les
    #      autres sont ignorés pour ne pas saturer la page.
    todo = [it for it in items
            if state_of(it["ev"]) == "post" and it["ev"]["id"] not in published]
    important_todo = [it for it in todo if it.get("important")]
    cup_todo = [it for it in todo if not it.get("important") and it.get("cup")]
    other_todo = [it for it in todo if not it.get("important") and not it.get("cup")]
    selected = list(important_todo)
    extras = {}
    for bucket, label in ((cup_todo, "cup"), (other_todo, "other")):
        if not bucket:
            continue
        bucket.sort(key=lambda it: (it.get("sort") or (9, 0, ""), it["ev"].get("date") or ""))
        chosen, skipped = bucket[0], bucket[1:]
        selected.append(chosen)
        if skipped:
            extras[chosen["ev"]["id"]] = skipped
    if MAX_RECAPS is not None:
        selected = selected[:MAX_RECAPS]
    print(f"Récaps à publier : {len(selected)} (importants : {len(important_todo)}, "
          f"coupes : {1 if cup_todo else 0} max, autres : {1 if other_todo else 0} max)")
    for it in selected:
        eid = it["ev"]["id"]
        caption = recap_caption(it, stats)
        skipped = extras.get(eid)
        if skipped:
            extra = "\n".join(result_line(x) for x in skipped)
            caption += f"\n\n📋 Autres résultats :\n{extra}"
        png = None
        try:
            png = recap_image(it)
        except Exception as e:
            print(f"Image impossible ({e}) : récap en texte seul")
        res = post_photo(png, caption, eid) if png else publish(caption)
        if res:
            published[eid] = {
                "post_id": None if DRY_RUN else res,
                "deleted": False,
                "created_at": now.isoformat(),
            }
            for x in skipped or []:
                published[x["ev"]["id"]] = {"post_id": None, "deleted": True,
                                            "skipped": True, "created_at": now.isoformat()}

    # 3) Ménage de l'état (pas de suppression des posts) : on oublie les
    #    vieilles entrées de plus de 3 jours (un match ne revient pas après 36 h)
    for eid, entry in list(published.items()):
        if not isinstance(entry, dict):
            continue
        stamp = entry.get("created_at") or entry.get("expire_at")
        if stamp:
            try:
                if now - datetime.datetime.fromisoformat(stamp) > datetime.timedelta(days=3):
                    published.pop(eid, None)
            except ValueError:
                pass
    return published


def remember_halftime(items, state):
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
    """
    Publie une fois par jour à partir de 08:00 UTC (08:00 au Burkina Faso)
    les matchs du jour : grands championnats en tête (ordre de priorité), puis
    tous les autres championnats du monde (ordre de préférence).
    """
    now = datetime.datetime.now(datetime.timezone.utc)
    today_key = now.date().isoformat()
    if now.hour < 8 or state.get("daily_schedule_date") == today_key:
        return state.get("daily_schedule_date")

    def is_today_pre(ev):
        if state_of(ev) != "pre":
            return False
        try:
            kickoff = datetime.datetime.fromisoformat((ev.get("date") or "").replace("Z", "+00:00"))
            return kickoff.date() == now.date()
        except ValueError:
            return False

    # 1) Grands championnats (PRIORITY), dans l'ordre
    fixtures, seen = [], set()
    for order, (slug, flag, country, league) in enumerate(PRIORITY):
        try:
            data = fetch_scoreboard(slug)
        except Exception as e:
            print(f"Programme du jour : {slug} erreur {e}")
            continue
        for ev in data.get("events", []):
            if ev.get("id") in seen or not is_today_pre(ev):
                continue
            seen.add(ev.get("id"))
            fixtures.append((0, order, ev.get("date", ""),
                             f"{flag} {country} ❥ {league}", ev))

    # 2) Tous les autres championnats du monde (flux "all")
    others = []
    try:
        for ev in fetch_scoreboard("all").get("events", []):
            if ev.get("id") in seen or not is_today_pre(ev):
                continue
            seen.add(ev.get("id"))
            others.append({"ev": ev, "priority": False, "order": 99, "slug": None,
                           "flag": "🏳️", "country": None, "league": UNNAMED})
        if others:
            _stats, extra = fetch_details(others)
            enrich(others, extra)
        for it in others:
            fixtures.append((it["sort"][0], it["sort"][1], it["ev"].get("date", ""),
                             it["title"], it["ev"]))
    except Exception as e:
        print(f"Programme du jour (autres championnats) : {e}")

    fixtures.sort(key=lambda x: (x[0], x[1], x[3], x[2]))
    rows = []
    for _grp, _rank, _date, title, ev in fixtures:
        try:
            comp = ev["competitions"][0]
            home = next(c for c in comp["competitors"] if c.get("homeAway") == "home")
            away = next(c for c in comp["competitors"] if c.get("homeAway") == "away")
            kickoff = datetime.datetime.fromisoformat((ev.get("date") or "").replace("Z", "+00:00"))
            rows.append((title, kickoff, home["team"]["displayName"], away["team"]["displayName"]))
        except (KeyError, IndexError, StopIteration, TypeError, ValueError):
            continue

    if not rows:
        message = (f"📋 PROGRAMME FOOTBALL — {now:%d/%m/%Y}\n\n"
                   f"Aucun match programmé aujourd'hui dans le flux ESPN.\n\n"
                   f"#INFOscore")
    else:
        lines = [f"📋 PROGRAMME FOOTBALL — {now:%d/%m/%Y}", "",
                 f"Les matchs du jour ({len(rows)} rencontres) :"]
        last_league = None
        for title, kickoff, home, away in rows:
            if title != last_league:
                lines.append(f"\n🏆 {title}")
                last_league = title
            lines.append(f"🕒 {kickoff:%H:%M} GMT — {home} vs {away}")
        lines += ["", "#INFOscore #MatchsDuJour #Football"]
        message = "\n".join(lines)

    if publish(message):
        return today_key
    return state.get("daily_schedule_date")


def publish_live(items, stats, banners, state):
    """Publie un NOUVEAU post LIVE SCORE à chaque passage (toutes les 5 min),
    avec tous les matchs en direct (prioritaires en haut, autres en dessous).
    Chaque post est supprimé après 15 à 30 minutes pour que la page ne soit
    pas surchargée ; quand il n'y a plus de match en direct, les derniers
    posts LIVE sont retirés."""
    now = datetime.datetime.now(datetime.timezone.utc)
    prev = state.get("live_posts") or []

    # 1) Supprimer les posts LIVE arrivés à échéance (ou ancien format sans échéance)
    kept = []
    for p in prev:
        if not isinstance(p, dict):
            continue
        exp = p.get("expire_at")
        try:
            when = datetime.datetime.fromisoformat(exp) if exp else None
        except ValueError:
            when = None
        if when is None or now >= when:
            pass
            continue
        kept.append(p)

    ft_hold = state.get("ft_hold") or {}
    live_items = [it for it in items
                  if is_live(it["ev"]) or it["ev"]["id"] in ft_hold]
    if not live_items:
        if kept:
            for p in kept:
                pass
            print("Plus aucun match en direct : derniers posts LIVE supprimés.")
        return []

    # 2) Nouveau post LIVE SCORE à chaque passage
    posts = build_posts(live_items, stats, banners)
    expire_at = (now + datetime.timedelta(
        minutes=random.randint(LIVE_MIN_MINUTES, LIVE_MAX_MINUTES))).isoformat()
    for text in posts:
        new_id = publish(text)
        if new_id:
            kept.append({"post_id": new_id, "created_at": now.isoformat(),
                         "expire_at": expire_at})
    print(f"LIVE SCORE : {len(posts)} nouveau(x) post(s), {len(live_items)} match(s) en direct.")
    return kept


def main():
    if TEST_POST:
        ok = publish("✅ Test : le bot INFOscore fonctionne.")
        sys.exit(0 if ok else 1)

    state = load_state()
    daily_date = publish_daily_schedule(state)
    items = collect()

    # Complément TheSportsDB : championnats que ESPN ne couvre pas
    espn_pairs = []
    for it in items:
        try:
            _comp, _home, _away = teams_of(it["ev"])
            espn_pairs.append((_home["team"]["displayName"], _away["team"]["displayName"]))
        except Exception:
            pass
    tsdb_items, tsdb_now = fetch_tsdb_live(espn_pairs)
    tsdb_done = fetch_tsdb_finished(state.get("tsdb_live") or {}, tsdb_now)
    items = items + tsdb_items + tsdb_done

    recap = state.get("recap", {})
    ht = state.get("ht", {})
    goals = state.get("goals", {})
    live_posts = state.get("live_posts", [])
    prev_live_seen = set(state.get("live_seen") or [])
    ft_hold = state.get("ft_hold") or {}

    if items:
        stats, extra = fetch_details(items)
        enrich(items, extra)
        ht = remember_halftime(items, state)

        # Matchs qui viennent de finir (vus en direct au passage précédent)
        ended_now = [it for it in items
                     if state_of(it["ev"]) == "post" and it["ev"]["id"] in prev_live_seen]
        for it in tsdb_done:
            if it["ev"]["id"] not in {x["ev"]["id"] for x in ended_now}:
                ended_now.append(it)

        # Un match terminé reste 15 à 20 minutes dans la liste des scores
        # (marqué FT avec ses stats) avant d'en disparaître.
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        ft_hold = state.get("ft_hold") or {}
        for it in ended_now:
            eid = it["ev"]["id"]
            if eid not in ft_hold:
                ft_hold[eid] = (now_utc + datetime.timedelta(
                    minutes=random.randint(FT_HOLD_MIN_MINUTES, FT_HOLD_MAX_MINUTES))).isoformat()
        for eid in list(ft_hold):
            try:
                if now_utc >= datetime.datetime.fromisoformat(ft_hold[eid]):
                    ft_hold.pop(eid, None)
            except ValueError:
                ft_hold.pop(eid, None)
        state["ft_hold"] = ft_hold

        # --- Alertes buts en direct (matchs prioritaires) ---
        # Si un but est marqué, il apparaît en tête du post LIVE SCORE avec
        # le buteur, puis le reste des scores en dessous.
        try:
            banners, goals = goal_alerts(items, state)
            if banners:
                print(f"Alertes buts : {len(banners)} ligne(s)")
        except Exception as e:
            print(f"Alertes buts : erreur {e}")
            banners = []

        # --- Post LIVE SCORE unique, mis à jour toutes les ~5 min ---
        try:
            live_posts = publish_live(items, stats, banners, state)
            ft_hold = state.get("ft_hold") or {}
        except Exception as e:
            print(f"Scores live : erreur {e}")
            banners = []

        # --- Affiches des matchs terminés (15-30 min puis supprimées) ---
        #     prioritaires : systématique ; autres : une seule par passage
        try:
            # Rattrapage : tout match terminé récent et pas encore publié.
            # Seulement si l'état du passage précédent a bien été relu,
            # sinon tout serait republié toutes les 5 minutes.
            finished = ended_now
            if "live_seen" in state:
                finished = [it for it in items if state_of(it["ev"]) == "post"]
            recap = run_recaps(finished, stats, {"recap": recap})
        except Exception as e:
            print(f"Récap après-match : erreur {e}")
    else:
        print("Aucun match en cours ou terminé récemment.")
        try:
            live_posts = publish_live([], {}, [], {"live_posts": live_posts})
        except Exception as e:
            print(f"Suppression post live : erreur {e}")
        try:
            recap = run_recaps([], {}, {"recap": recap})
        except Exception as e:
            print(f"Récap après-match : erreur {e}")

    live_seen = [it["ev"]["id"] for it in items if is_live(it["ev"])]
    new_state = {
        "goals": goals,
        "ht": ht,
        "recap": recap,
        "live_posts": live_posts,
        "live_seen": live_seen,
        "ft_hold": ft_hold,
        "tsdb_live": tsdb_now,
        "daily_schedule_date": daily_date,
    }
    if DRY_RUN:
        print("[TEST] état non enregistré (mode test).")
        print(json.dumps(new_state, ensure_ascii=False)[:800])
    else:
        save_state(new_state)

    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
