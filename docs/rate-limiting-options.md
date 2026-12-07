---
generated-by: Claude Code
generated-on: 2026-12-02
prompted-by: jakeross
---

# Rate limiting the public API: options

Discovery for [BDMS-1610](https://nmbgmr.atlassian.net/browse/BDMS-1610), split
from the BDMS-1607 outage ("API and health checks failing, possible cause: bot
traffic"). It compares ways to rate-limit anonymous clients and recommends one.
It builds nothing. Web application firewall rules and load balancing as such
are out of scope for the ticket. Where an option depends on them, that is
called out rather than designed.

## What we are protecting, and what is already in place

- **Deployment:** App Engine standard (`.github/app.template.yaml`),
  `gunicorn -w 8` per instance, `max_concurrent_requests: 6`, 1 to 10
  instances in production (`CD_production.yml`). No Redis or other shared
  cache is attached to the API.
- **The expensive path:** anonymous `GET /ogcapi/collections/*/items`. pygeoapi
  is mounted as a raw Starlette app (`core/pygeoapi.py`), not as FastAPI
  routes. That matters below.
- **In progress:**
  - BDMS-1608 (OcotilloAPI#1076, not yet merged) caps a public page at 1,000
    features and returns 400 above that. Until it ships, `max_items` is still
    10,000 and one request can still ask for 10,000. This recommendation
    assumes the cap is in place first.
  - The cap bounds the cost of one request. Nothing bounds how many requests
    one client sends. That is the gap a rate limiter fills.
- **Already done:** App Engine scaling settings from the July outage
  (`docs/app-engine-request-starvation.md`).
- **Legitimate burst to allow for:** an OcotilloUI map load. `useThingLayers`
  defines 24 OGC layers. Each active layer pages through `useOGCLayer` at 1,000
  features per request, up to 20 pages.
  - One browser, or one office behind a shared NAT address, can send a few
    hundred requests within seconds.
  - The map makes up to four attempts per page (`retries: 4` counts the first),
    so a 429 is retried three times, with backoff totalling about 3.2-4.5
    seconds (`src/utils/httpRetry.ts`, `useOGCLayer`). It does not read
    `Retry-After`. A limit tighter than a map load therefore fails layers for
    real users.

## Options

### 1. Cloud Armor rate-based rules (at the edge)

Cloud Armor security policies support `throttle` and `rate_based_ban` rules
keyed on client IP (or `X-Forwarded-For`, a header, or a path), evaluated
before a request reaches App Engine.

- **Pros:**
  - Rejected requests never start an instance, hold a gunicorn worker, or touch
    Cloud SQL.
  - One counter shared by every instance, not one per process. Thresholds are
    approximate and enforced per region, not exact and global, which is fine
    for one regional App Engine backend.
  - Bans can escalate automatically (`rate_based_ban`), and the same policy
    later carries the IP deny list BDMS-1611 needs.
- **Cons:**
  - Cloud Armor attaches only to a load balancer. App Engine would need an
    external Application Load Balancer with a serverless NEG in front of it,
    and the custom domain moved to it.
  - App Engine ingress must then be restricted to
    `internal-and-cloud-load-balancing`, or bots bypass the policy through the
    `*.appspot.com` URL.
  - That is load-balancing work, which this ticket puts out of scope, and it
    changes how every request reaches the API, so it needs its own ticket and a
    careful cutover.
- **Cost:** a load balancer forwarding rule plus Cloud Armor Standard charges
  (per policy, per rule, per million requests evaluated). At our traffic that
  is roughly tens of dollars a month. Check the current Cloud Armor and Cloud
  Load Balancing pricing pages before committing; this is an estimate.

### 2. App-level limiter, in process memory

A per-IP token bucket inside the app, rejecting with `429` and `Retry-After`.

- **slowapi**, the usual FastAPI choice, works by decorating routes and by a
  middleware that consults route-level limits. The `/ogcapi` mount has no
  FastAPI routes to decorate. Whatever is used must run as **plain ASGI
  middleware** matched on the path prefix, the same way
  `core/internal_ogc_auth.py` gates `/ogcapi-internal`, and for the same
  reason: not `BaseHTTPMiddleware`, which buffers whole responses. That is
  about 60 lines and needs no new dependency.
- **Client identity:** behind App Engine, `request.client.host` is Google's
  front end, not the client. Key on `X-AppEngine-User-IP`: App Engine sets it
  and strips any copy a client sends, unlike the leftmost `X-Forwarded-For`
  entry, which a client can forge. Verify on staging before relying on it.
- **Pros:**
  - No infrastructure; one PR.
  - Can be scoped to the anonymous mount only, leaving `/ogcapi-internal` and
    authenticated routes alone.
  - Each rejection can log the key and path, which also produces the evidence
    BDMS-1611 needs.
- **Cons:**
  - Counters are per process. With 8 workers on up to 10 instances, a client
    hitting every process gets up to **80x** the configured limit. It still
    bounds a single aggressive client. It does not stop a distributed one.
  - Counters reset whenever an instance recycles.
  - A rejected request has still been routed to an instance and taken a
    concurrency slot, though only for microseconds. The 429 returns before
    pygeoapi or the database is involved, so the slot frees almost at once.

### 3. App-level limiter with a shared counter

The same middleware, with counters in a store every process shares.

- **Redis (Memorystore):**
  - Gives exact, global limits.
  - App Engine standard reaches Memorystore only through a Serverless VPC
    Access connector. That means two new pieces of infrastructure (the
    instance and the connector), paid for around the clock, for one feature.
  - It also adds a network hop to every request, and the limiter has to choose
    whether to fail open or closed when Redis is down.
- **Postgres:** a counter table needs no new infrastructure, but it adds a
  write per request to the Cloud SQL instance that is already the bottleneck
  under bot load. **Not recommended.**

### 4. App Engine firewall

The App Engine firewall allows or denies by IP range only. It does not count
requests, so it is **not a rate limiter**. It is the cheapest tool for
BDMS-1611's "block offending IPs" and costs nothing. It needs the addresses to
be known and fairly stable.

## Comparison

| | Cloud Armor | In-process limiter | Shared-counter limiter | App Engine firewall |
|---|---|---|---|---|
| Stops load before the app | **yes** | no (cheap 429) | no (cheap 429) | **yes** |
| Limit shared across instances | **yes** (approximate, per region) | no (up to 80x) | **yes** (exact) | n/a |
| Handles distributed bots | partly (per IP) | no | partly (per IP) | no |
| New infrastructure | LB + policy | **none** | Memorystore + VPC connector | **none** |
| Effort | Medium-large, needs a cutover | **Small** | Medium | Small, per IP |
| In this ticket's scope | needs LB work (out of scope) | **yes** | yes | BDMS-1611 |

## Recommendation

1. **Now:** an in-process, per-IP token bucket as ASGI middleware on the
   **public `/ogcapi` mount only**.
   - Key: `X-AppEngine-User-IP`.
   - Response: `429` with `Retry-After`.
   - Logging: each rejection logs the client key and path.
   - Sizing: start generous, sized above a full map load (on the order of
     several hundred requests a minute per IP, with a burst allowance), then
     tighten using the rejection logs. It is crude because of the per-process
     multiplier. It is also small, reversible, and inside this ticket's scope.
   - That would be a follow-up implementation ticket.
2. **If bots persist or go distributed:** Cloud Armor in front of App Engine,
   as its own ticket. It also becomes the natural home for the BDMS-1611 deny
   list. It is the only option that keeps attack traffic off the instances
   entirely.
3. **Skip** the Postgres-backed counter, and Memorystore for this purpose
   alone.

### For BDMS-1611 (block offending IPs)

Apitally request logging is on in production (`core/initializers.py`,
`log_request_headers=True`). Its header masking covers only auth, token, key,
secret and cookie headers, so the logged requests keep `X-Forwarded-For`. That,
together with Cloud Logging's App Engine request logs, is where to find the
addresses behind each outage. The App Engine firewall can block them today,
without waiting for any of the options above.

## Open questions

- Was the BDMS-1607 traffic one or a few IPs, or many? The outage analysis
  attached to BDMS-1607 should say. A few IPs makes option 2 plus the firewall
  enough; many makes Cloud Armor worth the cutover.
- Do any known heavy consumers (partner agencies, scheduled scripts) need an
  allowlist or a key that exempts them from the public limit?
