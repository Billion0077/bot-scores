# bot-scores — INFOscore

Automatisation **gratuite** de la page Facebook **INFOscore** : scores en direct,
statistiques, alertes buts, récaps image et programme du matin.

Déclenché toutes les 5 minutes par cron-job.org (`workflow_dispatch`), le bot :

1. lit les matchs et statistiques sur l'API publique d'ESPN (sans clé) et,
   pour les championnats que ESPN ne couvre pas (Thaïlande, Indonésie, Éthiopie,
   Pays de Galles, Syrie, Cambodge…), complète avec TheSportsDB (API gratuite,
   clé de test publique « 123 ») : score, minute et logos, publiés en bas du
   post LIVE SCORE, sous les championnats couverts par ESPN ;
2. **post LIVE SCORE unique** : un seul post, modifié sur place à chaque passage
   (matchs prioritaires en tête, autres championnats classés en dessous, scores,
   mi-temps, statistiques, légende, hashtags). Supprimé quand il n'y a plus de
   match en direct. Si un but est marqué dans un match prioritaire, le buteur
   apparaît en tête du post ;
3. **récaps image** des matchs terminés (logos réels ESPN, buteurs, phrase de
   synthèse, stats) : publiés une fois, puis **supprimés 15 à 30 minutes après
   la fin du match** pour laisser le temps de corriger les statistiques ;
4. **programme du matin** publié une fois par jour à partir de **8 h GMT**
   (heure du Burkina Faso), uniquement pour les grands championnats
   (Ligue des Champions, Ligue Europa, Ligue Conférence, Premier League,
   La Liga, Serie A, Bundesliga, Ligue 1).

## Fichiers

- `bot.py` — tout le code (stdlib + Pillow uniquement)
- `.github/workflows/scores.yml` — workflow GitHub Actions déclenché par
  cron-job.org (entrées `dry_run` et `test_post` pour les tests manuels)
- `state_goals.json` — état du bot : buts déjà signalés, mi-temps, récaps
  publiés et heure de suppression, id du post LIVE SCORE, date du programme
  du matin

## Secrets (Settings → Secrets and variables → Actions)

- `FB_PAGE_ID` — identifiant de la page Facebook
- `FB_PAGE_TOKEN` — jeton de page (longue durée)

## Réglages dans `bot.py`

- `PRIORITY` — championnats prioritaires et leur ordre d'affichage
- `RECAP_MIN_MINUTES` / `RECAP_MAX_MINUTES` — 15 / 30 minutes par défaut
- `FINISHED_MAX_AGE_HOURS` — fenêtre de détection des matchs terminés
- `LEGEND`, `BRAND_TAGS`, `STATS` — textes et statistiques affichées
