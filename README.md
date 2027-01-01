# Distribution

Centralizované CI/CD assets pro všechny Flutter projekty.  
Secrets se nastavují skriptem — jednou za app, pak se vše tahá z Bitwardenu nebo odsud.

---

## distctl (jeden nástroj místo Chromu)

`bin/distctl`, Python 3 bez závislostí. Registr appek je `apps.json` (jediný zdroj; neznámé hodnoty
jsou `null`, nic se nedomýšlí). Sessions pouštějí všechno kromě `bootstrap-machine`.

```
bin/distctl registry list | show <appka> | check
bin/distctl doctor <appka> [--path P] | --all  # jen čte; exit 1 při chybě
bin/distctl new <appka> --name N --repo lioilsources/X --path <checkout> [--dir D] [--profile kids|game|app] [--iap] [--backend KEY…] [--dry-run]
bin/distctl provision <appka> [--apply]   # App ID, profil, TestFlight Alfa, Firebase (p2), keystore
bin/distctl secrets sync <appka> [--apply] # bez --apply jen názvy secrets, co je k dispozici
bin/distctl release <appka> --tag vX.Y.Z[-alpha.N] [--store] [--apply]
bin/distctl store pull|push <appka> [--apply]  # texty ze store/listing/<jazyk>.json
bin/distctl iap plan|sync <appka> [--apply]    # store/products.json → produkty a ceny z úrovní
bin/distctl forms <appka> [--path P]      # odpovědi podle profilu a store/forms.json data_collected
bin/distctl checklist <appka>             # ruční kroky v obchodech s hodnotami z registru
bin/distctl beta group|review <appka> [--path P] [--apply]  # TestFlight externí skupina, odeslání do Beta App Review
```

Bez `--apply` vše jen vypíše plán (požadavky na API, příkazy). Podpříkazy nad rámec
registru a doctoru jsou v `dctl/`.

- Ceny se v `store/products.json` nepíšou: `pack` 0,99, `bundle` 1,99 (víc než 2 balíčky),
  `all` 4,99 se stupni `_s1`–`_s4`, `pass` 49,99. Explicitní cena je chyba.
- `secrets sync --apply` volá `scripts/setup-gh-secrets.sh`; hodnoty nikdy nevypisuje.
- `doctor` čte repo appky z `--path`, jinak pod `DEV_ROOT` (výchozí: nadřazená složka Distribution).
  Kontroluje workflowy (volající `release.yml` na golden `@v1`, nebo kopie `release-{ios,android}.yml`),
  zástupné hodnoty ze šablony, Android `applicationId` a iOS bundle id proti registru, privacy/support,
  zástupné texty v `store/listing`, ikonu, alfa, track a ceny. Názvy secrets (`gh secret list`, jen
  názvy) kontroluje vždy; vypnutí `DISTCTL_ALLOW_SECRET_LIST=0`.
- `new` doplní hodnoty do šablony, vytvoří `docs/{index,privacy,support}.html` (nepřepisuje) a
  `store/forms.json` s `iap` z registru. `store/products.json` je prázdný; balíčky se píšou až s `--iap`.
- `forms`: `store/forms.json` → `data_collected` je seznam typů dat, která appka posílá ze zařízení
  (`photos`, `face`, `user_content`, `email`, `location`, `audio`, …), `[]` = nic. Dokud je `null`,
  `forms` o sběru dat nic netvrdí a končí kódem 1.
- `secrets sync` hlásí chybějící lokální zdroje a čím se doplní; `--apply` s chybějícím zdrojem odmítne.
  Nic se nekopíruje z jiného stroje.
- Build-time hodnoty (`--dart-define`) dává appka do repo proměnné `DART_DEFINES`
  (`KEY=hodnota KEY2=hodnota`); volající `release.yml` ji předá golden workflowům.
- `release`: suchý běh dělá tutéž kontrolu jako `--apply` (doctor, secrets v GitHubu nebo aspoň
  lokální zdroje, pubspec); s chybou končí 1 a `--apply` odmítne. Záznam appky v ASC a Firebase appku
  zatím neověřuje (TODO: suchý běh `provision` čte API). Tag `-alpha.N`/`-beta.N` pustí session sama (testeři). Čistý `vX.Y.Z` a `--store`
  chtějí Olinovo „vydej do obchodu“ v chatu, předané jako `DISTCTL_OWNER_SAID="vydej do obchodu"`.
- `--apply` u `provision`, `store`, `iap sync` čte klíče z disku (ASC přes `DISTCTL_ASC_KEY_ID`,
  `DISTCTL_ASC_ISSUER`; Play přes `DISTCTL_PLAY_SA`; Firebase projekt přes
  `DISTCTL_FIREBASE_P2`). Hodnoty patří do `Apple/_Keys/distctl.env`, do repa ne.
- Šablona repa appky: `templates/app/` (`store/listing`, `store/products.json`, `store/forms.json`,
  volající workflow `release.yml`).
- Volatelné workflowy: `.github/workflows/release-{ios,android}.yml` generuje
  `scripts/gen-reusable.py` ze zlatých kopií ve `workflows/`; CI hlídá, že sedí. Appka je volá
  přes `@v1`: tag `v1` založí Olin, až to ověří na jedné appce.
- `beta group`: externí skupina TestFlightu pro lidi mimo náš tým (piloti), bez veřejného odkazu a bez
  testerů. Není to vydání do obchodu.
- `beta review`: pošle poslední build do Beta App Review a přiřadí ho ke skupině. Bez `--apply` jen čte
  a vypíše, co chybí (exit 1). S `--apply` běží v terminálu vlastníka: zeptá se na přihlášení demo účtu
  (heslo bez echa), ukáže souhrn bez tajemství a zapisuje až po odpovědi `ano`. Kontakt pro recenzi
  (jméno, telefon) čte z privátních poznámek vlastníka (řádek „Kontakt pro App Review a Beta App
  Review“, jinak `DISTCTL_CONTACT_FILE`); když tam není, zeptá se, na telefon bez echa. E-mail je vždy
  `business@olin.now`. Telefon ani přihlášení se neukládají, nevypisují a do repa nepatří.
  Texty bere z `store/beta.json` v repu appky (v `dir` appky, jinak v kořeni):

  ```json
  {
    "group": "Pilot",
    "sign_in_required": true,
    "review_notes": "How the reviewer signs in and what the demo account contains. No credentials.",
    "description": {"en": "What the app does, for testers.", "cs": "Co appka dělá."},
    "what_to_test": {"en": "What to try in this build.", "cs": "Co v tomhle buildu vyzkoušet."}
  }
  ```

  `description` (Beta App Description) a `what_to_test` (What to Test) jsou jazyk → text, `en` povinně,
  nejvýš 4000 znaků. `review_notes` (Review Notes) je jeden text, povinný při `sign_in_required`.
  `group` a `sign_in_required` jsou volitelné (výchozí `Pilot`, `false`). Jiné pole ani telefonní číslo
  soubor mít nesmí.
- `bootstrap-machine`: stáhne z Bitwardenu všechny přílohy `AuthKey_*.p8` do `Apple/_Keys/`
  (chmod 600, existující nepřepisuje bez `--force`). Položku hledá podle názvů příloh, takže její
  jméno v repu není. Spouští Olin, jednou na stroj:
  `export BW_SESSION=$(bw unlock --raw) && bin/distctl bootstrap-machine --apply`.
  Zatím jen klíče ASC; `distctl.env`, Play service account a p12 doplní další krok.
- Zatím chybí: `submit`.

---

## Adresářová struktura

```
Distribution/
├── Android/
│   └── <AppName>/
│       └── upload-keystore.jks      ← podpisový keystore pro Google Play
├── Apple/
│   ├── _Keys/
│   │   └── AuthKey_<KeyID>.p8       ← sdílený App Store Connect API klíč
│   └── <AppName>/
│       └── *.mobileprovision        ← App Store Distribution profil pro danou appku
└── scripts/
    ├── setup-gh-secrets.sh          ← nastaví GitHub Actions secrets
    └── setup-m2-runner.sh           ← self-hosted iOS runner na M2 pro jedno repo
```

---

## Co je sdílené (jednou za developer account)

Už nastaveno, není potřeba řešit pro každou appku.

| Co | Kde |
|----|-----|
| iOS Distribution Certificate (`.p12`, base64) | Bitwarden (sdílená poznámka) |
| Heslo k certifikátu | Bitwarden |
| Keychain password | Bitwarden |
| Apple Team ID | Bitwarden |
| App Store Connect API Issuer ID | Bitwarden |
| App Store Connect API Key ID | Bitwarden |
| App Store Connect API Private Key | `Apple/_Keys/AuthKey_<KeyID>.p8` |

Názvy Bitwarden položek čte `scripts/setup-gh-secrets.sh`; do dokumentace se nepíšou.

Všechny technické účty a API klíče, jejich role a kdy který použít: [`docs/ucty.md`](docs/ucty.md).

---

## Checklist pro novou appku

### iOS

1. **Vytvoř App ID** na [developer.apple.com](https://developer.apple.com)  
   → Identifiers → `+` → App IDs → zadej bundle ID (např. `com.ol1n.mojeapp`)

2. **Vytvoř App Store Distribution provisioning profile**  
   → Profiles → `+` → Distribution → App Store → vyber App ID → stáhni

3. **Ulož profil sem:**
   ```
   Apple/<AppName>/<cokoliv>.mobileprovision
   ```

4. **Vytvoř appku v App Store Connect**  
   → [appstoreconnect.apple.com](https://appstoreconnect.apple.com) → My Apps → `+`  
   (nutné aby TestFlight upload prošel)

### Android

Nic nepřipravuješ — skript vygeneruje keystore automaticky, uloží ho do:
```
Android/<AppName>/upload-keystore.jks
```
a zároveň vytvoří Bitwarden položku `<AppName> Android Signing` s těmito poli:

| Pole BW | Obsah |
|---------|-------|
| `ANDROID_KEY_ALIAS` | `upload` |
| `ANDROID_KEYSTORE_PASSWORD` | vygenerované heslo |
| `ANDROID_KEY_PASSWORD` | shodné s heslem |
| `ANDROID_KEYSTORE_BASE64` | base64 keystore souboru |

> **Důležité:** Keystore **nikdy nesmaž** — Google Play ho vyžaduje pro všechny budoucí updaty.

---

## Spuštění skriptu

### Prerekvizity

```bash
# BW_SESSION musí být exportovaný (ne jen nastavený)
export BW_SESSION=$(bw unlock --raw)
```

Bez `export` script proměnnou nevidí a zeptá se na heslo znovu.

### Spuštění

```bash
cd $DEV_ROOT/Distribution
./scripts/setup-gh-secrets.sh --repo <owner/repo> --app <AppName>
```

`--app` použij pokud se název složky liší od názvu repozitáře.

### Příklady

```bash
# Kiran (složky se jmenují Kirian)
./scripts/setup-gh-secrets.sh --repo lioilsources/Kiran --app Kirian

# MirrorBooth (název složky = název repo)
./scripts/setup-gh-secrets.sh --repo lioilsources/MirrorBooth
```

### Nastavené GitHub secrets

Po spuštění skript nastaví těchto 12 secrets:

| Secret | Zdroj |
|--------|-------|
| `IOS_P12_BASE64` | Bitwarden |
| `IOS_P12_PASSWORD` | Bitwarden |
| `IOS_KEYCHAIN_PASSWORD` | Bitwarden |
| `IOS_TEAM_ID` | Bitwarden |
| `APPSTORE_ISSUER_ID` | Bitwarden |
| `APPSTORE_API_KEY_ID` | Bitwarden |
| `APPSTORE_API_PRIVATE_KEY` | `Apple/_Keys/AuthKey_<KeyID>.p8` |
| `IOS_PROVISION_PROFILE_BASE64` | `Apple/<AppName>/*.mobileprovision` |
| `ANDROID_KEYSTORE_BASE64` | `Android/<AppName>/upload-keystore.jks` |
| `ANDROID_KEYSTORE_PASSWORD` | Bitwarden → `<AppName> Android Signing` |
| `ANDROID_KEY_ALIAS` | `upload` (default) |
| `ANDROID_KEY_PASSWORD` | shodné s `ANDROID_KEYSTORE_PASSWORD` |

---

## HOW-TO: Nová appka (checklist)

Pořadí kroků je důležité — provisioning profile musí existovat **před** spuštěním `setup-gh-secrets.sh`.

### Krok 1 — Apple Developer Portal (manuálně)

- [ ] **App ID**: [developer.apple.com](https://developer.apple.com) → Certificates, IDs & Profiles → Identifiers → `+` → App IDs → zadej bundle ID (např. `com.ol1n.mojeapp`)
- [ ] **Provisioning profile**: Profiles → `+` → Distribution → App Store → vyber App ID → stáhni
- [ ] **Ulož sem**: `Apple/<AppName>/<cokoliv>.mobileprovision`

### Krok 2 — App Store Connect (manuálně)

- [ ] [appstoreconnect.apple.com](https://appstoreconnect.apple.com) → My Apps → `+` → New App
- [ ] Platform: **iOS** (zaškrtnout! appka založená jen pro macOS upload z CI nenajde), Bundle ID z dropdownu (musí existovat z kroku 1), SKU: např. `ol1nmojeapp`
- [ ] Ikona: App Information → App Icon (1024×1024 px, bez alfa kanálu, PNG)
- [ ] Ověř: `setup-gh-secrets.sh` na konci ASC sekce spustí `scripts/asc-check.py`. Musí vypsat
      „klíč funguje, appka … existuje pro IOS“; jinak TestFlight upload v CI selže až po buildu
      hláškou `Cannot determine the Apple ID from Bundle ID`. Bundle ID rozlišuje velikost písmen,
      výchozí `com.ol1n.<AppName>` nemusí sedět → předej `--bundle-id`.

### Krok 3 — Google Play Console (manuálně)

- [ ] [play.google.com/console](https://play.google.com/console) → Create app → vyplň základní info
- [ ] Lokálně sestav release AAB: `flutter build appbundle --release` (v adresáři appky)
- [ ] Nahraj AAB manuálně: Internal Testing → Create release  
  _(Google Play vyžaduje první upload manuálně, teprve pak funguje API/CI)_

### Krok 4 — Firebase App Distribution (pro internal testing)

- [ ] [console.firebase.google.com](https://console.firebase.google.com) → přidej Android app (package name = bundle ID)
- [ ] Stáhni `google-services.json` → ulož do `<AppDir>/android/app/google-services.json`
- [ ] Project Settings → Service Accounts → vygeneruj klíč JSON → nastav GitHub secret `FIREBASE_SERVICE_ACCOUNT_KEY`
- [ ] Project Settings → Your apps → App ID (tvar `1:xxx:android:xxx`) → nastav GitHub secret `FIREBASE_ANDROID_APP_ID`

```bash
gh secret set FIREBASE_ANDROID_APP_ID --repo lioilsources/<AppName> --body "1:xxx:android:xxx"
gh secret set FIREBASE_SERVICE_ACCOUNT_KEY --repo lioilsources/<AppName> < service-account.json
```

### Krok 5 — Align CI/CD workflows (skripty)

```bash
cd $DEV_ROOT/Distribution

# ci.yml i release workflows z golden workflows/ — app-dir je "." pokud appka není v subdirectory
./scripts/align-project.sh \
  --target $DEV_ROOT/<AppName> \
  --app-dir <app-dir> \
  --app-name <AppName> \
  --bundle-id com.ol1n.<bundleid> \
  --repo lioilsources/<AppName>
```

### Krok 6 — GitHub secrets (skript)

```bash
export BW_SESSION=$(bw unlock --raw)
./scripts/setup-gh-secrets.sh --repo lioilsources/<AppName> --app <AppName>
```

> Pokud se název složky v Distribution liší od názvu repozitáře, použij `--app <FolderName>`.

Vygenerovaný keystore zůstává jen lokálně v `Android/<AppName>/` (gitignore) a v Bitwardenu. Necommituje se.

> ⚠️ **Keystore nikdy nesmaž** — Google Play ho vyžaduje pro všechny budoucí updates.

### Volitelně — iOS build na M2 (self-hosted)

Golden `release-ios.yml` bere runner z proměnné repa `IOS_RUNNER` (výchozí GitHub
`xcode-27`). Appka se přepne na M2 dvěma příkazy z MacBooku:

```bash
./scripts/setup-m2-runner.sh --repo lioilsources/<AppName>   # idempotentní, --dry-run = jen stav
gh variable set IOS_RUNNER --repo lioilsources/<AppName> --body '["self-hosted","m2-ios"]'
```

Skript na M2 založí samostatnou instanci runneru `m2-ios-<AppName>` (osobní účet = runner
per repo) jako launchd službu. Jiné Xcode pro jednu appku: `gh variable set IOS_DEVELOPER_DIR`.
Stejná proměnná přepne i `release-macos.yml` (výchozí `macos-15`; jen pro macOS platí
`MACOS_RUNNER`, má přednost); zkušební build bez vydání:
`gh workflow run release-macos.yml`. Pasti a úklid: `docs/ci-pasti.md`.

### Krok 7 — Test release

```bash
git -C $DEV_ROOT/<AppName> tag v0.1.0-alpha
git -C $DEV_ROOT/<AppName> push origin v0.1.0-alpha
# Sleduj průběh: github.com/lioilsources/<AppName>/actions
```

---

## Přehled všech appek

| App | `--app-dir` | `--app` | `--bundle-id` |
|-----|-------------|---------|----------------|
| Kiran | `tyrian_mobile` | `Kirian` | `com.ol1n.kiran` |
| MirrorBooth | `mirrorbooth` | `MirrorBooth` | `com.ol1n.mirrorbooth` |
| PoetryStream | `poetry_stream` | `PoetryStream` | `com.ol1n.poetrystream` |
| DuolingoCards | `.` | `DuolingoCards` | `com.ol1n.duolingoCards` |
| SwypeKids | `.` | `SwypeKids` | `com.ol1n.swypeKids` |
| Puff | `.` | `Puff` | `com.ol1n.puff` |
