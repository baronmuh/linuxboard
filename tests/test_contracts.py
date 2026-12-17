"""Characterization/contract tests derived from the pre-restructure baseline."""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "audit" / "scripts"))
BASELINE = ROOT / "audit" / "evidence" / "restructure" / "baseline"

import capture_baseline_snapshot as snap  # noqa: E402

_SAVED_ENV = {}


def setUpModule():
    _SAVED_ENV.update({k: os.environ.get(k) for k in ("GBOARD_HOME", "GBOARD_BASE_DIR")})


def tearDownModule():
    for k, v in _SAVED_ENV.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def _baseline(name):
    return json.loads((BASELINE / name).read_text(encoding="utf-8"))


def _jsonable(value):
    return json.loads(json.dumps(value, ensure_ascii=False))


class ContractSnapshotTests(unittest.TestCase):
    def test_config_defaults_match_baseline(self):
        from gboard_linux import config
        self.assertEqual(_jsonable(config.DEFAULTS), _baseline("config_defaults.json"))

    def test_cli_parser_tree_matches_baseline(self):
        from gboard_linux import cli
        self.assertEqual(_jsonable(snap.parser_snapshot(cli.build_parser())), _baseline("cli_parser.json"))

    def test_runtime_public_api_matches_baseline(self):
        self.assertEqual(_jsonable(snap.runtime_api()), _baseline("runtime_api.json"))

    def test_sqlite_schema_matches_baseline(self):
        self.assertEqual(_jsonable(snap.schema_snapshot()), _baseline("schema_snapshot.json"))

    def test_tokenizer_golden_vectors_match_baseline(self):
        self.assertEqual(_jsonable(snap.tokenizer_golden()), _baseline("tokenizer_golden.json"))

    def test_engine_golden_scenario_matches_baseline(self):
        self.assertEqual(_jsonable(snap.engine_golden()), _baseline("engine_golden.json"))

    def test_error_contracts_match_baseline(self):
        self.assertEqual(_jsonable(snap.error_contracts()), _baseline("error_contracts.json"))


if __name__ == "__main__":
    unittest.main()
