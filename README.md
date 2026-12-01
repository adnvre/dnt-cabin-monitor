# DNT-hytteovervåker

Sjekker DNT-hyttene i `cabins.json` hvert 30. minutt og sender e-post når en natt som var booket blir ledig (f.eks. ved avbestilling).

Inspirert av [deagjerde/dnt-cabin-monitor](https://github.com/deagjerde/dnt-cabin-monitor), men skrevet i Python og bruker DNT sitt kalender-API, så det blir ett kall per hytte i stedet for ett per natt.

## Slik virker det

1. GitHub Actions kjører `monitor.py` hvert 30. minutt.
2. For hver hytte hentes ledighet til og med 31.12. i år fra `https://hyttebestilling.dnt.no/api/booking/availability-calendar`. Fra oktober tas også neste år med (se under).
3. Resultatet sammenlignes med `state.json`. Nye ledige netter gir én samlet e-post.
4. `state.json` committes tilbake bare når ledigheten har endret seg.

## Hvilke netter varsles

Bare netter du faktisk vil ha:

- **lørdag → søndag**
- **fredag → lørdag** (slå av med `INCLUDE_FRIDAY = False` i `monitor.py`)
- **natten før en norsk helligdag**: avreise dagen før, hjemreise på helligdagen. Gjelder nyttårsdag, skjærtorsdag, langfredag, 1. og 2. påskedag, 1. mai, 17. mai, Kristi himmelfartsdag, 1. og 2. pinsedag, og 1. og 2. juledag. Datoene beregnes automatisk hvert år.

`state.json` lagrer fortsatt alle ledige netter. Filteret brukes bare når varselet lages.

## Når nytt bookingår åpner

DNT åpner som regel booking for neste år første arbeidsdag i november, til og med nyttårsaften året etter. Fra 1. oktober ser overvåkeren derfor også på neste år (`RELEASE_WATCH_MONTH`). Når over 30 netter åpner samtidig for én hytte (`RELEASE_THRESHOLD`), sendes én oppsummering, «Booking har åpnet», med antall ledige helgenetter og en liste over nettene før helligdager. Da slipper du en e-post med hundre linjer.

Første gang en hytte sjekkes lagres bare tilstanden, uten varsel. Sett `NOTIFY_ON_FIRST_RUN=true` hvis du vil få varsel om alt som allerede er ledig.

## Rapport over ledige helger

Den manuelle jobben **DNT-rapport** lister *alle* ledige helgenetter og netter før helligdager, ikke bare nye:

1. **Actions → DNT-rapport → Run workflow**
2. Kryss av hyttene du vil se. Ingen avkrysset betyr alle.
3. Rapporten sendes på e-post, sortert per dato, og vises også som tabell på kjøringssiden.

Fra terminalen: `gh workflow run report.yml -f c101297=true -f c10772=true`

Rapporten endrer ikke `state.json`, så den påvirker ikke varslene.

## Legge til hytter

Finn ID-en i URL-en på hyttesiden, f.eks. `https://hyttebestilling.dnt.no/hytte/101209` → `101209`, og legg den inn i `cabins.json`:

```json
[
  {"id": "101209", "name": "Fuglemyrhytta"},
  {"id": "123456", "name": "En annen hytte"}
]
```

Legg også hytta til som avkrysningsboks i `.github/workflows/report.yml` (kopier en eksisterende `c<ID>`-blokk).

## Lågøya

Hyttene på [Lågøya](https://www.lagoya.no/) overvåkes av en egen workflow, **Lågøya Cabin Monitor** (`lagoya.py`). Den kjører også hvert 30. minutt, bruker de samme secrets og varsler om de samme nettene (helger og netter før helligdager). Tilstanden lagres i `lagoya_state.json`.

lagoya.no har ikke noe åpent API. Skriptet henter ledigheten på samme måte som kalenderen på hyttesiden: via Next.js-handlingen `getCabinAvailability`, med stengte perioder fra `/api/blokkeringer`. ID-en til handlingen endres når siden publiseres på nytt, så den hentes fra sidens JavaScript ved hver kjøring. Hvis siden bygges om, kan skriptet slutte å virke. Da feiler workflowen med en tydelig melding.

Legg til eller fjern hytter i `lagoya_cabins.json`. Slug-en står i URL-en, f.eks. `https://www.lagoya.no/hytte/dompa` → `dompa`.

Test e-post: **Actions → Lågøya Cabin Monitor → Run workflow** med «Send kun en test-e-post» avkrysset.

## Oppsett

1. Repoet bør være **offentlig**. Da er GitHub Actions-minutter gratis. Ingen hemmeligheter ligger i koden.
2. Lag et Gmail-app-passord (krever totrinnsbekreftelse): <https://myaccount.google.com/apppasswords>
3. Legg til secrets under **Settings → Secrets and variables → Actions**:

| Secret | Verdi |
|---|---|
| `SMTP_HOST` | `smtp.gmail.com` |
| `SMTP_PORT` | `587` |
| `SMTP_USER` | din Gmail-adresse |
| `SMTP_PASS` | app-passordet |
| `EMAIL_FROM` | din Gmail-adresse |
| `EMAIL_TO` | adressen varslene skal til |

Eller fra terminalen: `gh secret set SMTP_PASS` (og tilsvarende for de andre).

4. Test: **Actions → DNT Cabin Monitor → Run workflow** med «Send kun en test-e-post» avkrysset.

## Kjøre lokalt

```bash
python3 monitor.py                     # sjekk uten e-post (hvis SMTP-variabler ikke er satt)
TEST_EMAIL=true SMTP_HOST=smtp.gmail.com SMTP_PORT=587 \
  SMTP_USER=deg@gmail.com SMTP_PASS=... EMAIL_TO=deg@gmail.com python3 monitor.py
```

På macOS med Python fra python.org kan du få `CERTIFICATE_VERIFY_FAILED`. Kjør da `export SSL_CERT_FILE=/etc/ssl/cert.pem` først, eller «Install Certificates.command».

## Merk

- GitHub kan forsinke planlagte kjøringer, og deaktiverer dem i repoer uten aktivitet på 60 dager. Commits av `state.json` teller ikke alltid, så sjekk Actions-fanen av og til.
- API-et er ikke offisielt dokumentert og kan endres uten varsel.
