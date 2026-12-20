# Changelog

## 0.1.8

- Si Supabase refuse ou ne répond pas, le run s'arrête tout de suite au lieu de visiter
  toutes les fiches LeBonCoin sans pouvoir les enregistrer.

## 0.1.7

- Délai des requêtes Supabase ramené de 120 s à 20 s : si Supabase est injoignable, l'erreur
  s'affiche vite au lieu de laisser le run muet.

## 0.1.6

- Traces avant/après chaque requête (session LBC, recherche, lecture Supabase) avec la durée,
  pour voir où un run reste en attente.

## 0.1.5

- `lbc` mis à jour de 1.1.7 à 1.2.3 : les versions 1.2.1 et 1.2.2 ajoutent les en-têtes
  `api-key` et `x-lbc-experiment`, dont l'absence provoquait un 403 dès la première recherche.
- Fix mode proxy : l'URL Bright Data est convertie en `lbc.Proxy` (la lib refusait une URL).
- Beaucoup moins de requêtes : la fiche détaillée n'est visitée que pour les nouvelles
  annonces. Les annonces déjà connues sont mises à jour (prix, dernière vue) depuis la
  recherche.
- Recul après blocage DataDome : l'attente double à chaque blocage consécutif (jusqu'à x8),
  et le département bloqué est retenté au lieu d'être sauté.
- Attente entre deux runs avec ±15 % d'aléa (plus de scrape à heure fixe).
- Nouveau capteur `Blocages DataDome consécutifs` ; `blocked` ajouté aux attributs d'état.

## 0.1.4

- Session LBC recréée à chaque run (nouveau device ID, cookies DataDome neufs) : une session
  bloquée ne reste plus bloquée jusqu'au redémarrage de l'add-on.
- User-Agent forcé en Android, cohérent avec l'empreinte TLS `chrome_android` (la lib tirait
  un UA iPhone une fois sur deux).
- Un échec d'ouverture de session ne fait plus planter l'add-on : `status` passe à `error` et
  le prochain intervalle réessaie.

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
