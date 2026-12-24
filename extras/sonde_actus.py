"""SONDE : teste des flux d'actualites foot et les photos libres. Ne publie RIEN."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

FLUX = {
    "BBC Sport": "https://feeds.bbci.co.uk/sport/football/rss.xml",
    "ESPN": "https://www.espn.com/espn/rss/soccer/news",
    "Sky Sports": "https://www.skysports.com/rss/12040",
    "The Guardian": "https://www.theguardian.com/football/rss",
}
MOTS = ["Ronaldo", "Messi", "Mbapp", "Vinicius", "Haaland", "Salah", "Saudi"]
JOUEURS = ["Cristiano Ronaldo", "Kylian Mbappé", "Vinícius Júnior"]


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def flux():
    for nom, url in FLUX.items():
        try:
            root = ET.fromstring(get(url))
            titres = [(i.findtext("title") or "").strip() for i in root.findall(".//item")]
            hits = [t for t in titres if any(m.lower() in t.lower() for m in MOTS)]
            print(f"== {nom} : {len(titres)} articles, {len(hits)} sur tes joueurs")
            for t in (hits or titres)[:3]:
                print("   -", t[:90])
        except urllib.error.HTTPError as e:
            print(f"== {nom} : ERREUR HTTP {e.code}")
        except Exception as e:
            print(f"== {nom} : ERREUR {e}")


def photo(nom):
    try:
        q = urllib.parse.urlencode({"action": "query", "titles": nom, "prop": "pageimages",
                                    "piprop": "name", "format": "json", "redirects": 1})
        data = json.loads(get("https://en.wikipedia.org/w/api.php?" + q))
        page = next(iter(data["query"]["pages"].values()))
        fichier = page.get("pageimage")
        if not fichier:
            print(f"== Photo {nom} : aucune")
            return
        q2 = urllib.parse.urlencode({"action": "query", "titles": "File:" + fichier,
                                     "prop": "imageinfo", "iiprop": "extmetadata",
                                     "format": "json"})
        d2 = json.loads(get("https://commons.wikimedia.org/w/api.php?" + q2))
        p2 = next(iter(d2["query"]["pages"].values()))
        meta = ((p2.get("imageinfo") or [{}])[0]).get("extmetadata", {})
        licence = meta.get("LicenseShortName", {}).get("value", "inconnue (sans doute non libre)")
        auteur = re.sub("<[^>]+>", "", meta.get("Artist", {}).get("value", "?"))
        print(f"== Photo {nom} : {fichier}")
        print("   licence :", licence)
        print("   auteur  :", auteur[:60])
    except Exception as e:
        print(f"== Photo {nom} : ERREUR {e}")


if __name__ == "__main__":
    flux()
    for joueur in JOUEURS:
        photo(joueur)
