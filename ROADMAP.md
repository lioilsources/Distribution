# ROADMAP — Distribution

Sdílené CI/CD a nástroje pro vydávání Flutter (i dalších) appek: golden + reusable release workflowy, `distctl` s registrem 46 appek, skripty na secrets a podpisy.

Rozdíl mezi plánem a skutečným stavem k **31. 12. 2026**, ověřeno proti hlavní větvi repa. Co z repa ověřit nejde, je označené „neověřeno“.

## Stav

- Stav: aktivní
- Poslední commit 2026-12-31

## Zbývá

- [ ] Plán „nová appka jedním příkazem“ (fáze 0–8: manifest, stroj, Apple přes API, Android/Firebase, provision, doctor, golden přes Kiran, ikony, dokumentace): většina je v `distctl`, `dctl/`, `apps.json` a `templates/app`; kritérium „hotovo“ (`doctor --all` zelený na obou strojích, pilotní appka s jedním příkazem) není doloženo (`zdroj: Prompts/PLAN-nova-appka-jednim-prikazem.md`, neověřeno)
- [ ] Registr: doplnit pole u appek s `null` (bundle id, Play balíček, Firebase, profil, tier, iap, telemetry) — jen část z 46 záznamů je vyplněná (`zdroj: apps.json`)
- [ ] Ruční kroky, které API neumí: záznam appky v ASC, appka v Play a prohlášení, štítky App Privacy, schválení ikony (`zdroj: plán „Co zůstane ruční“`)
- [ ] Zavést reusable workflowy (@v1) do repí appek; golden kopie v `workflows/` zůstává pro `align-project.sh` (`zdroj: scripts/gen-reusable.py`, stav nasazení neověřen)
- [ ] `bootstrap-machine` pro druhý stroj (MacBook) — klíče z Bitwardenu přidány 31. 12. (#40), ověřit na MacBooku (`zdroj: git log`)

## Údržba

Po milníku odškrtni hotové, doplň nové a oprav datum. Podrobnosti patří do plánů, tady je jen výtah.
