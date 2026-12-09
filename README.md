# leadforge

Find decision makers at companies that match a customer profile, using only the free tiers of public data
services. **Bring your own keys.** Python 3.9+, standard library only, MIT.

```
firms (Hunter Discover: state, size, industry)
  -> people (Tavily or SerpApi search of public LinkedIn pages; never logs into LinkedIn)
  -> vetting (keep only real decision makers at that firm)
  -> optional work email (finder chain) + verification
  -> candidates.csv for a human to review
```

Every run has hard per-service caps (`caps` in the profile). A call is refused *before* it is sent once its cap is
used, nothing refills a cap mid-run, and every spend is logged to `spend.jsonl` so a run can report credits used
against leads kept.

## Quick start

```bash
python3 -m leadforge demo /tmp/leadforge-demo          # no keys, no network: see what a run produces
set -a; . ./my-keys.env; set +a                         # your own keys (see leadforge/keys.py for the names)
python3 -m leadforge providers                          # which services have keys, and their balances
python3 -m leadforge run examples/acme.json runs/first  # firms -> people -> candidates.csv
python3 -m leadforge bakeoff people.csv runs/bake --finders hunter,snov,skrapp --verifiers emailable,quickemailverification --cap 12
```

## Engine slots

The steps that decide quality are plug-ins (`leadforge/plugins.py`): `filter_firms`, `vet_people`, `already_seen`,
`rank_targets`. leadforge ships simple versions that run on their own; a private engine package can replace any of
them. The simple vetting is deliberately basic: expect false matches.

## Services, measured

Scored on real runs in December 2026 (B2B real-estate decision makers, US). "Helpful" is the share of calls that
ended in a usable result. Sample sizes are small; run your own bake-off before trusting any of this.

**Finding companies and people**

| Service | Role | Result | Verdict |
|---|---|---|---|
| Hunter Discover | companies by state, headcount, industry | free; about 100 per call; the headcount filter is what makes it useful | core |
| SerpApi | Google search of public LinkedIn profiles | ~0.9 vetted leads per search; best titles in results | core |
| Tavily | LinkedIn-restricted search with role text | ~0.75 vetted leads per search; name collisions need exact matching | core |
| Firecrawl | read a firm's leadership page | 15 credits, 1 extra lead | trial |

**Work email: finders** (12 people, the same for every finder; "deliverable" = majority of 3 verifiers)

| Finder | Returned an address | Deliverable | Wrong (undeliverable) | Notes | Verdict |
|---|---|---|---|---|---|
| Hunter Email Finder | 9 / 12 | 5 | 0 | marks catch-all domains honestly | core (small free quota) |
| Snov.io | 6 / 12 | 5 | 0 | async, ~5 s | core |
| Skrapp | 12 / 12 | 6 | 2 | widest reach; flags its own invalid guesses | core, verify every result |
| Icypeas | 5 / 12 | 3 | 0 | async, slow (~60 s) | fallback |
| Tomba | 5 / 12 (free plan: 5 a day) | 1 | 2 | daily cap ended the test | not included |

**Work email: verifiers** (18 real addresses + 2 made-up mailboxes as controls)

| Verifier | Agrees with majority | Unknown | Made-up mailbox on a catch-all domain | Verdict |
|---|---|---|---|---|
| Emailable | 16 / 18 | 2 | risky (correct) | core |
| QuickEmailVerification | 15 / 18 | 2 | risky (correct) | core (100 free a day) |
| Kickbox | 14 / 18 | 0 | **deliverable** (wrong) | not included |

Suggested chain: Hunter → Snov → Skrapp, then Emailable (QuickEmailVerification as tie-break). Treat "risky" (catch-all)
as unverified, not as good.

## Ethics and terms

Use only public pages and your own accounts within each service's terms. leadforge does not scrape behind logins,
does not send messages, and stores nothing but what you ask it to write.

## License

MIT, see `LICENSE`.
