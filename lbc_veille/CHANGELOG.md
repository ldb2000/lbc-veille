# Changelog

## 0.1.3

- Fix DataDome : empreinte TLS fixée à `chrome_android` (cohérente avec le User-Agent mobile
  généré par `lbc`). Les empreintes desktop tirées au hasard étaient rejetées (403) sur l'API.
- Plus de rafale de 5 ré-initialisations de session sur 403 (`max_retries=1`).
- Sur blocage DataDome, le run s'arrête (plus de page/fiche suivante) ; `status` MQTT passe à
  `error` et le prochain intervalle repart normalement.
- Fix `lbc >= 1.1.4` : `ad.attributes` est devenu un dict, toutes les insertions échouaient
  (`'str' object has no attribute 'key'`). Compatible dict et liste.
- `lbc` épinglé à `1.1.7` dans `requirements.txt`.

## 0.1.2

- Logs en direct : nb d'annonces par page + chaque annonce (titre/prix) + cumul.

## 0.1.1

- `pages` : plafond relevé de 10 à 50.

## 0.1.0

- Version initiale : scrape motos LBC, stockage Supabase, compteurs MQTT discovery.
- Round-robin métropole (94 départements) si `departements` vide.
- Option `mark_stale_days` (défaut 7).
