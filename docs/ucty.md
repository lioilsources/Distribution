# Technické účty a klíče

Jediný přehled servisních účtů, API klíčů a toho, co který smí. Než založíš nový klíč,
podívej se sem: většinou už existuje. ID, e-maily ani názvy položek v Bitwardenu sem
nepatří (veřejné repo). Hodnoty jsou v Bitwardenu a v `.env` (vzor `.env.example`).

Stav ověřen 2026-12-14 v App Store Connect a Play Console.

## App Store Connect API (Team Keys)

Roli klíče **nejde změnit**. Když role nestačí, nepomůže ji „zvýšit“: použij klíč
s vyšší rolí z tabulky, nebo založ nový a starý odvolej. Soubor `.p8` jde stáhnout jen
jednou, leží v `Apple/_Keys/AuthKey_<KeyID>[_<účel>].p8` (gitignore).

| Klíč (jméno v ASC) | Role | K čemu | Kde se používá |
|---|---|---|---|
| `CI` | Developer | upload buildů do TestFlightu, čtení | GitHub secrets všech appek (`setup-gh-secrets.sh`) |
| `ASO App Manager` | App Manager | zápis metadat: in-app produkty, ceny, texty v obchodě, App ID a profily | lokální skripty (ASO, `asc-provision.py`, produkty appek) |
| `Store Metrics` | Finance | prodeje a reporty | metriky obchodů |
| `promoclown-reviews` | Customer Support | čtení a odpovědi na recenze | PromoClown |
| `LiveOps Analytics Admin` | Admin | nic, nikdy nepoužitý ani nestažený | k odvolání |

Co která role smí (zkušenost z CI, ne celý výčet Applu):

| Akce přes API | Developer | App Manager | Admin |
|---|---|---|---|
| upload buildu, TestFlight skupiny | ano | ano | ano |
| GET appek, produktů, profilů | ano | ano | ano |
| založit in-app produkt | ano | ano | ano |
| texty, cena a dostupnost in-app produktu | **ne (403)** | ano | ano |
| `POST bundleIds`, `POST profiles` | **ne (403)** | ano* | ano |
| záznam nové appky (My Apps → New App) | API neumí | API neumí | API neumí |

\* App Manager potřebuje i přístup k Certificates, Identifiers & Profiles. Když `POST`
pořád vrací 403, chybí ten.

Pravidla:
- CI klíč zůstává Developer: je v secrets desítek rep, únik má malý dosah.
- Zápis metadat jde přes klíč `ASO App Manager`. Nový „zapisovací“ klíč se nezakládá.
- Workflow, který zapisuje metadata (např. produkty), potřebuje secrets s klíčem App Manager,
  ne `APP_STORE_CONNECT_API_*` z CI klíče. Jinak 403 na lokalizaci, ceně nebo dostupnosti.
- Issuer ID je jedno pro celý tým, čte se z Bitwardenu nebo z `.env` (`ASC_ISSUER_ID`).

## Google

| Účet | Projekt | K čemu | Kde leží |
|---|---|---|---|
| `firebase-adminsdk-…` | Firebase projekt App Distribution | rozesílání Android buildů skupině `alfa` | `Android/_GoogleConsole/Firebase/`, secret `FIREBASE_SERVICE_ACCOUNT_KEY` |
| `google-play-publisher@…` | tentýž projekt | Play Console API: vydání, in-app produkty | `Android/_GoogleConsole/GooglePlay/` |
| `promoclown-reviews@…` | PromoClown | recenze v Play | `Android/_GoogleConsole/PromoClown/` |
| `play-upload@…` | projekt Kirian | nahrávání buildů Kirianu do Play (pozvaný ve firemním účtu) | jen v secrets Kirianu |

- Play účet je pozvaný v **obou** vývojářských účtech (osobním i firemním, přes který se
  vydává) a v osobním je administrátor. Hláška API „Package not found“ proto znamená, že
  appka v Play Console **ještě není založená**, ne že chybí právo. Appku (Vytvořit aplikaci)
  zakládá Olin, API to neumí.
- Práva ve **firemním** účtu jsou **po appkách**, ne na úrovni účtu (stav 2026-12-17: všechna
  oprávnění účtu jsou vypnutá). Nová appka proto práva nedědí: v Uživatelé a oprávnění →
  Play účet → Oprávnění aplikací → Přidat aplikaci je potřeba přidat i ji. Vzor je Běhánek
  (12 práv): čtení appky a kvality, úpravy konceptů, finanční údaje, objednávky, vydávání
  v produkci i testech, testovací kanály, přítomnost v Obchodě (záznamy, ceny, produkty),
  recenze, deklarace zásad a přímé odkazy. Bez toho API vrací 403 „The caller does not have
  permission“ (třeba `convertRegionPrices` nebo commit editu), i když čtení projde.
  Nová práva se v API projeví do pár minut.
- Play účet nemá právo na Firebase App Distribution (HTTP 403). Do `FIREBASE_SERVICE_ACCOUNT_KEY`
  patří jen `firebase-adminsdk-…`; `setup-gh-secrets.sh` na záměnu upozorní.
- In-app produkty v Play jdou založit až po nastavení platebního profilu (merchant) v Play Console
  a s právy k appce (výše).

## Kdy co

| Potřebuju | Použij |
|---|---|
| vydat build (iOS) | CI klíč přes secrets appky, nic nezakládat |
| založit App ID a profil | `asc-provision.py` s klíčem `ASO App Manager` |
| in-app produkty, texty obchodu | klíč `ASO App Manager` |
| Android build testerům | Firebase účet |
| vydání nebo produkty v Play | Play účet |

Když něco vrátí 403, nejdřív zkontroluj tuhle tabulku, teprve pak zakládej nový klíč.
