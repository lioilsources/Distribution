# Plán: nová appka jedním příkazem

Zadání pro implementaci (Opus). Stav k 2026-12-01, po založení sedmi appek najednou.

## Cíl

Nová Flutter appka se dostane do TestFlightu a k Android testerům takto:

- Olin spustí **jeden příkaz na dávku appek** a heslo k Bitwardenu zadá jednou.
- Všechno ostatní udělá session nebo skript přes API.
- Klikání v prohlížeči zůstane jen tam, kde API neexistuje, a má pevný checklist s hodnotami.
- Oba stroje (M2 a MacBook) mají stejné klíče, profily a keystory.

## Co dnes bolí

| # | Problém | Příčina |
|---|---------|---------|
| 1 | App ID a profily se klikaly v Apple portálu | ASC API klíč nesmí zapisovat: `POST bundleIds` i `POST profiles` vrací 403, `GET` funguje |
| 2 | Záznam appky v ASC a skupina Alfa se klikaly | Skupinu API umí, jen ji nikdo nevolal. Záznam appky API neumí |
| 3 | Bitwarden se odemykal pro každou appku, po dvou appkách session vypršela („decryption operation failed“) | `setup-gh-secrets.sh` je na jednu appku a session si nehlídá |
| 4 | Keystore vznikl bez uloženého hesla | Skript keystore nejdřív vygeneruje a až potom zapisuje do Bitwardenu |
| 5 | Heslo keystoru se při selhání zápisu vypíše na terminál | `echo` v `setup-gh-secrets.sh` |
| 6 | Kontrola ASC hlásí neexistující bundle | Výchozí `com.ol1n.<AppName>` nesedí velikostí písmen a jméno repa není jméno appky |
| 7 | Apple odmítl upload appky jen na šířku | Chybělo `UIRequiresFullScreen=true` |
| 8 | Tři repa potřebovala ruční bump Gradle a AGP, čtvrté spadlo až na tagu | Flutter 3.50 chce Gradle ≥ 9.3.1 a AGP ≥ 9.1.1, `align-project.sh` verze neřeší |
| 9 | Chyba release buildu se ukáže až na tagu | `ci.yml` staví jen debug (příklad: `lintVitalAnalyzeRelease` v pluginu nákupů) |
| 10 | Appka se postavila s prázdnou adresou API | Chyběla repo variable `API_URL` a workflow to nehlídal |
| 11 | Nové appky nemají Android distribuci testerům a release kvůli tomu může spadnout | První Firebase projekt je na limitu 30 appek; krok Firebase bez platného app id shodí celý běh |
| 12 | Appkám chybí ikona | Zůstala výchozí ikona Flutteru |
| 13 | `.env` a klíče jsou jen na jednom stroji | Nic je neobnovuje z Bitwardenu |
| 14 | Dokumentace si odporuje | `SKILL.md` krok 4 popisuje jiný podpis než golden workflow; tabulka appek v `CLAUDE.md` je neúplná |
| 15 | Ve skriptu je natvrdo Issuer ID | `setup-gh-secrets.sh`, záložní hodnota. Do veřejného repa nepatří |

## Zásady

- **Bitwarden je jediné úložiště tajných hodnot.** Na stroji leží jen `.env` s ID a cestami
  a soubory klíčů a keystorů. Všechno jde kdykoli znovu vytvořit z Bitwardenu.
- **Každý krok jde pustit znovu.** Hotové věci přeskočí, nic nepřepíše naslepo.
- **Tajné hodnoty čtou jen skripty.** Nikdy je nevypisují. Session `.env` ani soubory klíčů neotvírá.
- **Co pouští Olin a co session.** Příkazy, které sahají do Bitwardenu, zapisují do ASC nebo
  nastavují GitHub secrets, pouští Olin. Výsledek bez tajných hodnot zapíšou do `run/` (gitignore),
  odkud ho session čte. Oprávnění sessions tento plán nemění.
- **Hesla do účtů zadává Olin.** Session se nikam nepřihlašuje. Před vytvořením klíče,
  stažením souboru a odesláním formuláře si vyžádá Olinovo potvrzení v chatu.
- **Veřejné repo.** Žádná ID týmu, klíče ani vydavatele, žádná ID Firebase projektů, žádné
  e-maily, žádné názvy položek v Bitwardenu nad rámec toho, co skripty potřebují.
- Opravy workflow se ladí v Kiranu a hned se vracejí do golden (invariant z `CLAUDE.md`).

## Rozhodnuto (Olin, 2026-12-01)

| # | Otázka | Rozhodnutí |
|---|--------|------------|
| R1 | ASC API klíč s právem zápisu | Vytvoří ho session přes Chrome, Olin se přihlásí. Postup ve fázi 2 |
| R2 | Android buildy pro testery | Druhý Firebase projekt, je v něm místo. Play interní test se nezavádí |
| R3 | Kde leží tajné hodnoty | Jen Bitwarden, bez Keychainu a bez kopie v `.env`. Doporučení Directora po Olinově dotazu; Olin může změnit |
| R4 | Záznam appky v ASC | Zkusit `fastlane produce`. Záloha: kliknutí podle checklistu |

Proč R3 bez Keychainu: tajné hodnoty potřebuje jen `provision`, a ten běží jednou na dávku
nových appek. Jedno zadání hesla na dávku stačí. Druhá kopie by se musela hlídat, aby se
nerozešla s Bitwardenem, a Keychain bývá ve vzdálené relaci zamčený.

## Fáze 0: manifest appek

Soubor `apps.json` v kořeni repa, jeden záznam na appku. Čte ho `jq` a Python (`json`).

Pole: `repo`, `app_dir`, `folder` (jméno složky v `Apple/` a `Android/`), `bundle_id`,
`android_package`, `store_name`, `sku`, `locale`, `kind` (app/game), `orientation`,
`capabilities` (push, associated domains, app groups), `platforms`, `repo_vars`
(jména a hodnoty repo variables, třeba `API_URL`), `firebase_project` (alias projektu).

- Skripty berou jméno appky a zbytek čtou z manifestu. Přepínače zůstanou jen jako přebití.
- Tabulka v `CLAUDE.md` se nahradí odkazem na manifest.
- Doplnit i dnešních sedm appek (repo a jméno appky se u nich liší).

**Hotovo, když** `align-project.sh` a `setup-gh-secrets.sh` jdou pustit jen se jménem appky.

## Fáze 1: stroj

`scripts/app bootstrap-machine`, jednou na každém stroji. Olin zadá heslo k Bitwardenu jednou.

- Ověří nástroje: `bw`, `jq`, `gh`, `fastlane`, `firebase`, `keytool`, OpenSSL 3.
- Zapíše `.env` (práva 600) jen s ID a cestami: `DEV_ROOT`, ID týmu a vydavatele, ID obou
  ASC klíčů, cesty ke klíčům, Apple ID pro `fastlane`, e-maily interních testerů,
  ID Firebase projektů pod aliasy. Vzor bez hodnot doplnit do `.env.example`.
- Uloží soubory klíčů do gitignorovaných složek: ASC klíče `.p8`, servisní účty Firebase.
- Obnoví keystory všech appek z Bitwardenu do `Android/<folder>/` a ověří je přes `keytool`.
- Hesla na disk nezapisuje.
- Druhé spuštění jen ověří a doplní, co chybí.

**Hotovo, když** na obou strojích dá `scripts/app doctor --all` stejný výsledek.

## Fáze 2: Apple přes API

Sdílené volání ASC (JWT, stránkování) přesunout do jednoho modulu `scripts/asclib.py`;
dnes je zkopírované v `asc-check.py` a `asc-provision.py`.

### 2a. Nový klíč pro zápis (jednou, session v Chrome)

1. Olin se přihlásí do App Store Connect.
2. Session otevře Users and Access → Integrations → App Store Connect API → Team Keys → nový klíč.
   Jméno `Distribution provisioning`, role App Manager.
3. Před vytvořením klíče a před stažením `.p8` si session vyžádá potvrzení v chatu.
   Soubor jde stáhnout jen jednou.
4. Session soubor neotvírá. Olin pustí `scripts/app import-asc-key <soubor>`: skript klíč
   uloží do Bitwardenu, přesune do `Apple/_Keys/` a zapíše jeho ID do `.env`.
5. Key ID, které je vidět na stránce, session nikam nepíše (repo, PR, commit).

- Nový klíč je jen pro lokální `provision`. Do GitHub secrets nejde, CI dál používá dnešní klíč.
- Ověření přijde s první novou appkou. Když `POST` pořád vrací 403, role nestačí: vytvořit
  klíč s rolí Admin a ten první odvolat.

### 2b. Kroky přes API

| Krok | API | Poznámka |
|------|-----|----------|
| App ID | `POST /v1/bundleIds` | už v `asc-provision.py` |
| Capabilities | `POST /v1/bundleIdCapabilities` | podle `capabilities` v manifestu |
| Profil | `POST /v1/profiles` | už hotové; navíc obnovit, když profil neobsahuje platný certifikát nebo do 30 dnů vyprší |
| Skupina Alfa | `POST /v1/betaGroups` (interní, přístup ke všem buildům) | |
| Tester | `GET /v1/betaTesters?filter[email]`, pak vazba na skupinu | e-mail z `.env` |

- Testera přidávat podle e-mailu. Při klikání se dvakrát přidal jiný uživatel, protože
  pořadí v seznamu se mezi appkami liší.
- Interní tester musí být uživatel ASC s přístupem k appce. Ověřit v pilotu, že to vazba přes API hlídá.
- Skupina Alfa jde založit až po záznamu appky (2c).

### 2c. Záznam appky: `fastlane produce`

API záznam appky založit neumí, `produce` to dělá přes přihlášení Apple ID.

```
fastlane produce create --username "$FASTLANE_USER" --app_identifier <bundle_id> \
  --app_name "<store_name>" --sku <sku> --language <locale> --skip_devcenter
```

- Běží uvnitř `provision`, tedy v Olinově příkazu. Heslo a kód 2FA zadává Olin do terminálu.
  `fastlane` si přihlášení pamatuje zhruba měsíc.
- `--skip_devcenter`: App ID už existuje z kroku 2b.
- Obsazené jméno ve storu: skript chybu vypíše, appku přeskočí a pokračuje dalšími.
- Pilot na první opravdu nové appce. Zkušební záznam nezakládat: nejde čistě smazat a jméno zůstane obsazené.
- Když přihlášení nedrží nebo `produce` selže: checklist pro session v Chrome s hodnotami
  z manifestu (platforma iOS, jméno, jazyk, bundle id, SKU).

### 2d. Před odesláním do storu

- URL zásad soukromí a podpory, kategorie a věkové hodnocení jdou přes API z manifestu.
- Štítky App Privacy API neumí, zůstávají ruční.

**Hotovo, když** pilotní appka projde od nuly bez otevření Apple portálu.

## Fáze 3: Android

Firebase:

- Dva projekty pod aliasy (plný a druhý). Nové appky jdou do druhého; `firebase_project`
  v manifestu říká, kam která patří. ID projektů jsou jen v `.env`.
- `provision` appku ve Firebase založí sám: `firebase apps:create ANDROID` s balíčkem
  z manifestu, potom `firebase apps:sdkconfig` do `Android/<folder>/google-services.json`.
- Ověřit, že servisní účet smí appky zakládat. Když ne, doplnit mu roli v projektu
  (jednou, session v Chrome), nebo použít Olinovo `firebase login`.
- Servisní účet vybírat podle projektu appky. Dnes skript bere první JSON ve složce,
  u druhého projektu by nastavil cizí účet.
- V druhém projektu založit skupinu testerů se stejným aliasem, jaký má golden workflow
  (`groups:`), a přidat Olina. Přes `firebase appdistribution:group:create` a `testers:add`.
- `google-services.json` se do repa appky necommituje. Appka ho potřebuje, jen když používá Firebase SDK.
- Golden `release-android.yml`: krok Firebase se bez platného app id přeskočí s varováním, release nespadne.

Google Play:

- Založení appky v Play Console API neumí. Zůstává checklist pro session v Chrome s hodnotami z manifestu.
- Nahrávání do Play z CI není součástí tohoto plánu.

**Hotovo, když** release appky z druhého projektu dojde testerům ve skupině.

## Fáze 4: `provision`

`scripts/app provision <App…>` nebo `--pending` (všechno, co `doctor` hlásí jako chybějící).

Bitwarden:

- Skript se odemkne sám, jednou na celou dávku. Zděděné `BW_SESSION` nevěří: ověří ho
  a při neplatnosti se zeptá znovu. Stará proměnná byla příčinou „decryption operation failed“.
- `bw sync` a `bw list items` jednou. Před každým zápisem kontrola `bw status`, při vypršení
  jedna nová výzva místo pádu.
- Klíč relace žije jen v procesu skriptu. Na konci `bw lock`.

Keystore:

- Pořadí u nového: vygenerovat do dočasné složky → zapsat položku do Bitwardenu
  → načíst zpět a porovnat → teprve potom přesunout do `Android/<folder>/`. Selhání zápisu
  znamená konec bez zbytků. Heslo se nikdy nevypisuje.
- Osiřelé keystory (`*.orphan-*`) nemazat, jen je `doctor` vypíše.

Ostatní:

- Pořadí kroků na appku: App ID → profil → záznam appky → skupina Alfa → Firebase → keystore
  → GitHub secrets a variables.
- Profil vybírat podle jména `<folder> AppStore`, ne první soubor ve složce.
- Variables z `repo_vars`. Chybí-li hodnota, řekne to a pokračuje dál.
- Odstranit natvrdo zapsaný Issuer ID; chybí-li v Bitwardenu, skript skončí chybou.
- Chyba u jedné appky nezastaví dávku.
- Na konci pustí `doctor` a vypíše zbylé ruční kroky s konkrétními hodnotami.

**Hotovo, když** druhé spuštění na stejné appky nic nezmění a zeptá se jen na heslo k Bitwardenu.

## Fáze 5: `doctor` a varování Applu

`scripts/app doctor [App…|--all] [--json]`, jen čte a Bitwarden nepotřebuje.
Tabulka ✔/✘ na appku, výstup i do `run/doctor.json`.

Kontroluje:

- **Repo appky:** workflowy shodné s golden, verze Gradle/AGP/Kotlin, podpis v `build.gradle.kts`,
  stránky privacy a support, ikona.
- **Apple:** App ID, capabilities, platný profil, záznam appky, skupina Alfa s testerem.
- **Android:** keystore na disku, appka ve Firebase a skupina testerů.
- **GitHub:** jména secrets a variables (hodnoty ne).

Co potřebuje heslo (keystore jde otevřít svým heslem, položka v Bitwardenu existuje),
ověřuje `provision`.

Pravidla proti varováním Applu, kontrolovaná před tagem:

| Kontrola | Co se stane bez ní |
|----------|--------------------|
| `ITSAppUsesNonExemptEncryption` v Info.plist | build čeká na ruční potvrzení šifrování |
| Appka bez všech čtyř orientací na iPadu má `UIRequiresFullScreen=true` | upload odmítnut (ověřeno 2026-12-01) |
| Texty oprávnění pro použité pluginy (kamera, fotky, mikrofon, poloha) | varování nebo odmítnutí |
| `PrivacyInfo.xcprivacy`, když pluginy volají API s povinným zdůvodněním | varování |
| Ikona 1024 bez alfa kanálu a ne výchozí ikona Flutteru | odmítnutí, appka bez ikony |
| Push entitlement, když appka registruje notifikace | varování |
| Číslo buildu vyšší než poslední build v ASC | odmítnutí duplicity |

- Ověřená je jen druhá řádka. Ostatní jsou typické případy: Olin přepošle skutečná varování
  z mailů od Applu a každé dostane řádek v `docs/ci-pasti.md` a kontrolu.
- Do `release-ios.yml` přidat krok po uploadu, který z ASC načte stav zpracování buildu
  a jeho varování a zapíše je do souhrnu běhu. Varování pak nejsou jen v mailu. Ověřit, že
  to klíč v CI smí číst.

**Hotovo, když** `doctor --all` u dnešních sedmi appek ukáže přesně to, co opravdu chybí.

## Fáze 6: golden

`align-project.sh`:

- `UIRequiresFullScreen` podle `orientation` z manifestu.
- Verze Gradle wrapperu, AGP a Kotlinu podle Kiranu (`main` na GitHubu).
- Blok podpisu v `android/app/build.gradle.kts` (dnes ruční krok ze skillu).
- Jeden způsob iOS podpisu, ten z golden workflow. `SKILL.md` krok 4 mu přizpůsobit.

Workflowy:

- `ci.yml`: build release AAB už na PR (bez produkčního podpisu), aby release chyby nečekaly na tag.
- `release-*.yml`: krok, který před buildem ověří povinné repo variables z manifestu.
- Opakování při výpadku stahování závislostí.
- Kroky z fází 3 a 5.

Nasazení: nejdřív Kiran, potom jedna pilotní appka, potom ostatní. Jeden PR na repo, merge rozhoduje Olin.

## Fáze 7: ikony

- `doctor` pozná výchozí ikonu Flutteru podle otisku souboru a pozná alfa kanál.
- Postup tvorby je ve skillu `setup-flutter-app`, část 3: pilot na jedné appce, ukázat Olinovi,
  potom ostatní. GPU na SPARKu jen přes broker.
- `align-project.sh` doplní konfiguraci `flutter_launcher_icons`, když chybí.

## Fáze 8: dokumentace

- `SKILL.md` přepsat na nový postup (krátký: manifest → `provision` → `doctor` → tag).
- `README.md` a `CLAUDE.md` (do 80 řádků, gate rozšířit o nové skripty).
- `docs/ci-pasti.md`: tabulka varování Applu.
- Skill `setup-flutter-app` žije v jiném repu, úprava jde vlastním PR.

## Co zůstane ruční

| Krok | Kdo | Proč |
|------|-----|------|
| Přihlášení do ASC, Apple ID a 2FA pro `fastlane` | Olin | hesla zadává jen on |
| Heslo k Bitwardenu, jednou na dávku | Olin | |
| Vytvoření ASC klíče pro zápis (jednou) | session v Chrome, Olin potvrdí | API klíče samo nevydává |
| Záznam appky v ASC, když `produce` selže | session v Chrome | API neumí |
| Založení appky v Play a prohlášení před produkcí | session v Chrome | API neumí |
| Štítky App Privacy | session v Chrome | API neumí |
| Schválení ikony | Olin | |

## Pořadí a PR

1. Fáze 0, 1 a 4 (manifest, stroj, `provision` pro secrets a keystory). Užitečné hned.
2. Fáze 2 (klíč přes Chrome, Apple API, `produce`) a Firebase z fáze 3, obojí do `provision`.
3. Fáze 5 (`doctor`).
4. Fáze 6 (golden přes Kiran), potom PR do repozitářů appek.
5. Fáze 7 a 8.

Každý bod je samostatný PR do Distribution. Před pushem gate z `CLAUDE.md`.
Čisté části (čtení manifestu, kontroly plistu) dostanou testy v `unittest`; skripty se zápisem mají `--dry-run`.

## Hotovo, když

- Pilotní nová appka dojde od kostry k buildu v TestFlightu s pozvánkou pro Olina a k APK
  u Android testerů s jedním Olinovým příkazem a ručními kroky jen z tabulky výše.
- `doctor --all` je zelený pro dnešních sedm appek na obou strojích.
- Opakované `provision` nic nezmění.
- V repu není žádné ID účtu ani tajná hodnota.
