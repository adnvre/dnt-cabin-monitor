#!/usr/bin/env python3
"""Lågøya-hytteovervåker.

Sjekker ledige netter for hyttene i lagoya_cabins.json på lagoya.no og sender
e-post når en natt som var booket blir ledig. Samme filter og e-postoppsett
som monitor.py (helgenetter og netten før en norsk helligdag).

lagoya.no er en Next.js-side uten åpent API. Ledigheten hentes med samme
server action som kalenderen på hyttesiden (getCabinAvailability), og
stengte perioder fra /api/blokkeringer. Action-ID-en endres ved hver deploy
av siden, så den letes opp på nytt ved hver kjøring.

Miljøvariabler: som monitor.py.
"""

import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from monitor import (
    RELEASE_THRESHOLD, USER_AGENT, format_line, load_json, next_saturday, night_label, send_email,
)

ROOT = Path(__file__).resolve().parent
CABINS_FILE = ROOT / "lagoya_cabins.json"
STATE_FILE = ROOT / "lagoya_state.json"

BASE_URL = "https://www.lagoya.no"
CABIN_URL = BASE_URL + "/hytte/{slug}"
PAGE_CHUNK_RE = re.compile(r'/_next/static/chunks/app/hytte/[^"]*?/page-[0-9a-f]+\.js')
ACTION_RE = re.compile(r'createServerReference\)\("([0-9a-f]+)"[^)]*?"getCabinAvailability"\)')


def http_get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8")


def find_action_id(slug: str) -> str:
    """Finner ID-en til server action-en getCabinAvailability i sidens JavaScript."""
    html = http_get(CABIN_URL.format(slug=slug))
    m = PAGE_CHUNK_RE.search(html)
    if not m:
        raise RuntimeError("Fant ikke JavaScript-filen for hyttesiden.")
    m = ACTION_RE.search(http_get(BASE_URL + m.group(0)))
    if not m:
        raise RuntimeError("Fant ikke getCabinAvailability i JavaScript-filen.")
    return m.group(1)


def fetch_calendar(slug: str, action_id: str) -> dict:
    req = urllib.request.Request(
        CABIN_URL.format(slug=slug),
        data=json.dumps([slug]).encode(),
        headers={
            "User-Agent": USER_AGENT,
            "Next-Action": action_id,
            "Accept": "text/x-component",
            "Content-Type": "text/plain;charset=UTF-8",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        text = resp.read().decode("utf-8")
    # Svaret er React Server Components-format: én "id:json"-linje per verdi.
    for line in text.splitlines():
        if line.startswith("1:"):
            data = json.loads(line[2:])
            if isinstance(data, dict) and "dayAvailability" in data:
                return data
    raise RuntimeError(f"Uventet svar: {text[:300]}")


def fetch_blockings(slug: str) -> list[dict]:
    body = json.loads(http_get(f"{BASE_URL}/api/blokkeringer?{urllib.parse.urlencode({'hytte': slug})}"))
    return [] if body.get("bypass") else body.get("blockings", [])


def fetch_available_dates(slug: str, action_id: str) -> tuple[list[str], str]:
    """Returnerer (sorterte ISO-datoer der man kan sove én natt, siste sjekkede dato).

    Speiler logikken i kalenderen på lagoya.no: en dag er sperret hvis den er
    i en blokkert periode, er booket, eller er både inn- og utsjekkingsdag.
    """
    cal = fetch_calendar(slug, action_id)
    days = cal["dayAvailability"]
    periods = [(p["from"], p["to"]) for p in cal.get("blockedPeriods", []) + fetch_blockings(slug)]
    check_out = set(cal.get("checkOutDays", []))
    full = set(cal.get("checkInDays", [])) & check_out

    def blocked(d: str) -> bool:
        return days.get(d) is False or d in full or any(f <= d <= t for f, t in periods)

    available = []
    for d in sorted(days):
        dep = (date.fromisoformat(d) + timedelta(days=1)).isoformat()
        if dep not in days:
            continue  # vet ikke om man kan bli natten over
        if not blocked(d) and d not in check_out and (dep in check_out or not blocked(dep)):
            available.append(d)
    return available, max(days)


def build_email(openings: dict[str, tuple[dict, list[str]]], released: set[str] = frozenset()) -> tuple[str, str]:
    names = ", ".join(cabin["name"] for cabin, _ in openings.values())
    if released:
        subject = f"Lågøya: Booking har åpnet – {names}"
    else:
        total = sum(len(dates) for _, dates in openings.values())
        subject = f"Lågøya: {total} ny(e) ledig(e) natt/netter – {names}"

    parts = []
    for slug, (cabin, dates) in openings.items():
        link = f"Bestill her: {CABIN_URL.format(slug=slug)}\n"
        if slug in released:
            holidays = [d for d in dates if not night_label(date.fromisoformat(d)).startswith("helg ")]
            weekends = len(dates) - len(holidays)
            text = (
                f"{cabin['name']}: ny bookingperiode har åpnet, med {weekends} ledige helgenetter"
                f" og {len(holidays)} netter før helligdager.\n"
            )
            if holidays:
                text += "Helligdager:\n" + "\n".join(format_line(d) for d in holidays) + "\n"
            parts.append(text + link)
        else:
            lines = "\n".join(format_line(d) for d in dates)
            parts.append(f"{cabin['name']} ({len(dates)} ny(e)):\n{lines}\n{link}")
    body = "\n".join(parts) + "\n--\nSendt automatisk av dnt-cabin-monitor (Lågøya)."
    return subject, body


def main() -> int:
    cabins = load_json(CABINS_FILE, [])
    if not cabins:
        print("[ERROR] Ingen hytter i lagoya_cabins.json.")
        return 1

    if os.environ.get("TEST_EMAIL", "").lower() == "true":
        print("[TEST] Sender test-e-post ...")
        fake = {c["slug"]: (c, [next_saturday(date.today()).isoformat()]) for c in cabins}
        subject, body = build_email(fake)
        return 0 if send_email("[TEST] " + subject, body) else 1

    try:
        action_id = find_action_id(cabins[0]["slug"])
    except Exception as e:
        print(f"[ERROR] Kunne ikke finne action-ID på lagoya.no: {e}")
        return 1

    notify_first = os.environ.get("NOTIFY_ON_FIRST_RUN", "").lower() == "true"
    state = load_json(STATE_FILE, {})
    cabin_states = state.get("cabins", {})
    prev_until = state.get("checked_until", "")
    print(f"Sjekker {len(cabins)} Lågøya-hytte(r) (action {action_id})")

    openings: dict[str, tuple[dict, list[str]]] = {}
    released: set[str] = set()
    checked_until = prev_until
    for cabin in cabins:
        slug = cabin["slug"]
        try:
            available, until = fetch_available_dates(slug, action_id)
        except Exception as e:
            print(f"  [WARN] {cabin['name']} ({slug}): {e} – beholder forrige tilstand")
            continue
        checked_until = max(checked_until, until)

        prev = cabin_states.get(slug)
        print(f"  {cabin['name']} ({slug}): {len(available)} ledige netter")
        if prev is None and not notify_first:
            print("    Første kjøring for denne hytta – lagrer tilstand uten varsel.")
            new = []
        else:
            # Datoer som nettopp har rullet inn i slutten av vinduet er ikke "avbestillinger".
            new = sorted(d for d in set(available) - set(prev or []) if d < prev_until)
        if len(new) > RELEASE_THRESHOLD:
            print(f"    {len(new)} nye netter samtidig – regnes som ny bookingperiode.")
            released.add(slug)
        else:
            for d in new:
                label = night_label(date.fromisoformat(d))
                print(f"    [NY] {d} ({label or 'ikke helg/helligdag, ignoreres'})")
        new = [d for d in new if night_label(date.fromisoformat(d))]
        if new:
            openings[slug] = (cabin, new)
        else:
            released.discard(slug)
        cabin_states[slug] = available

    ok = True
    if openings:
        subject, body = build_email(openings, released)
        print(body)
        ok = send_email(subject, body)
        if not ok:
            # Ikke lagre åpningene som "sett", så de varsles ved neste kjøring.
            for slug, (_, new) in openings.items():
                cabin_states[slug] = sorted(set(cabin_states[slug]) - set(new))
    else:
        print("Ingen nye ledige netter.")

    state = {"checked_until": checked_until, "cabins": cabin_states}
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
