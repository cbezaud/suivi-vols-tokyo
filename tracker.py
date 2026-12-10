#!/usr/bin/env python3
"""Suivi quotidien du prix des vols vers Tokyo (Paris / Genève).

- Interroge Google Flights via SerpApi pour chaque départ x chaque couple de dates.
- Ajoute les résultats à data/prices.csv (historique).
- Régénère docs/data.json pour le tableau de bord.
- Envoie un email si une alerte se déclenche (ou le récap hebdo).

Aucune dépendance externe : bibliothèque standard Python uniquement.

Variables d'environnement :
  SERPAPI_KEY                clé SerpApi (obligatoire sauf en --mock)
  SMTP_HOST, SMTP_PORT       ex. smtp.gmail.com / 465
  SMTP_USER, SMTP_PASSWORD   compte d'envoi (mot de passe d'application Gmail)
  EMAIL_TO                   destinataire(s), séparés par des virgules
  DASHBOARD_URL              (optionnel) lien vers le tableau de bord dans l'email
  DATA_DIR                   (optionnel) dossier racine, par défaut celui du script

Options :
  --mock            prix simulés, pas d'appel API (pour tester)
  --date YYYY-MM-DD date du relevé (par défaut aujourd'hui) — utile avec --mock
  --no-email        n'envoie pas d'email, affiche son contenu
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import random
import smtplib
import ssl
import sys
import urllib.parse
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

ROOT = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parent)
CONFIG = json.loads((Path(__file__).resolve().parent / "config.json").read_text(encoding="utf-8"))
CSV_PATH = ROOT / "data" / "prices.csv"
JSON_PATH = ROOT / "docs" / "data.json"

FIELDS = [
    "run_date", "origin", "outbound", "return",
    "price_total", "price_per_person", "airline", "stops", "duration_min",
    "dep_airport", "arr_airport", "nonstop_price_total",
    "price_level", "typical_low", "typical_high",
]


# --------------------------------------------------------------------------- fetch

def serpapi_search(origin: dict, pair: dict) -> dict:
    key = os.environ.get("SERPAPI_KEY")
    if not key:
        sys.exit("SERPAPI_KEY manquante")
    # SerpApi : stops 0 = tous, 1 = direct uniquement, 2 = 1 escale max, 3 = 2 escales max
    stops = {0: 1, 1: 2, 2: 3}.get(CONFIG.get("max_stops", 1), 0)
    params = {
        "engine": "google_flights",
        "departure_id": origin["airports"],
        "arrival_id": CONFIG["destination"]["airports"],
        "outbound_date": pair["outbound"],
        "return_date": pair["return"],
        "type": "1",  # aller-retour
        "adults": str(CONFIG["adults"]),
        "currency": CONFIG.get("currency", "EUR"),
        "hl": "fr",
        "gl": "fr",
        "stops": str(stops),
        "api_key": key,
    }
    url = "https://serpapi.com/search.json?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=90) as r:
        data = json.loads(r.read().decode("utf-8"))
    if data.get("error"):
        raise RuntimeError(data["error"])
    return data


def mock_search(origin: dict, pair: dict, run_date: dt.date) -> dict:
    """Réponse factice au format SerpApi, pour tester sans clé."""
    rnd = random.Random(f"{origin['key']}{pair['outbound']}{run_date}")
    base = 1050 if origin["key"] == "paris" else 1180
    trend = -0.25 * (run_date - dt.date(2026, 12, 1)).days
    pp = max(650, base + trend + rnd.gauss(0, 60))
    total = round(pp * CONFIG["adults"])

    def flight(price, stops, airline):
        legs = [{"airline": airline, "departure_airport": {"id": origin["airports"].split(",")[0]},
                 "arrival_airport": {"id": "HND" if stops == 0 else "DOH"}}]
        if stops:
            legs.append({"airline": airline, "departure_airport": {"id": "DOH"}, "arrival_airport": {"id": "NRT"}})
        return {"price": price, "flights": legs, "layovers": [{}] * stops,
                "total_duration": 14 * 60 if stops == 0 else 19 * 60 + rnd.randint(0, 240)}

    best = [flight(total, 1, rnd.choice(["Qatar Airways", "Emirates", "Turkish Airlines", "Finnair"]))]
    others = []
    if origin["key"] == "paris":
        others.append(flight(round(total * 1.18), 0, rnd.choice(["Air France", "Japan Airlines", "ANA"])))
    return {"best_flights": best, "other_flights": others,
            "price_insights": {"price_level": rnd.choice(["low", "typical", "typical", "high"]),
                               "typical_price_range": [round(total * 0.9), round(total * 1.25)]}}


def summarize(data: dict) -> dict | None:
    flights = (data.get("best_flights") or []) + (data.get("other_flights") or [])
    flights = [f for f in flights if isinstance(f.get("price"), (int, float))]
    if not flights:
        return None
    best = min(flights, key=lambda f: f["price"])
    nonstop = [f["price"] for f in flights if not f.get("layovers")]
    legs = best.get("flights") or [{}]
    airlines = []
    for leg in legs:
        a = leg.get("airline")
        if a and a not in airlines:
            airlines.append(a)
    insights = data.get("price_insights") or {}
    rng = insights.get("typical_price_range") or [None, None]
    adults = CONFIG["adults"]
    return {
        "price_total": best["price"],
        "price_per_person": round(best["price"] / adults),
        "airline": " / ".join(airlines),
        "stops": len(best.get("layovers") or []),
        "duration_min": best.get("total_duration", ""),
        "dep_airport": (legs[0].get("departure_airport") or {}).get("id", ""),
        "arr_airport": (legs[-1].get("arrival_airport") or {}).get("id", ""),
        "nonstop_price_total": min(nonstop) if nonstop else "",
        "price_level": insights.get("price_level", ""),
        "typical_low": rng[0] if rng[0] is not None else "",
        "typical_high": rng[1] if len(rng) > 1 and rng[1] is not None else "",
    }


# --------------------------------------------------------------------------- storage

def load_rows() -> list[dict]:
    if not CSV_PATH.exists():
        return []
    with CSV_PATH.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def save_rows(rows: list[dict]) -> None:
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    rows.sort(key=lambda r: (r["run_date"], r["origin"], r["outbound"], r["return"]))
    with CSV_PATH.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})


def write_dashboard_json(rows: list[dict]) -> None:
    JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "config": {k: CONFIG[k] for k in ("trip_name", "destination", "origins", "date_pairs", "adults", "currency")},
        "threshold_per_person": CONFIG["alerts"]["threshold_per_person"],
        "rows": rows,
    }
    JSON_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


# --------------------------------------------------------------------------- alerts

def best_by_day(rows: list[dict], origin_key: str) -> dict[str, dict]:
    """Pour un départ : meilleur prix de chaque jour (toutes dates de voyage confondues)."""
    out: dict[str, dict] = {}
    for r in rows:
        if r["origin"] != origin_key or not r.get("price_total"):
            continue
        p = float(r["price_total"])
        if r["run_date"] not in out or p < float(out[r["run_date"]]["price_total"]):
            out[r["run_date"]] = r
    return out


def compute_alerts(rows: list[dict], today: str) -> list[str]:
    cfg = CONFIG["alerts"]
    adults = CONFIG["adults"]
    msgs = []
    for o in CONFIG["origins"]:
        days = best_by_day(rows, o["key"])
        if today not in days:
            continue
        cur = float(days[today]["price_total"])
        cur_pp = cur / adults
        past = {d: float(r["price_total"]) for d, r in days.items() if d < today}
        prev = past[max(past)] if past else None
        thr = cfg["threshold_per_person"]

        if cur_pp <= thr and (prev is None or prev / adults > thr or cur < prev):
            msgs.append(f"{o['label']} : {cur_pp:.0f} €/pers. — sous votre seuil de {thr} €/pers.")
        if cfg.get("alert_on_new_record_low") and len(past) >= 3 and cur < min(past.values()):
            msgs.append(f"{o['label']} : nouveau prix le plus bas jamais relevé ({cur_pp:.0f} €/pers., "
                        f"précédent {min(past.values()) / adults:.0f} €)")
        week_ago = (dt.date.fromisoformat(today) - dt.timedelta(days=7)).isoformat()
        if week_ago in past:
            drop = (past[week_ago] - cur) / past[week_ago] * 100
            if drop >= cfg["drop_percent_vs_7_days"]:
                msgs.append(f"{o['label']} : -{drop:.0f} % en 7 jours "
                            f"({past[week_ago] / adults:.0f} → {cur_pp:.0f} €/pers.)")
    return msgs


# --------------------------------------------------------------------------- email

def fmt_duration(m) -> str:
    try:
        m = int(m)
        return f"{m // 60}h{m % 60:02d}"
    except (TypeError, ValueError):
        return ""


def build_email(rows: list[dict], today: str, alerts: list[str], reason: str) -> tuple[str, str]:
    adults = CONFIG["adults"]
    lines = []
    for o in CONFIG["origins"]:
        for r in [r for r in rows if r["run_date"] == today and r["origin"] == o["key"]]:
            ns = f"{float(r['nonstop_price_total']) / adults:.0f} €" if r.get("nonstop_price_total") else "—"
            lines.append(
                f"<tr><td>{o['label']}</td><td>{r['outbound']} → {r['return']}</td>"
                f"<td><b>{float(r['price_per_person']):.0f} €</b></td><td>{float(r['price_total']):.0f} €</td>"
                f"<td>{r['airline']}</td><td>{r['stops']}</td><td>{fmt_duration(r['duration_min'])}</td>"
                f"<td>{ns}</td></tr>")
    dash = os.environ.get("DASHBOARD_URL", "")
    alert_html = "".join(f"<li>{a}</li>" for a in alerts) or "<li>Aucune alerte aujourd'hui.</li>"
    best_pp = min((float(r["price_per_person"]) for r in rows if r["run_date"] == today), default=None)
    subject = f"✈️ {CONFIG['trip_name']} — {reason}"
    if best_pp:
        subject += f" — dès {best_pp:.0f} €/pers."
    html = f"""<div style="font-family:system-ui,sans-serif;max-width:720px">
<h2 style="margin:0 0 8px">{CONFIG['trip_name']}</h2>
<p style="color:#666;margin:0 0 16px">Relevé du {today} · {adults} passagers · prix aller-retour, 1 escale max</p>
<ul>{alert_html}</ul>
<table cellpadding="6" style="border-collapse:collapse;font-size:14px" border="1" bordercolor="#ddd">
<tr style="background:#f5f5f5"><th>Départ</th><th>Dates</th><th>€/pers.</th><th>Total</th>
<th>Compagnie</th><th>Escales</th><th>Durée</th><th>Direct €/pers.</th></tr>
{''.join(lines)}</table>
{f'<p><a href="{dash}">Voir le tableau de bord et l’historique →</a></p>' if dash else ''}
</div>"""
    return subject, html


def send_email(subject: str, html: str) -> None:
    host, user, pwd, to = (os.environ.get(k) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "EMAIL_TO"))
    if not all([host, user, pwd, to]):
        print("SMTP non configuré : email non envoyé.")
        return
    port = int(os.environ.get("SMTP_PORT", "465"))
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.attach(MIMEText(html, "html", "utf-8"))
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx) as s:
            s.login(user, pwd)
            s.sendmail(user, [a.strip() for a in to.split(",")], msg.as_string())
    else:
        with smtplib.SMTP(host, port) as s:
            s.starttls(context=ctx)
            s.login(user, pwd)
            s.sendmail(user, [a.strip() for a in to.split(",")], msg.as_string())
    print(f"Email envoyé à {to}")


# --------------------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--date")
    ap.add_argument("--no-email", action="store_true")
    args = ap.parse_args()

    run_date = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    today = run_date.isoformat()
    rows = [r for r in load_rows() if r["run_date"] != today]  # relance le même jour = remplace
    first_run = not rows

    errors = []
    for o in CONFIG["origins"]:
        for pair in CONFIG["date_pairs"]:
            try:
                data = mock_search(o, pair, run_date) if args.mock else serpapi_search(o, pair)
                s = summarize(data)
            except Exception as e:  # une recherche en échec ne bloque pas les autres
                errors.append(f"{o['label']} {pair['outbound']}: {e}")
                continue
            if not s:
                errors.append(f"{o['label']} {pair['outbound']}: aucun vol trouvé")
                continue
            rows.append({"run_date": today, "origin": o["key"], "outbound": pair["outbound"],
                         "return": pair["return"], **s})
            print(f"{today} {o['label']:7} {pair['outbound']}→{pair['return']}: "
                  f"{s['price_per_person']} €/pers. ({s['airline']}, {s['stops']} escale(s))")

    for e in errors:
        print("ERREUR", e, file=sys.stderr)

    save_rows(rows)
    write_dashboard_json(rows)

    alerts = compute_alerts(rows, today)
    weekly = run_date.weekday() == CONFIG["alerts"].get("weekly_summary_weekday", 0)
    if first_run:
        reason = "suivi démarré"
    elif alerts:
        reason = "alerte prix"
    elif weekly:
        reason = "récap hebdo"
    else:
        reason = None
    if errors and not any(r["run_date"] == today for r in rows):
        reason = "erreur de relevé"
        alerts = errors

    if reason:
        subject, html = build_email(rows, today, alerts, reason)
        if args.no_email:
            print(f"\n[email non envoyé] {subject}\n" + "\n".join(f"  - {a}" for a in alerts))
        else:
            send_email(subject, html)
    else:
        print("Pas d'alerte : aucun email.")


if __name__ == "__main__":
    main()
