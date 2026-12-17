# Rapport de validation — restructuration (mission 2)

## Références des états

- **État initial (baseline applicative) :** `b3bbfb3` (`b3bbfb38e0fed383cc9a7c898b1b2569882e68a7`), code runtime/tests/scripts identique à `13d2665`. Baseline de preuve : `7ffa344` (`audit/evidence/restructure/baseline/`).
- **État final :** commits `2a9964d` (docs/contrats), `59ef83c` (nettoyage code), `d71007d` (GUI), `2bc388a` + `61ee025` (stockage + correctif), `6ba4a03` (prédiction), `02fb2a4` (docs/scripts), puis commit de ce rapport. Arborescence propre.
- **Preuves baseline :** `audit/evidence/restructure/baseline/` (hashes de 200 fichiers suivis, API runtime, parseur CLI, défauts config, schéma SQLite v5, vecteurs golden tokenizer/moteur, contrats d'erreurs, logs de tests et benchmarks frais).
- **Preuves finales :** `audit/evidence/restructure/final/` (`unittest.log`, logs fonctionnels/E2E, `baseline_diff.log`, `snapshots/`, `bench_*.log/txt`, `evaluate_intelligence.*`, `universal_after.*`).

## Modifications effectuées

1. **Documentation/mémoire projet** : `docs/SPEC.md`, `ARCHITECTURE.md`, `CONTRACTS.md`, `PROJECT_MAP.md`, `DECISIONS.md`, `STATUS.md` ; `README.md` réduit à un point d'entrée utilisateur ; rapports d'audit historiques marqués superseded sans suppression de preuve.
2. **Contrats/différentiel** : 7 tests `tests/test_contracts.py` ; script `audit/scripts/capture_baseline_snapshot.py` avec sortie configurable et comparaison `--compare` ; normalisation des éléments non déterministes (ordre des ex æquo SQLite, chemins temporaires).
3. **Nettoyage du code** (`59ef83c`) : suppression des imports/constantes mortes (`deaccent_key` base, `tokenize` engine, `is_cased` importer, `unicodedata` prediction, `LANGUAGE_NAMES` gui, `_TRAILING_WORD_RE`, `UNIGRAM_PRIOR`) et des commentaires/docstrings non essentiels (runtime : 359 → 35 commentaires, docstrings supprimées ; code inchangé sémantiquement).
4. **GUI** (`d71007d`) : `gui.py` (2 183 lignes, 99 méthodes) devient façade de 3 lignes ; `ui/gui/` contient `common.py`, `window.py` (ConfigWindow core, ConfigApp, main) et 9 modules de pages (assistant, suggestions, appearance, learning, dictionary, vocabulary, training, applications, shortcuts_advanced). Attributs/méthodes utilisés par les tests conservés.
5. **Stockage** (`2bc388a`, correctif `61ee025`) : `store.py` devient façade ; `storage/` contient `common.py` (schéma v5 + codec payload), `queries.py`, `ledger.py`, `languages.py`, `datasets.py`, `core.py` ; 74 méthodes conservées, schéma et payload identiques. Le correctif `61ee025` répare un import relatif local qui privait `vocabulary_chars` du tokenizer racine (détecté par évaluation rapide, corrigé avant validation finale).
6. **Prédiction** (`6ba4a03`) : `prediction.py` devient façade ; `model/` contient `common.py`, `language.py`, `statistics.py`, `completion.py`, `correction.py`, `core.py` ; 49 méthodes conservées. Scripts d'expérimentation (`ablation_components.py`, `compare_smoothing.py`) adaptés au patch des poids dans les mixins.
7. **Script de construction** : `scripts/build_base_model.py` nettoyé (docstrings/commentaires non essentiels), shebang conservé.
8. **Cycle CLI/GUI** (`54bc114`) : `autostart_apply` extrait dans `gboard_linux/autostart.py` ; `cli.autostart_apply` conservé (wrapper, signature inchangée) et `ui/gui/common.py` importe désormais `autostart` ; cycle `cli ↔ gui` supprimé. CLI 30/30 et GUI 133/133 revalidés (`cli_functional_p6a.log`, `gui_functional_p6a.log`).

**Non fait / en attente :** `AGENTS.md` n'a pas pu être écrit : le fichier est protégé par l'hôte et la demande d'approbation a expiré sans réponse. Aucune contournement n'a été tenté. Décisions P6b en attente (éventuel `pyproject.toml`/entrée console, tri de `data/raw` 13 Mo et `tests/fixtures/base_fr.db` 4,6 Mo).

## Commandes exactes de reproduction

```bash
cd /workspace/gboard-linux
source /workspace/gboard/build/env.sh

/usr/bin/python3 -m unittest discover -s tests
/usr/bin/python3 tests/e2e/cli_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/gui_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/panel_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/tray_functional.py
xvfb-run -a -s "-screen 0 1280x800x24" /usr/bin/python3 tests/e2e/apps_functional.py
bash tests/e2e/run_e2e.sh
GBOARD_E2E_KEY_DELAY=1 bash tests/e2e/run_e2e.sh

/usr/bin/python3 audit/scripts/capture_baseline_snapshot.py \
  --out /tmp/gbo-current --compare audit/evidence/restructure/baseline

/usr/bin/python3 audit/scripts/evaluate_intelligence.py \
  --out audit/evidence/restructure/final/evaluate_intelligence.txt \
  --json audit/evidence/restructure/final/evaluate_intelligence.json
/usr/bin/python3 audit/scripts/evaluate_universal.py \
  --out /tmp/after_restructure_univ.txt --json /tmp/after_restructure_univ.json

/usr/bin/python3 audit/scripts/bench_prediction.py --profile
/usr/bin/python3 tests/bench_import.py
/usr/bin/python3 audit/scripts/bench_forget.py
```

## Résultats avant / après

| Vérification | Baseline `b3bbfb3` | Après restructuration | Statut |
|---|---:|---:|---|
| Tests unitaires + adaptateurs + contrats | 143 réussis, 0 échec, 0 ignoré | **150 réussis** (143 + 7 contrats), 0 échec, 0 ignoré | ✅ |
| CLI fonctionnel | 30/30 | 30/30 | ✅ |
| GUI fonctionnelle | 133/133 | 133/133 | ✅ |
| Panneau X11 | 10/10 | 10/10 | ✅ |
| Tray | 11/11 | 11/11 | ✅ |
| Applications focus | 9/9 | 9/9 | ✅ |
| E2E réel GTK4+IBus | 40/40 à 2 ms ; 40/40 à 1 ms | 40/40 à 2 ms ; 40/40 à 1 ms | ✅ |
| Contrats différentiels (7 snapshots) | référence | `contract snapshots identical to baseline` | ✅ |
| Démarrage à froid | 51,6 ms | 50,2 ms | ✅ |
| Frappe (tous événements) | médiane 0,257 ms ; p95 1,795 ; p99 2,146 | médiane 0,250 ms ; p95 1,755 ; p99 2,032 ; max 2,527 | ✅ |
| RSS processus moteur | 97,7 Mo | 97,4 Mo | ✅ |
| Import 8 Mo | 274 620 tok/s ; DB 0,5 Mo ; RSS 22 Mo | 279 486 tok/s ; DB 0,5 Mo ; RSS 21 Mo | ✅ |
| Oubli exact 300 s | 0,06 s ; 161 événements / 103 738 deltas | 0,06 s ; identique ; `hello` conservé, `photobioreactor` → 0 | ✅ |

### Comparaison différentielle et comportements

- **Snapshots de contrat :** identiques octet pour octet après normalisation JSON (`final/baseline_diff.log`) : API runtime publique, arbre CLI, paramètres par défaut, schéma SQLite, vecteurs golden tokenizer et moteur, contrats d'erreurs.
- **Évaluation EN/FR (`evaluate_intelligence`) :** métriques identiques à l'évidence universelle antérieure (EN base typo_acc 0,978, false 0,008, keys 0,129 ; FR accent precision 0,969 / clear recall 0,811, false 0 ; etc.).
- **Évaluation universelle 14 langues :** métriques identiques pour 12/14 langues. `th` et `es` diffèrent de ±1 token sur 900 (ex. th top1 0,4922 → 0,4911 ; es top1 0,0933 → 0,0944), écart attribuable aux départages SQLite non déterministes ; aucune régression fonctionnelle ni baisse de latence.
- **Fichiers runtime :** 18 → 45 fichiers ; plus gros modules : `engine.py` 1 104 l. (non découpé, cœur cohésif), `storage/ledger.py` 674 l., `ibus_engine.py` 644 l., `ui/gui/window.py` 551 l., `cli.py` 539 l. ; `gui.py` 2 183 → façade 3 l. ; `store.py` 1 376 → façade 6 l. ; `prediction.py` 1 104 → façade 3 l.

## Problèmes préexistants (non introduits)

Voir `audit/UNIVERSAL_REPORT.md` §4 : absence de segmentation dictionnaire ICU pour écritures sans espaces, précision limitée sur petits corpus coréen/turc/hindi, rendu visuel RTL de l'overlay non inspecté, pas d'autocorrection rétroactive en mode continu, conformité d'un tiers IA au prompt non testable hors ligne, limites Wayland/Qt/Electron/tray.

## Comportements non vérifiés / limites des garanties

- Couverture de lignes non mesurée (aucun outil de couverture installé) ; les tests sont comportementaux et golden, pas une preuve exhaustive.
- Les tests E2E réels ont été exécutés dans ce conteneur Xvfb/openbox ; Wayland natif, Qt/Electron et applications externes réelles restent hors périmètre vérifié.
- Les évaluations universelles utilisent les corpus Tatoeba disjoints disponibles ; les petits corpus induisent une variance d'échantillonnage.
- La garantie porte sur les comportements observables testés et les snapshots comparés ; toute modification future hors de ce périmètre nécessite de nouvelles preuves.
- `AGENTS.md` reste à approuver/écrire ; P6 (packaging/CLI/données) n'est pas engagé sans décision humaine.
