# Rota Curitiba

Bus trip planner for Curitiba: plans trips on real URBS timetables with transfers, shows next departures at every stop, searches addresses, and follows your location live.

- Bus data: URBS open data via dadosabertos.c3sl.ufpr.br (snapshot 08/12/2026)
- Metropolitan lines: AMEP (Agência de Assuntos Metropolitanos do Paraná), from its official timetable viewer (editor.mobilibus.com, project 190vp), refreshed weekly by `tools/update.py`
- Streets, places and addresses: © OpenStreetMap contributors (ODbL)
- Places: Foursquare Open Source Places (Apache License 2.0)

Open `index.html` from GitHub Pages (https) and allow location when the browser asks.

## Automatic timetable updates

Every Monday morning a GitHub Action (`.github/workflows/update-timetables.yml`) downloads the newest URBS
snapshot, rebuilds `data.json` with the scripts in `tools/`, and commits it only if timetables, stops or lines
changed. You can also run it any time from the repository's **Actions** tab → *Update URBS timetables* → **Run workflow**.

## Live buses, alerts, fares

Trip details and stop boards show live buses; a trip can remind you when to leave (with a safety margin), shows its fare (transfers inside terminals and tube stations are free), and there is an accessible mode and a Portuguese version.


Trip details can show where your bus is right now, whether it is late, and when it really arrives. The positions come from URBS's live GPS feed through a small relay in [`relay/`](relay/) (Cloudflare Worker, see its README to deploy).
