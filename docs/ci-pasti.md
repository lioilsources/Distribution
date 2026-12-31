# CI/CD pasti: podepisování, Android, secrets

Přesunuto z `CLAUDE.md`. Platí pro golden šablony ve `workflows/` a skripty ve `scripts/`.
Hodnoty ID (Team ID, Issuer ID, Key ID) sem nepatří; jsou v Bitwardenu a v `.env`
(vzor `.env.example`).

## iOS podepisování (Xcode 26 / macos-26)

### 1. PROVISIONING_PROFILE_SPECIFIER musí obsahovat UUID, ne jméno

Na runneru `macos-26` (Xcode 26) **nefunguje lookup profilu podle jména**: Xcode profil nenajde,
i když je nainstalovaný v `~/Library/MobileDevice/Provisioning Profiles/`.
**Řešení:** injektovat UUID přímo do `project.pbxproj`.

### 2. `flutter build ios --no-codesign` může odstranit uvozovky z pbxproj

Xcode 26 normalizuje pbxproj a mění `"CI_PROFILE_NAME"` (s uvozovkami) na `CI_PROFILE_NAME` (bez).
Proto musí sed injection pokrýt **obě varianty**:

```bash
sed -i '' \
  -e "s/\"CI_PROFILE_NAME\"/\"$PROFILE_UUID\"/g" \
  -e "s/CI_PROFILE_NAME/\"$PROFILE_UUID\"/g" \
  ios/Runner.xcodeproj/project.pbxproj
```

### 3. DEVELOPMENT_TEAM čerpat z profilu, ne ze secretu

Secret `IOS_TEAM_ID` může být prázdný nebo špatný. Místo toho extrahovat přímo z mobileprovision:

```bash
TEAM_ID=$(echo "$DECODED" | plutil -extract TeamIdentifier.0 raw -)
echo "PROFILE_TEAM_ID=$TEAM_ID" >> $GITHUB_ENV
```

Pak v archive kroku: `DEVELOPMENT_TEAM=$PROFILE_TEAM_ID` (env proměnná z předchozího kroku).

### 4. CODE_SIGN_IDENTITY NESMÍ být na příkazové řádce xcodebuild archive

Přidání `CODE_SIGN_IDENTITY="Apple Distribution"` jako build setting na příkazové řádce
rozbije SPM (Swift Package Manager) pluginy: ty mají Automatic signing a konflikují
s explicitní distribuční identitou.

**Správně:** `CODE_SIGN_IDENTITY = "Apple Distribution"` musí být v `project.pbxproj`
v Release konfiguraci cíle Runner, a nikde jinde se to nenastavuje.

### 5. project.pbxproj Release konfigurace: povinné hodnoty

```
CODE_SIGN_IDENTITY = "Apple Distribution";
CODE_SIGN_STYLE = Manual;
DEVELOPMENT_TEAM = <TeamID>;
PROVISIONING_PROFILE_SPECIFIER = "CI_PROFILE_NAME";
```

`CI_PROFILE_NAME` je placeholder, který CI nahradí UUID profilu.
Pokud chybí `CODE_SIGN_IDENTITY`, Xcode 26 sáhne po Development certifikátu a build selže.

> Pozn.: `SKILL.md` (Krok 4) popisuje jiný přístup (automatic signing v projektu, archive
> s `CODE_SIGNING_ALLOWED=NO`, podpis až při exportu) a ten starý označuje za opuštěný.
> Golden `workflows/release-ios.yml` a `scripts/align-project.sh` ale dnes používají
> přístup popsaný výše (placeholder + sed na UUID).

## Self-hosted iOS runner (M2)

Hostovaný `xcode-27` umí čekat na přidělení runneru déle, než vydrží zrušení jobu. Golden
`release-ios.yml` proto bere runner z proměnné repa:

```yaml
runs-on: ${{ fromJSON(vars.IOS_RUNNER || '"xcode-27"') }}
```

Bez proměnné nic nemění. `IOS_RUNNER='["self-hosted","m2-ios"]'` pošle job na M2.
`release-macos.yml` se řídí stejnou proměnnou (`MACOS_RUNNER` má přednost, výchozí `macos-15`).

**Registrace.** `scripts/setup-m2-runner.sh --repo lioilsources/<App>` (z MacBooku). Osobní
účet nemá org runnery, každá appka má vlastní instanci
`/Volumes/Unity_Storage/actions-runners/<App>` (jméno `m2-ios-<App>`, labely
`self-hosted,macOS,ARM64,m2-ios`, launchd služba přes `svc.sh`). Binárky se kopírují ze
stávající instalace Doodlebugs téže verze; ta i její služba `m2-unity` zůstávají netknuté.
Registrační token jde jen přes ssh stdin do `ACTIONS_RUNNER_INPUT_TOKEN`. Opakované spuštění
jen ověří a nastartuje službu.

**Flutter cache nové instance.** Každá instance má vlastní `_work/_tool/flutter`. První
běh `subosito/flutter-action` stahuje celé SDK (2 GB) přes domácí linku: u Avataru
(25. 12. 2026) 46 min stahování a rozbalování pak nestihlo limit jobu. Před prvním releasem
naklonuj stejnou verzi z jiné instance (APFS klon, okamžitě):
`cp -cR <root>/<Jiná>/_work/_tool/flutter/stable-<ver>-arm64 <root>/<App>/_work/_tool/flutter/`.
Verzi určuje `flutter-version` v golden `release-ios.yml`.

**Xcode přes DEVELOPER_DIR, ne `xcode-select -s`.** Skript zapíše do `.env` runneru
`DEVELOPER_DIR` = aktuální `xcode-select -p` na M2 (cesta v repu není, veřejná repa ji
nesmí obsahovat). Krok „Self-hosted environment“ ji přebije proměnnou repa
`IOS_DEVELOPER_DIR`. Týž krok přesměruje `PUB_CACHE` a `GOPATH` do `_work/_cache` instance,
aby `flutter pub get`, `dart pub global activate` a `go install` nepsaly do `~/.pub-cache`
a `~/go` majitele Macu. Postup na Xcode 27: nainstalovat vedle (např. `Xcode-27.app`), pak
po jedné appce `gh variable set IOS_DEVELOPER_DIR --repo … --body <cesta>/Contents/Developer`.
Unity runner Doodlebugs se tím nemění.

**iOS 27 SDK.** Na M2 je dnes Xcode 26.2 (iOS 26.2 SDK). Krok „Check toolchain“ to
hlásí jako varování; od **dubna 2027** App Store Connect starší SDK odmítne (ITMS-90725).
Do té doby buď Xcode 27 na M2, nebo `gh variable delete IOS_RUNNER` (zpět na hostovaný).

**Úklid na sdíleném Macu** (krok „Clean up signing“, `if: always()`):
- Dočasný keychain v `$RUNNER_TEMP` se do seznamu keychainů **přidá na začátek** (login
  keychain zůstane) a na konci se ze seznamu odebere jen on a smaže se. Původní
  `security list-keychain -s $KEYCHAIN_PATH` seznam přepisoval: na vlastním Macu by
  zmizel login keychain.
- Profil v `~/Library/MobileDevice/Provisioning Profiles` se smaže jen tehdy, když ho
  nainstaloval tento job (`PROFILE_PREINSTALLED`).
- ASC klíč je v `$RUNNER_TEMP/private_keys` (`API_PRIVATE_KEYS_DIR` pro altool), ne
  v `~/.appstoreconnect`: tam má majitel Macu vlastní klíče a dřívější
  `rm ~/.appstoreconnect/private_keys/AuthKey_*.p8` by je smazal.
- Žádné `sudo`. Flutter podle pinu (`subosito/flutter-action` do tool cache instance),
  CocoaPods z Homebrew (krok „Check toolchain“ ověří `pod`).

**Cache na externím svazku visí.** Uživatelské `~/.npmrc`, go env a `pip.conf` na M2 míří cache
na externí disk; služba runneru na něm visí bez chyby (GTT: `setup-go` 85 min, `npm ci` 80 min,
pak timeout). Krok „Self-hosted environment“ proto nastaví `GOCACHE`, `GOENV=off`,
`GOTOOLCHAIN=local`, `npm_config_cache` a `PIP_CACHE_DIR` do `_work/_cache`. Cache akcí
(`setup-go`, `setup-node`, `flutter-action`) zapínej jen pro `runner.environment == 'github-hosted'`.

**Souběh.** Každá instance bere jeden job; víc appek najednou = víc Xcode buildů na 16 GB
RAM vedle Unity runneru. Pomalé, ne chybné; při OOM pusť release po jednom. `pod install
--repo-update` sdílí `~/.cocoapods` všech instancí.

`scripts/set-ios-runner.sh` mění jen řádky `runs-on: macos-*`; řádek s `vars.IOS_RUNNER`
nechá být.

## Android

### Race condition při souběžném iOS + Android CI

Když iOS a Android workflow běží současně pro stejný tag, oba se pokoušejí vytvořit
GitHub Release. Druhý neuspěje s chybou `already_exists` a zablokuje Firebase upload.

**Fix:** `continue-on-error: true` na kroku "Upload to GitHub Release" (v golden
`workflows/release-android.yml` už je):

```yaml
- name: Upload to GitHub Release
  if: startsWith(github.ref, 'refs/tags/')
  continue-on-error: true
  uses: softprops/action-gh-release@v2
```

## Secrets

### Issuer ID

Bitwarden položka s ASC Issuer ID bývala prázdná. `setup-gh-secrets.sh` proto hodnotu
validuje jako UUID a při neplatné použije zabudovaný fallback (a vypíše varování, ať se
položka v Bitwardenu opraví). Ruční `gh secret set` už pro novou appku netřeba.

Když je přesto potřeba nastavit ručně (hodnota je v `.env` jako `ASC_ISSUER_ID`):

```bash
gh secret set APP_STORE_CONNECT_API_ISSUER_ID \
  --repo lioilsources/<AppName> \
  --body "$ASC_ISSUER_ID"
```

### Jak ověřit správnost secretu

Přidej do TestFlight kroku před `xcrun altool`:
```bash
echo "Key ID length: ${#CLEAN_KEY_ID}, Issuer ID length: ${#CLEAN_ISSUER}"
```
Issuer ID musí mít délku **36** (UUID s pomlčkami). Pokud je jiná, secret je špatný.

### Pojmenování secretů

Golden `release-ios.yml` čte `APP_STORE_CONNECT_API_ISSUER_ID`, `APP_STORE_CONNECT_API_KEY_ID`
a `APP_STORE_CONNECT_API_KEY_BASE64`. `setup-gh-secrets.sh` nastavuje tyto i starší názvy
(`APPSTORE_ISSUER_ID`, `APPSTORE_API_KEY_ID`, `APPSTORE_API_PRIVATE_KEY`) kvůli zpětné kompatibilitě.

## Časté chyby a jejich příznaky

| Příznak | Příčina | Fix |
|---------|---------|-----|
| `No profile for team matching 'XYZ' found` | Xcode 26 nenajde profil podle jména | Inject UUID místo jména |
| `project 'Runner' is damaged - parse error` | flutter build smaže uvozovky → sed vyrobil nevalidní pbxproj | Dvě sed expresky (quoted + unquoted) |
| `X has conflicting provisioning settings` | `CODE_SIGN_IDENTITY` na cmd line aplikuje na SPM targety | Odstranit z xcodebuild cmd, ponechat jen v pbxproj |
| `No signing certificate iOS Distribution found` | Špatný `DEVELOPMENT_TEAM` nebo chybí `CODE_SIGN_IDENTITY` v Release config | Čerpat TEAM_ID z profilu; přidat `CODE_SIGN_IDENTITY` do pbxproj |
| `does not match the selected team` | `IOS_TEAM_ID` secret je prázdný nebo špatný | Čerpat TEAM_ID z mobileprovision přímo |
| `Expected --api-issuer argument to have a value` | Issuer secret chybí nebo je garbage | Pustit znovu `setup-gh-secrets.sh`, případně ručně (viz Secrets) |
| `Cannot determine the Apple ID from Bundle ID 'X'` | Appka s bundle ID X v ASC není (jiný tým, velikost písmen), **je založená jen pro jinou platformu** (Papanek: jen macOS), nebo `APP_STORE_CONNECT_API_*` secrets k sobě nepatří | `scripts/asc-check.py` (spouští ho i `setup-gh-secrets.sh`): exit 3 = založit appku, exit 4 = Add Platform → iOS, exit 2 = opravit secrets |
| Firebase upload přeskočen (skipped) | GitHub Release krok selhal s `already_exists` | `continue-on-error: true` na Release kroku |
| iOS job čeká `Waiting for a runner to pick up this job` a zruší se | Hostovaný `xcode-27` nemá volný runner | `setup-m2-runner.sh` + `IOS_RUNNER` (viz Self-hosted) |
| První release na nové M2 instanci: „Set up Flutter“ stahuje 2 GB a po 90 min se zruší | Instance má prázdnou `_work/_tool/flutter`, domácí linka dá ~0,8 MB/s | Před prvním během naklonovat SDK z jiné instance (viz Self-hosted, Flutter cache) |
| `No DEVELOPER_DIR on this runner` / `No Xcode at …` | Runner bez `DEVELOPER_DIR` v `.env` nebo špatná `IOS_DEVELOPER_DIR` | Znovu `setup-m2-runner.sh`, opravit proměnnou |
| `Run Release iOS has already completed` | `gh run watch` zachytil starý run | Zkontrolovat ID nového runu: `gh run list --limit 3` |

## Pasti obchodů a fastlane (hlásí sessions, plán DevConventions 07)

| Příznak | Příčina | Fix |
|---------|---------|-----|
| Hodnoty z Deliverfile (i klíče) v logu runu | fastlane vypisuje konfiguraci | klíče předávat přes env a soubor, ne v Deliverfile; log po runu zkontrolovat |
| `deliver` padá při odeslání do review | chybí `review_information` (kontakt, poznámky) | doplnit `review_information`, kontakt `business@olin.now` |
| `supply` hlásí chybějící release | `supply` chce existující release na tracku | první AAB nahrát jako koncept (`release_status: draft`), pak povýšit |
| `lintVital` padá u nákupů | `in_app_purchase_android` a lint release buildu | `lint { checkReleaseBuilds = false }` nebo upgrade pluginu, ověřit v Kiranu |
| macOS appka ze ZIPu hlásí poškození, ZIP je zbytečně velký | `zip -r` nahradí symlinky ve frameworcích kopiemi a rozbije podpis | `ditto -c -k --keepParent` (golden `release-macos.yml`) |
| `video_player` nejde přeložit na macOS 15 | runner `macos-15` proti Xcode 27 | macOS build na `macos-26` nebo self-hosted M2 |
| Appka „neexistuje“ v ASC nebo Play | bundle id a package rozlišují velikost písmen | brát `bundle_id` z `apps.json` (`distctl registry show`) |
| Upload do Firebase projde, e-mail nepřijde | alias skupiny není `alfa` | `distctl doctor <appka>` hlídá `groups:` |

