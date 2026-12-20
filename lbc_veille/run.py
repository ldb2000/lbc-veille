"""Orchestrateur de l'add-on : boucle scrape -> Supabase -> MQTT."""
import json
import os
import random
import signal
import sys
import time
from datetime import datetime, timezone

import lbc

import departments
import scraper
import state_store
from mqtt_client import MqttPublisher

STATE_FILE = "/data/state.json"
# Après un blocage DataDome, l'attente double à chaque blocage consécutif, jusqu'à x8.
MAX_BACKOFF_FACTOR = 8
# Aléa appliqué à l'attente pour ne pas scraper à heure fixe.
JITTER = 0.15


def next_delay_s(interval_h, consecutive_blocks, rand=random.uniform):
    """Secondes d'attente avant le prochain run : intervalle, recul si bloqué, aléa."""
    factor = min(2 ** consecutive_blocks, MAX_BACKOFF_FACTOR)
    return interval_h * 3600 * factor * rand(1 - JITTER, 1 + JITTER)


def parse_departements(raw):
    """Parse l'option 'departements' (JSON array ou liste vide)."""
    if not raw:
        return []
    try:
        value = json.loads(raw)
        return value if isinstance(value, list) else []
    except (ValueError, json.JSONDecodeError):
        return []


def run_once(sb, proxy_url, targets, pages, proxy_mode):
    """Un run avec une session LBC neuve (device ID et cookies DataDome renouvelés)."""
    try:
        print("Ouverture de la session LBC...")
        t0 = time.monotonic()
        client = scraper.make_lbc_client(proxy_url)
        print(f"Session LBC ouverte en {time.monotonic() - t0:.1f}s")
    except Exception as exc:
        print(f"Erreur init session LBC: {type(exc).__name__}: {exc}")
        stats = scraper.empty_stats(targets)
        stats["ok"] = False
        stats["errors"] += 1
        return stats
    return scraper.run_scraper(sb, client, targets, pages=pages, proxy_mode=proxy_mode)


def main():
    from importlib.metadata import version

    print(f"Versions: lbc {version('lbc')}, curl_cffi {version('curl_cffi')}")
    url = os.environ["SUPABASE_URL"]
    key = os.environ["SUPABASE_SERVICE_KEY"]
    pages = int(os.environ.get("PAGES", "2"))
    interval_h = int(os.environ.get("INTERVAL_HOURS", "1"))
    proxy_mode = os.environ.get("PROXY_MODE", "sans")
    brd_user = os.environ.get("BRD_USER", "")
    brd_pass = os.environ.get("BRD_PASS", "")
    stale_days = int(os.environ.get("MARK_STALE_DAYS", "7"))
    configured = parse_departements(os.environ.get("DEPARTEMENTS", ""))

    mqtt = MqttPublisher(
        os.environ.get("MQTT_HOST", "core-mosquitto"),
        os.environ.get("MQTT_PORT", "1883"),
        os.environ.get("MQTT_USER", ""),
        os.environ.get("MQTT_PASS", ""),
    )
    mqtt.connect()
    mqtt.publish_discovery()

    def shutdown(*_):
        mqtt.close()
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    sb = scraper.make_supabase(url, key)
    proxy_url = scraper.get_proxy_url(proxy_mode, brd_user, brd_pass)
    metro = departments.all_metro()
    consecutive_blocks = 0

    while True:
        cursor = state_store.load_cursor(STATE_FILE)
        if configured:
            targets = departments.resolve(lbc.Department, configured)
            next_cursor = None
        else:
            idx = cursor % len(metro)
            targets = [metro[idx]]
            next_cursor = (idx + 1) % len(metro)

        print(f"--- RUN depts={[d.value[2] for d in targets]} ---")
        stats = run_once(sb, proxy_url, targets, pages, proxy_mode)

        if stats["blocked"]:
            # Le département n'a pas été scrapé : on le retentera au prochain run.
            consecutive_blocks += 1
        else:
            consecutive_blocks = 0
            if next_cursor is not None:
                state_store.save_cursor(STATE_FILE, next_cursor)

        try:
            scraper.mark_stale(sb, stale_days)
            total_active = scraper.count_active(sb)
        except Exception as exc:
            stats["errors"] += 1
            total_active = None
            print(f"Erreur Supabase stats: {exc}")

        payload = {
            "total_active": total_active,
            "new_last_run": stats["new"],
            "price_drops": stats["price_drops"],
            "last_run": datetime.now(timezone.utc).isoformat(),
            "status": "ok" if stats["ok"] and stats["errors"] == 0 else "error",
            "errors": stats["errors"],
            "blocked": stats["blocked"],
            "consecutive_blocks": consecutive_blocks,
            "duration_s": stats["duration_s"],
            "depts": stats["depts"],
        }
        mqtt.publish_state(payload)
        print(f"--- État publié: {payload} ---")
        delay = next_delay_s(interval_h, consecutive_blocks)
        print(f"--- Prochain run dans {delay / 60:.0f} min ---")
        time.sleep(delay)


if __name__ == "__main__":
    main()
