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

Every run has hard per-service caps (`caps` in the profile), and a service without a cap is refused. A call is refused
*before* it is sent once its cap is used, nothing refills a cap mid-run, one failed call never loses the run's rows,
and every spend is logged to `spend.jsonl` so a run can report credits used
against leads kept.

## Scoreboard

Measured 17 Dec 2026 (teampage and its site reader re-run 18 Dec 2026) on 100 US firms (50 real estate operators, 25 HVAC contractors, 25 developers), against an answer
key of **198 leaders** checked by hand from the firms' own sites and public pages, with a source link for every verdict.
Every name any source gave was judged; a name nobody could prove either way is "unproven", never counted as right.
The same firms, the same day, 0 paid credits for every row.

| Source | Leaders found | Firms with a leader | Wrong people | Precision |
|---|---|---|---|---|
| leadforge `teampage` site reader | **82** (41%) | 29 | **5** | **94%** |
| another open-source lead crawler | 67 (34%) | 25 | 23 | 74% |
| leadforge `teampage` as shipped (LinkedIn-confirmed + press tier + site tier) | 59 (30%) | 26 | 3 | 95% |
| leadforge `teampage` 17 Dec (LinkedIn-confirmed + site tier) | 38 (19%) | 22 | 2 | 95% |
| that crawler + leadforge's LinkedIn check | 32 (16%) | 19 | 4 | 89% |
| leadforge `teampage` before the site tier (LinkedIn-confirmed only) | 31 (16%) | 20 | 2 | 94% |
| leadforge `searxng` people search + engine vetting | 18 (9%) | 16 | 33 | 35% |

By segment (site reader vs the other crawler): developers 40 vs 28 of 75, HVAC 7 vs 3 of 26, real estate 35 vs 36 of
97, the one segment where the other crawler still finds more. teampage as shipped: developers 27 (0 wrong), HVAC 5
(0 wrong), real estate 27 (3 wrong); free search results move it by about one leader a run (57 to 59 over
four runs of the same code family, never more than 3 wrong). Of the 9 real estate leaders the other crawler finds and it does not, 8 are read
from their own pages and dropped at the LinkedIn check (a result naming another firm, a namesake or a slogan headline,
with no third-party page to settle it) and 1 is on a site that refuses automated visitors, a headless browser included.

What it says: the site reader finds the most leaders with the fewest wrong people. `teampage` ships each of them with a
LinkedIn profile when one confirms the top title, and otherwise, when no result contradicts the page, as the **site
tier**: `linkedin` empty, `confidence` "site", the firm's own page as the evidence (rule M-PR96). A LinkedIn result
showing another role or another firm drops the person unless a third-party page (news, a press release, a business
directory) names them with a top title at this firm in one phrase ("Jane Roe, CEO of Acme", "Acme President Jane
Roe"): that person goes out as the **press tier** (`confidence` "press", that page and the team page as the evidence).
"Retired", "former" or "ex-" always drops the person. The site reader's other leaders are mostly lost to namesakes and
to headlines that are a role or a slogan. Search engines alone mostly return people at other firms
with similar names. Only free sources are on the board. How to score a source yourself:

```bash
python3 -m leadforge bench truth.json arm-a.json arm-b.json [--segment hvac]   # the table above
python3 -m leadforge bench truth.json arm-new.json --pool                       # names a person still has to judge
```

The answer key holds people's names, so it is kept private; the scorer (`leadforge/bench.py`) and its rules are here. Rule
(M-PR95): every gap another source shows becomes a fix with a test, and the board is re-run after each change and monthly.

## Quick start

```bash
python3 -m leadforge demo /tmp/leadforge-demo          # no keys, no network: see what a run produces
set -a; . ./my-keys.env; set +a                         # your own keys (see leadforge/keys.py for the names)
python3 -m leadforge providers                          # which services have keys, and their balances
python3 -m leadforge run examples/acme.json runs/first  # firms -> people -> candidates.csv (refused if a cap or key is missing)
python3 -m leadforge bakeoff people.csv runs/bake --finders hunter,snov,skrapp --verifiers emailable,quickemailverification --cap 12
```

## Companies from public records (no search service)

Step 1 can come from files US public bodies publish for free, sized by what the employer itself reported:

```bash
python3 -m leadforge records download form5500 data --years 2024,2025   # DOL plan returns (~30 MB a year)
python3 -m leadforge records download osha300a data                     # OSHA 300A injury summaries (employees per site)
python3 -m leadforge records download cslb data                         # California C-20 (HVAC) licences, county by county
python3 -m leadforge records download cslb-personnel data               # California officers and owners per licence
python3 -m leadforge records download tdlr data                         # Texas air-conditioning licences
python3 -m leadforge records firms data firms.csv --states TX,OH --naics 531,2361 --min-staff 150 --years 2024,2025
python3 -m leadforge records firms data hvac.csv --states CA,TX --naics 238220 --min-staff 30 --licences cslb,tdlr --websites 50
```

`form5500` gives name, EIN, address, phone, NAICS code, active plan participants and the plan signer (union funds are
skipped); `osha300a` gives employees per site, summed per company; the two join on EIN, then on name and state. Licence
lists add phone, address and the licence holder to a sized firm with the same name. Records carry no website:
`--websites N` asks `searxng` (`SEARXNG_URL`) for one, N searches at most. Measured 12 Dec 2026 on Texas, Ohio and
Illinois real estate (NAICS 531/2361, 150+): about 400 firms, under a fifth of them in a free company-search list of the
same states; a website for 32 of 40 sampled. NAICS codes are self-reported: about 1 in 6 firms is not what its code says, so
the firm filter and a human read stay.

In a profile, `"firms_source": "records"` runs the same steps from these files instead of Hunter Discover:

```json
{"firms_source": "records", "states": ["TX", "OH"], "max_firms": 40,
 "records": {"data_dir": "data", "naics": ["531", "2361"], "min_staff": 150, "years": ["2024", "2025"], "osha_year": "2024"},
 "website_service": "searxng", "people_service": ["searxng", "tavily"],
 "caps": {"searxng": 120, "tavily": 20}}
```

Firms are taken biggest first, spread across states; one website search each (seen firms are skipped by name first);
`max_firms` counts firms that got a website and passed the filter. `records` also takes `max_staff` (the biggest filers are
often national groups filed under a borrowed industry code), `licences` (["cslb", "tdlr"]), `require_licence` and
`classification`. Record firms are searched under their trading name (the "dba" name, or the filed name without legal
endings); the filed name stays in `legal_name`. `people_service` may be a list: the next service is asked only for firms where the
one before found nobody who passed vetting, so a free search can go first and a paid one fill the gaps. Website and
people searches on the same service share its cap.

### Licences first (trade contractors)

For a trade where a state licence proves the business (HVAC), start from the licence lists instead of an industry code. Every
licensed business needs a size from Form 5500 or OSHA 300A filed under the same name in the same state, else it is dropped
(unknown size = drop); the match is strict (same name in a trade code or the same city; a name that agrees only without its
trade words also needs the same city). The licence's issue date comes along as `founded` with `age_source` (a firm age proof
a campaign can use); the licence holder or qualifying officer comes along as `contact`.

```
python3 -m leadforge records refresh DIR                         # cslb, tdlr, txentity: each downloaded at most once a week
python3 -m leadforge records firms data hvac.csv --states TX,CA --min-staff 30 --licences cslb,tdlr --licence-first --licence-dir DIR --entity-age
```

```json
{"firms_source": "records", "states": ["TX", "CA"], "people_service": ["licence_holder", "searxng", "teampage"],
 "records": {"data_dir": "data", "licence_dir": "DIR", "licence_first": true, "licences": ["cslb", "tdlr"], "min_staff": 30,
             "entity_age": true, "years": ["2024", "2025"], "osha_year": "2024"}}
```

* `cslb` carries the licence issue date. `tdlr` (Texas) carries none; with `entity_age` a Texas firm with no licence date takes the
  charter date of the one Texas entity whose name is exactly the licensed business's (`txentity`, Comptroller open data), a weaker proof that a campaign may or may
  not accept. Florida (DBPR) and Arizona (ROC) publish their lists behind a bot challenge and are not read.
* `licence_holder` (people service) makes a lead of the person the licence record names only when a second source confirms the
  title: the person's own LinkedIn profile showing a top title at this firm, or the firm's own team page printing the name next to
  one. A record name alone is never a lead; a plan signer is not a licence holder.
* The run's `report.json` has `records_funnel`: per licence list the licensed businesses, how many got a size, how many had none
  or were ambiguous, plus firms with a date, record contacts tried and owners confirmed.
* The files are public records of named people and businesses: they live under `DIR/<source>/` and are never committed.

### Websites from Overture Maps (no search)

Records have no website, and a search for each firm spends the monthly search share. [Overture Maps](https://overturemaps.org)
publishes free business listings (name, address, website; a release every month). With `"overture": true` in the profile's
`records`, a firm with no website yet is looked up there first, and only a firm Overture cannot place is searched. The order is:
the website a licence list gave (`website_from_licence`), then Overture (`website_from_overture`), then the search. Measured 19 Dec
2026 on Florida and Virginia HVAC: a website for 19 of 40 firms considered, the same domain as our own search 17 of 19 times (the
other two were the same firm on an older domain); 703 of the 4,041 firms on the Virginia licence list.

```bash
pip install duckdb                      # optional: only the download needs it, nothing else in leadforge does
python3 -m leadforge records refresh DIR --sources overture --overture-states VA,FL \
    --overture-categories hvac_service,plumbing,contractor,building_contractor,commercial_refrigeration,air_duct_cleaning_service,hvac_supplier,mechanical_engineer,altering_and_remodeling_contractor
```

The categories are Overture place categories and come from the caller (the example is HVAC; real estate would be others). The
newest release is found by listing the public bucket (no account, nothing paid), one scan covers all the states asked for (about
4 minutes and 5 MB for two states), and it writes `DIR/overture/<release>/<ST>.csv` (name, city, state, postcode, website,
category) and `manifest.json` last. A refresh never runs more than once in 28 days (releases are monthly), repeats the states and
categories already held when none are named, adds new ones to them, and a failed download keeps the files in use. The profile
takes `"overture_deny": [...]` to replace the built-in list of equipment-maker domains (carrier.com, bryant.com, trane.com and
the other dealer-locator hosts).

The match is strict: the same name after `records.name_key` (filed name and trading name both tried), in the same state; the
same city is preferred, and a state-only match counts only when the name is the one listing in the state. Refused: Facebook,
Yelp, `business.site`, free site builders (their domain is shared), a page deep in a host that does not carry the firm's name
(dealer locators, third-party listings), and two different websites for one match. Unsure gives nothing and the search runs.

## Change the target

Nothing is tied to one industry. A profile (JSON) sets who you look for:

| Key | Example | Meaning |
|---|---|---|
| `industry` | `"Real Estate"`, `"Construction"`, `"Hospital & Health Care"` | Hunter Discover industry name (null for any) |
| `headcounts` | `["51-200", "201-500"]` | company size bands (Hunter's) |
| `states` | `["TX", "FL"]` | US states searched, one Discover call each |
| `titles_query` | `"CEO OR Owner OR \"Head of Operations\""` | the titles the people search asks for |
| `skip_words` | `["franchise", "association"]` | company names to drop |
| `people_service` | `"tavily"` or `"serpapi"` | who finds the people |
| `email_finder`, `email_verifier` | `"snov"`, `"emailable"` | optional work email step |
| `caps` | `{"hunter_discover": 5, "tavily": 50}` | **required** for every service the run uses; 0 = don't use |

A profile with a missing cap, an unknown service or a missing key is refused before anything is spent.
`keywords` (e.g. `["hvac"]`) narrows the company search; `cities` (e.g. `[["TX", "Dallas"]]`) searches those cities instead of their whole state. A firm found twice is searched for people once.

## Several campaigns, one client

Keep one `client.json` with what every campaign shares, and one small file per campaign that `extends` it:

```
clients/acme/client.json            # seen database, excluded companies, monthly caps, ledger_dir
clients/acme/campaigns/ceo-linkedin.json   {"extends": "../client.json", "industry": "Real Estate", ...}
clients/acme/campaigns/hvac-email.json     {"extends": "../client.json", "industry": "Construction", "keywords": ["hvac"], ...}
```

`monthly_caps` + `ledger_dir` make every campaign and every run draw from one monthly ledger per service, so
campaigns cannot drain a free tier between them (`ledger_dir/<YYYY-MM>.json` shows who used what). With a ledger, every
service the run uses needs a monthly cap, and `monthly_caps` without `ledger_dir` is refused. Relative paths are read
from the file that sets them. `monthly_share` splits a month between campaigns, e.g.
`{"2027-01": {"campaign-a": {"tavily": 500}, "campaign-b": {"tavily": 300}}}` in the client file: a campaign stops at
its own part even while the month has room, a service missing from its row gets nothing, a month or campaign with no
row is refused (never unlimited), and shares that add up to more than the monthly cap are refused. `exclude_companies` drops those companies (e.g. existing customers). The bake-off does
not use the ledger: count its spend yourself.

**A second free account.** A service with its own API key can draw on a second account's credits on top of the first:
give its monthly cap one number per account, `"monthly_caps": {"prospeo": [80, 80]}` (a plain `80` is one account, as always),
and set the second key under the same name with `_2` on the end (`PROSPEO_API_KEY_2`; Snov and Tomba need both of their
names, `SNOV_CLIENT_ID_2` + `SNOV_CLIENT_SECRET_2`). Spending goes to account 1 until its own number is used, then to
account 2; when a provider answers that an account's credits are gone (HTTP 402, or its own "insufficient credits" reply),
the same call is sent again on the next account, charged once there, and the first account is not asked again that month.
An account counts only once its key is set, so a cap set before the key arrives leaves account 1 working alone (the run
log says so). `monthly_share` keeps naming the service (`"prospeo": 30`): a share is part of the service's total over all its
accounts. In the ledger the service's row is still the whole month (`used`, and `by` campaign); `prospeo#2` counts account 2
on its own (account 1 is the total less the others, so earlier history and jobs that know nothing of accounts count as
account 1), and `"out": [1]` in the row marks an account the provider said was empty. `leadforge providers` lists each
extra account's balance. Not for `searxng`, `teampage`, `smtpcheck` and the other services with no credits of their own.
`smtpcheck` is your own email verifier: `leadforge/tools/smtpcheck.py` runs on a server whose outbound port 25 is
open (few hosts allow it by default; check before you buy) and leadforge calls it over SSH (`SMTPCHECK_SSH=user@host`).
It asks the mail server about the address and about a made-up one at the same domain, then hangs up before DATA:
no mail is sent. Server settings in `/etc/smtpcheck.env`: `CHK_HELO` (a name whose forward and reverse DNS match the
server), `CHK_FROM` (an address at a domain with an SPF record for the server), gap between connections, per-domain
and daily caps; answers are cached. Use it first in a chain, e.g. `"email_verifier": ["smtpcheck", "quickemailverification"]`:
its `catch_all` becomes `risky` (final), and `blocked` (a blocklist refused the server) becomes `unknown`, so only
those go to the paid tier. Measured on 100 real business addresses against QuickEmailVerification: same verdict on 86,
more definite on 5, refused by a blocklist on 19.
`searxng` is a free people search through your own SearXNG relay (`SEARXNG_URL`, json format on). Measured 10 Dec 2026 on
20 real-estate firms against serpapi (Google): it found a decision-maker at 8 firms where serpapi found one at 13, and
8 usable leads against 19 (2 per firm). Google, DuckDuckGo, Brave and Qwant blocked a home connection at once; Bing and
Yahoo answered. Use it as a first pass in front of serpapi, not instead of it.
`exa` (`EXA_API_KEY`) asks Exa's people index for the firm's name and domain plus the titles you want; only roles with no end
date are kept, and the evidence is `Name - Title at Company | Current role: Title at Company`, so the same vetting reads it.
Exa's 402 (the month's credit used up) stops it for the rest of the run like a cap. A good place in a chain is after the free
searches and before the paid ones: `["searxng", "teampage", "exa", "serpapi"]`.
`pdl` (`PDL_API_KEY`) asks People Data Labs for people whose current job is at the firm's website at owner or C-suite level
(at most 3 profiles a firm, 1 credit each); a profile at another site is dropped, and the evidence has the same shape as
`exa`'s. Its free plan (100 credits a month, no card, contact fields hidden) answers 402 when used up, read as a cap. Its
allowance is small, so it goes last in a chain.
`teampage` reads the firm's own website (home page plus up to 6 team, leadership or about pages on the same site,
robots.txt respected, standard library only) for names printed next to a top title, then looks each one up once on
SearXNG for a LinkedIn profile that names the person and whose own role (title middle or the snippet's "Role at
Company") is a top title at this firm; that role becomes the row's title. It needs caps for `teampage` (pages read) and `searxng` (lookups),
and goes last in a people chain: `["searxng", "teampage"]`. Measured 12 Dec 2026 on 22 real-estate firms where the
search found nobody: it found a confirmed top person (CEO, founder, managing partner) at 4, each one checked by hand as right. Pages drawn by JavaScript can be read
in a headless browser (`leadforge.render`, optional): with `LEADFORGE_RENDER=1` and Playwright installed (`pip install playwright &&
python -m playwright install chromium`), a site whose plain pages show no leader is read again after its scripts ran, the home page
and up to 6 team pages, robots rules obeyed, leadforge's own user agent, the firm's own host only, every page charged to the
`teampage` cap. A site that refused the plain reader on any page (401, 403, 429, 503 and the like) is not opened in the browser, a bot wall is never worked around, and a page's scripts may not reach this machine or a private network. Without
Playwright nothing changes. On the 100-firm board (18 Dec 2026) the browser read 100 more pages and found 0 more leaders (59 right,
3 wrong either way), so it is a safety net for sites that draw their team in the browser, not a source of today's numbers.
`patterns` is a free email finder: it tries the usual address shapes for a person (first.last, flast, first, firstlast; at most
4 tries) through `smtpcheck` and returns one only when smtpcheck calls it deliverable. A catch-all, blocked or unreachable domain
ends the tries at once, because nothing can be told apart there. Put it first, before a paid finder; it needs the `smtpcheck`
cap and SMTPCHECK_SSH.
`email_finder` and `email_verifier` may be lists: finders are tried in order until one finds an address; the first
verifier decides unless it answers "unknown". Each row carries a `confidence` and `vet` reason from the engine, so a
reviewer can read only the rows marked `check`.
The basic vetting looks for common decision-maker words; an engine can define its own titles per client.

## Engine slots

The steps that decide quality are plug-ins (`leadforge/plugins.py`): `filter_firms`, `is_excluded` (the exclude_companies rule, asked before a firm costs a website search), `vet_people`, `already_seen`,
`rank_targets`. leadforge ships simple versions that run on their own; a private engine package can replace any of
them. The simple vetting is deliberately basic: expect false matches. If an engine is installed but fails to import,
the run stops instead of silently falling back (which would also switch dedupe off). `LEADFORGE_ENGINE=basic`
forces the built-in steps.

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
| Exa (`exa`, category people) | people search with each person's current title and employer | 19 Dec 2026, 5 known leaders at 4 firms: found 4 with the right title; about 8 in 10 results were at the searched firm. Free plan: $10 of credit a month, no card (about 1,400 searches) | core |
| People Data Labs (`pdl`) | people search by firm website, owner/C-suite level, current title + LinkedIn | 19 Dec 2026, 5 known leaders at 4 firms: found 3, every result at the searched firm. Free plan: 100 credits a month (1 per profile), no card, contact data hidden | core |

**Work email: finders** (12 people, the same for every finder; "deliverable" = majority of 3 verifiers)

| Finder | Returned an address | Deliverable | Wrong (undeliverable) | Notes | Verdict |
|---|---|---|---|---|---|
| Hunter Email Finder | 9 / 12 | 5 | 0 | marks catch-all domains honestly | core (small free quota) |
| Snov.io | 6 / 12 | 5 | 0 | async, ~5 s | core |
| Skrapp | 12 / 12 | 6 | 2 | widest reach; flags its own invalid guesses | core, verify every result |
| Icypeas | 5 / 12 | 3 | 0 | async, slow (~60 s) | fallback |
| Tomba | 5 / 12 (free plan: 5 a day) | 1 | 2 | daily cap ended the test | not included |
| patterns (own) | builds first.last, flast, first, firstlast and asks `smtpcheck` | accepted only when smtpcheck says deliverable | no credits, only the checker's own limits; stops at a catch-all or blocked domain | free first step: `["patterns", "hunter", ...]` |
| Prospeo | 2 / 5 (second test) | 2 | 0 | free plan 100 credits a month, API 50 a day; a credit only when found (`NO_MATCH` is free) | free plan, after `patterns` |
| GetProspect | 3 / 5 (second test) | 3 | 0 | free plan 50 a month; a credit only for a valid find; found one address on the firm's second mail domain; slow (up to ~100 s) | free plan, after Prospeo |
| Datagma | not tested yet | | | free plan with API (pricing page: 100 credits a month); 0 credits when nothing verified; catch-all finds come back as low-confidence guesses; key in the `apiId` query | wired, off until `DATAGMA_API_KEY` is set |
| Lusha | not tested yet | | | free plan 40 credits a month, API with strict rate limits; v3 `contacts/search-and-enrich` (v2 stopped 30 Nov 2026); 2 credits a lookup (search + email), so its cap is in credits; work addresses only | wired, off until `LUSHA_API_KEY` is set |
| Minelead | not tested yet | | | free plan 25 credits a month with API; 1 credit a lookup; the finder's response fields are not published, so the reader is tolerant until the first live test | wired, off until `MINELEAD_API_KEY` is set |

Second test (17 Dec 2026): 5 people at 5 firms the first chain missed (two Mimecast or Proofpoint domains that refuse
the checker, one firm that mails from a second domain). Prospeo and GetProspect together found 3 of 5; every find was
confirmed by `smtpcheck`, by a public copy of the address, or by both finders giving the same address. Both send the key in a header (`PROSPEO_API_KEY`,
`GETPROSPECT_API_KEY`). Datagma, Lusha and Minelead (`DATAGMA_API_KEY`, `LUSHA_API_KEY`, `MINELEAD_API_KEY`) are built and tested with
a fake HTTP only; each needs a sign-up (phone or CAPTCHA) before a live test.

**Work email: verifiers** (18 real addresses + 2 made-up mailboxes as controls)

| Verifier | Agrees with majority | Unknown | Made-up mailbox on a catch-all domain | Verdict |
|---|---|---|---|---|
| Emailable | 16 / 18 | 2 | risky (correct) | core |
| QuickEmailVerification | 15 / 18 | 2 | risky (correct) | core (100 free a day) |
| Kickbox | 14 / 18 | 0 | **deliverable** (wrong) | not included |

Suggested chain: patterns → Prospeo → GetProspect (free plans) → Hunter → Snov → Skrapp, then Emailable (QuickEmailVerification as tie-break). Treat "risky" (catch-all)
as unverified, not as good.

## Ethics and terms

Use only public pages and your own accounts within each service's terms. leadforge does not scrape behind logins,
does not send messages, and stores nothing but what you ask it to write.

## License

MIT, see `LICENSE`.
