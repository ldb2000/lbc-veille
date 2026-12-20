"""Scraper LeBonCoin motos : scrape une liste de départements, upsert Supabase,
retourne des statistiques pour publication MQTT."""
import random
import time
from datetime import datetime, timezone
from urllib.parse import unquote, urlsplit

import lbc
from lbc.exceptions import DatadomeError

# Empreinte TLS mobile fixe : les empreintes desktop (safari, firefox, chrome) sont rejetees
# par DataDome sur l'API. Le User-Agent est force en Android pour rester coherent avec elle
# (voir AndroidClient).
IMPERSONATE = "chrome_android"
# 1 seule re-init de session sur 403 : la lib en faisait 5 d'affilee sans pause (rafale).
MAX_RETRIES = 1
# Delai maximal d'une requete Supabase, en secondes.
SUPABASE_TIMEOUT_S = 20


def get_proxy_url(proxy_mode, brd_user, brd_pass):
    """URL proxy Bright Data, ou None si proxy désactivé."""
    host = "brd.superproxy.io:22225"
    if proxy_mode in ("ISP", "residential"):
        return f"http://{brd_user}:{brd_pass}@{host}"
    return None


def _attr_list(attributes):
    """Normalise ad.attributes en liste d'Attribute.

    lbc >= 1.1.4 expose un dict[str, Attribute], les versions anterieures une liste.
    """
    if not attributes:
        return []
    if isinstance(attributes, dict):
        return list(attributes.values())
    return list(attributes)


def extract_attr(attributes, key_name):
    """Extrait proprement une valeur des attributs LBC, ou None."""
    for attr in _attr_list(attributes):
        if attr.key == key_name:
            return attr.value
    return None


def _to_int(value):
    """int(value) tolérant : None si vide/invalide."""
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def is_price_drop(old_price, new_price):
    """True si baisse de prix stricte (les deux non None)."""
    return (
        old_price is not None
        and new_price is not None
        and new_price < old_price
    )


def build_ad_data(ad, now):
    """Construit le dict d'annonce pour Supabase. Fonction pure."""
    attrs = _attr_list(getattr(ad, "attributes", None))
    attrs_json = [{"key": a.key, "value": a.value} for a in attrs]
    return {
        "lbc_id": ad.id,
        "url": ad.url,
        "titre": ad.subject,
        "description": getattr(ad, "body", ""),
        "prix": int(ad.price) if ad.price else 0,
        "marque": extract_attr(attrs, "brand"),
        "modele": extract_attr(attrs, "model"),
        "annee": _to_int(extract_attr(attrs, "regdate")),
        "km": _to_int(extract_attr(attrs, "mileage")),
        "cylindree": _to_int(extract_attr(attrs, "cubic_capacity")),
        "type_moto": extract_attr(attrs, "cycle_type"),
        "etat": extract_attr(attrs, "vehicle_damage"),
        "carburant": extract_attr(attrs, "fuel"),
        "departement": ad.location.department_name if ad.location else None,
        "code_postal": ad.location.zipcode if ad.location else None,
        "ville": ad.location.city_label if ad.location else None,
        "images_json": list(ad.images) if ad.images else [],
        "attributes_json": attrs_json,
        "vendeur_type": "pro" if getattr(ad, "is_pro", False) else "particulier",
        "published_at": ad.first_publication_date,
        "last_seen_at": now,
    }


def upsert_annonce(sb, ad, stats):
    """Insère ou met à jour une annonce, gère l'historique des prix, met à jour stats.

    stats : dict avec clés 'new', 'updated', 'price_drops', 'errors'.
    """
    try:
        now = datetime.now(timezone.utc).isoformat()
        data = build_ad_data(ad, now)
        prix = data["prix"]

        existing = (
            sb.table("veille_lbc_annonces")
            .select("id,prix,prix_historique")
            .eq("lbc_id", ad.id)
            .execute()
        )

        if existing.data:
            row = existing.data[0]
            update_data = {"prix": prix, "last_seen_at": now, "statut": "active"}
            if row["prix"] != prix:
                historique = row.get("prix_historique") or []
                historique.append({"prix": prix, "date": now})
                update_data["prix_historique"] = historique
                if is_price_drop(row["prix"], prix):
                    stats["price_drops"] += 1
            sb.table("veille_lbc_annonces").update(update_data).eq(
                "id", row["id"]
            ).execute()
            stats["updated"] += 1
        else:
            data["prix_historique"] = [{"prix": prix, "date": now}]
            sb.table("veille_lbc_annonces").insert(data).execute()
            stats["new"] += 1
    except Exception as exc:  # gestion d'erreur (corrige les TODO du code original)
        stats["errors"] += 1
        print(f"    [Erreur upsert] Ad {getattr(ad, 'id', '?')}: {exc}")


def known_ids(sb, ad_ids):
    """Sous-ensemble de ad_ids déjà présent en base (une requête par page).

    Lève l'exception Supabase : sans base utilisable, le run doit s'arrêter.
    """
    ad_ids = list(ad_ids)
    if not ad_ids:
        return set()
    res = (
        sb.table("veille_lbc_annonces")
        .select("lbc_id")
        .in_("lbc_id", ad_ids)
        .execute()
    )
    return {row["lbc_id"] for row in res.data or []}


def make_supabase(url, key):
    """Client Supabase avec un délai court : 120 s par défaut, un run restait muet 2 min."""
    from supabase import create_client
    from supabase.lib.client_options import SyncClientOptions

    options = SyncClientOptions(postgrest_client_timeout=SUPABASE_TIMEOUT_S)
    return create_client(url, key, options=options)


class AndroidClient(lbc.Client):
    """Client LBC dont le User-Agent est toujours Android.

    La lib tire iOS ou Android au hasard ; un UA iPhone sur une empreinte TLS
    chrome_android est incoherent. On retire jusqu'a obtenir un UA Android.
    (lbc 1.2.3 renvoie meme None pour le tirage iOS.)
    """

    def _generate_user_agent(self):
        while True:
            user_agent = super()._generate_user_agent()
            if user_agent and user_agent.startswith("LBC;Android;"):
                return user_agent


def make_lbc_client(proxy_url):
    """Nouveau client LBC : empreinte TLS mobile fixe, UA Android, retry unique, proxy optionnel.

    Chaque appel ouvre une session neuve (device ID et cookies DataDome renouveles).
    """
    kwargs = {"impersonate": IMPERSONATE, "max_retries": MAX_RETRIES}
    if proxy_url:
        kwargs["proxy"] = to_lbc_proxy(proxy_url)
    return AndroidClient(**kwargs)


def to_lbc_proxy(proxy_url):
    """Convertit une URL de proxy en lbc.Proxy (la lib n'accepte pas une simple URL)."""
    parts = urlsplit(proxy_url)
    return lbc.Proxy(
        host=parts.hostname,
        port=parts.port,
        username=unquote(parts.username) if parts.username else None,
        password=unquote(parts.password) if parts.password else None,
        scheme=parts.scheme or "http",
    )


def empty_stats(depts):
    """Stats initiales d'un run."""
    return {
        "new": 0,
        "updated": 0,
        "price_drops": 0,
        "errors": 0,
        "ok": True,
        "blocked": False,
        "duration_s": 0.0,
        "depts": [d.value[2] for d in depts],
    }


def run_scraper(sb, client, depts, pages=2, proxy_mode="sans"):
    """Scrape les départements donnés (liste de lbc.Department). Retourne des stats."""
    stats = empty_stats(depts)
    start = time.monotonic()
    try:
        for dept in depts:
            print(f"Zone: {dept.name}")
            for page in range(1, pages + 1):
                try:
                    print(f"  Recherche page {page}...")
                    t0 = time.monotonic()
                    results = client.search(
                        category=lbc.Category.VEHICULES_MOTOS,
                        locations=[dept],
                        page=page,
                        sort=lbc.Sort.NEWEST,
                    )
                    print(f"  Recherche page {page}: reponse en {time.monotonic() - t0:.1f}s")
                except DatadomeError as exc:
                    _mark_blocked(stats, f"recherche page {page}", exc)
                    return _finish(stats, start)
                except Exception as exc:
                    stats["errors"] += 1
                    print(
                        f"  Erreur recherche page {page} apres {time.monotonic() - t0:.1f}s: "
                        f"{type(exc).__name__}: {exc}"
                    )
                    time.sleep(10)
                    continue

                if not results.ads:
                    print(f"  Page {page}: 0 annonce, fin de la zone.")
                    break

                nb = len(results.ads)
                # Une annonce connue n'a besoin que de son prix, deja present dans la
                # recherche : on ne visite la fiche que des nouvelles annonces.
                print("  Lecture des annonces connues (Supabase)...")
                t0 = time.monotonic()
                try:
                    known = known_ids(sb, [ad.id for ad in results.ads])
                except Exception as exc:
                    # Base inutilisable : inutile de solliciter LBC pour des fiches
                    # qu'on ne pourra pas enregistrer.
                    stats["ok"] = False
                    stats["errors"] += 1
                    print(f"  Erreur Supabase: {type(exc).__name__}: {exc}")
                    print("  Arret du run : la base est inaccessible.")
                    return _finish(stats, start)
                print(f"  Supabase: reponse en {time.monotonic() - t0:.1f}s")
                print(f"  Page {page}/{pages}: {nb} annonce(s), {nb - len(known)} nouvelle(s)")
                for idx, ad in enumerate(results.ads, 1):
                    do_visit = ad.id not in known and not (
                        proxy_mode == "residential" and random.random() < 0.3
                    )
                    target = ad
                    if do_visit:
                        time.sleep(random.uniform(2, 6))
                        try:
                            target = client.get_ad(ad.id)
                        except DatadomeError as exc:
                            _mark_blocked(stats, f"fiche {ad.id}", exc)
                            return _finish(stats, start)
                        except Exception as exc:
                            stats["errors"] += 1
                            print(f"    [{idx}/{nb}] Erreur get_ad {ad.id}: {exc}")
                            continue
                    upsert_annonce(sb, target, stats)
                    titre = (getattr(target, "subject", None) or "?")[:45]
                    prix = getattr(target, "price", "?")
                    print(f"    [{idx}/{nb}] {titre} ({prix}EUR)")
                print(
                    f"  Cumul: +{stats['new']} new, {stats['updated']} maj, "
                    f"{stats['price_drops']} baisses, {stats['errors']} err"
                )
                time.sleep(random.uniform(1, 5))
    except Exception as exc:
        stats["ok"] = False
        stats["errors"] += 1
        print(f"Erreur fatale run_scraper: {exc}")
    return _finish(stats, start)


def _mark_blocked(stats, where, exc):
    """DataDome a bloque la session : on arrete le run, le prochain intervalle repartira."""
    stats["blocked"] = True
    stats["ok"] = False
    stats["errors"] += 1
    print(f"  BLOQUE par DataDome ({where}): {exc}")
    print("  Arret du run pour laisser la reputation IP redescendre.")


def _finish(stats, start):
    stats["duration_s"] = round(time.monotonic() - start, 1)
    return stats


def count_active(sb):
    """Nombre d'annonces actives dans Supabase."""
    res = (
        sb.table("veille_lbc_annonces")
        .select("id", count="exact")
        .eq("statut", "active")
        .execute()
    )
    return res.count or 0


def mark_stale(sb, days):
    """Passe en 'expired' les annonces actives non revues depuis `days` jours."""
    if days <= 0:
        return
    from datetime import timedelta

    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    sb.table("veille_lbc_annonces").update({"statut": "expired"}).eq(
        "statut", "active"
    ).lt("last_seen_at", cutoff).execute()
