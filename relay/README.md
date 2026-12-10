# Rota Curitiba live relay

A small Cloudflare Worker that gives Rota Curitiba live bus positions.

URBS's live feed (the one ItiBus uses) sends **every bus in Curitiba to every client**, about
3.6 MB per minute, which is far too much for a phone. This relay keeps **one** connection to the
feed while someone is using the app, remembers the latest position of each bus, and answers

    GET /live?l=621,703

with only the buses of those lines (a few KB). From 5:30 to midnight (Curitiba time) it stays connected
even when nobody is using the app, so nobody waits for URBS's first round of positions (~40 s); at night
it disconnects after 10 minutes without requests. That is ~8,500 GB-s a day of the free plan's 13,000. Every 30 s it saves the positions to its storage, so a
restart (redeploy, eviction) starts from them instead of an empty map while URBS sends its first round. `GET /status` shows whether it is connected.

It also sends **leave alerts**: the app posts a Web Push subscription and the moments to notify
(`POST /alert`, `DELETE /alert?id=`), and a second Durable Object sends the notifications at those
times. Its VAPID key is created on first use (`GET /vapid`). Only real push services are accepted.

## Deploy (free Cloudflare account)

1. Cloudflare dashboard → **Workers & Pages** → **Create** → **Import a repository**.
2. Connect GitHub and pick **rota-curitiba**.
3. Set **Path / root directory** to `relay`, leave the build command empty and the deploy
   command `npx wrangler deploy`, then **Deploy**.
4. Copy the address it gets (like `https://rota-curitiba.<you>.workers.dev`).

To try it before it is built into the site, open
`https://arthurpmm.github.io/rota-curitiba/?live=https://rota-curitiba.<you>.workers.dev`
(the phone remembers it; `?live=` with nothing after it forgets it).

## Notes

- The feed is undocumented and can change or disappear; the app then quietly goes back to the timetable.
- Allowed sites are set in `wrangler.toml` (`ALLOWED_ORIGINS`).
- It runs on the Workers free plan (one Durable Object).
