# Distribution

## Účel
Sdílené CI/CD pro všechny Flutter appky `lioilsources`: golden release workflowy, skripty
pro GitHub secrets a lokální (necommitované) podpisové klíče. Release workflowy odsud
přebírají všechny appky, takže změna tady se propíše všude.

## Build a test
Repo nemá build. Gate před pushem:
```
bash -n scripts/*.sh && python3 -I -m py_compile scripts/asc-check.py scripts/asc-provision.py \
  && python3 -I -m unittest discover -s tests && bin/distctl registry check && scripts/gen-reusable.py --check
```
Použití (detail v `README.md`, celý postup nové appky v `SKILL.md`):
```
export BW_SESSION=$(bw unlock --raw)
./scripts/setup-gh-secrets.sh --repo lioilsources/<AppName> --app <AppName>
./scripts/align-project.sh --target $DEV_ROOT/<AppName> --app-dir <dir> --app-name <AppName> \
  --bundle-id com.ol1n.<id> --repo lioilsources/<AppName> [--dry-run]
```

## Mapa
```
Apple/_Keys/          ← ASC API klíč AuthKey_<KeyID>.p8, záloha distribution.p12 (gitignore)
Apple/<AppName>/      ← *.mobileprovision dané appky (gitignore)
Android/<AppName>/    ← upload-keystore.jks, google-services.json (gitignore)
scripts/              ← setup-gh-secrets.sh, align-project.sh, asc-check.py, asc-provision.py, diag-ios-*.sh,
                         setup-m2-runner.sh (self-hosted iOS runner na M2, vars.IOS_RUNNER)
workflows/            ← golden šablony ci.yml + release-{ios,android,macos,windows,linux}.yml
.github/workflows/    ← check.yml (gate v CI) a reusable release-{ios,android}.yml (`scripts/gen-reusable.py`, appky volají @v1)
apps.json, bin/distctl, dctl/, templates/app/, tests/   ← viz Registr appek a distctl
docs/ci-pasti.md      ← iOS signing, Android, secrets, tabulka chyb
```

### Registr appek a distctl
Jediný zdroj o appkách je `apps.json` (46 záznamů: slug, repo, `dir`, stack, bundle id, Play balíček,
Firebase projekt, profil kids|game|app, tier, iap, telemetry, langs). Bez ručních tabulek v docs:
```
bin/distctl registry list | show <slug> | check     # check je součást gate
bin/distctl doctor <slug> | --all                    # jen čte; exit 1 při chybě
bin/distctl new|provision|secrets sync|release|store|iap|forms|checklist|beta <slug> [--apply]
bin/distctl bootstrap-machine                        # ASC .p8 z Bitwardenu; spouští Olin
```
Bez `--apply` je každý příkaz dry run, hodnoty secrets se nevypisují. Moduly v `dctl/`, testy `tests/`,
kostra nové appky `templates/app/`, plán `Prompts/PLAN-nova-appka-jednim-prikazem.md`.
Alias `--app` u `setup-gh-secrets.sh`/`align-project.sh` bývá jiný než slug (např. Kiran → `Kirian`,
ChrestysSkatepark → `Skatepark`): hledej v `apps.json`.

## Invarianty
- **Golden = `workflows/`.** `align-project.sh` z něj instaluje `ci.yml`, `release-ios.yml`,
  `release-android.yml` vždy a `release-{macos,windows,linux}.yml` jen pro platformy, jejichž
  adresář appka má. Substituce (Python, bez regexů): `tyrian_mobile`→app-dir,
  `com.ol1n.kiran`→bundle, `Kiran`→app-name, a `tyrian_mobile.app`→`<PRODUCT_NAME>.app`
  (macOS produkt z `macos/Runner/Configs/AppInfo.xcconfig`, proto se přejmenuje dřív než working-dir).
- **Kiran je referenční appka:** opravy workflow se odladí v Kiranu a hned se vrátí do golden:
  `cp $DEV_ROOT/Kiran/.github/workflows/{ci,release-android,release-ios,release-linux,release-macos,release-windows}.yml workflows/`.
  Jinak se příští appka nasadí se starým kódem. Ověř: `align-project.sh --target $DEV_ROOT/Kiran
  --app-dir tyrian_mobile --app-name Kiran --bundle-id com.ol1n.kiran --repo lioilsources/Kiran --dry-run`
  musí hlásit „already aligned“ u všech.
- iOS p12 se bere z Bitwarden poznámky, ne z volného `distribution.p12` (bývá stale).
- Klíče, certifikáty, profily a keystory se nikdy necommitují (`.gitignore`). Keystore nikdy nemaž.
- ID (Team ID, Issuer ID, Key ID) do docs nepiš; jsou v Bitwardenu a v `.env` (vzor `.env.example`).

## Kam dál
- `docs/ucty.md`: technické účty a API klíče, jejich role a kdy který použít. Před založením nového klíče.
- `docs/ci-pasti.md`: iOS podepisování na Xcode 26, Android race, secrets, tabulka chyb.
- `SKILL.md`: krok za krokem nová appka → Firebase + TestFlight, troubleshooting.
- `README.md`: struktura, sdílené secrets, příklady spuštění skriptů.
