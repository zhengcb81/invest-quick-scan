import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from iqs_scan.providers import model_config  # noqa: E402


def test_minimax_model_is_canonical_and_single_sourced():
    assert model_config.get("minimax")["model"] == "MiniMax-M4"
    assert model_config.get("minimax_flash")["model"] == "MiniMax-M3.1-Flash"
    for path in (
        ROOT / "scripts/iqs_scan/execution/thin_scan.py",
        ROOT / "scripts/iqs_scan/experiments/batching_benchmark.py",
        ROOT / "scripts/iqs_scan/experiments/batching_benchmark_report.py",
        ROOT / "scripts/iqs_scan/experiments/accuracy_pilot.py",
    ):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"MiniMax-M3(?!\.1-Flash)", text), path.name


def test_routes_preserve_existing_models_and_rates():
    routes = model_config.routes()
    assert set(routes) == {"minimax", "glm", "mimo_pro", "deepseek", "minimax_flash"}
    assert routes["deepseek"]["model"] == "deepseek-flash"
    assert routes["deepseek"]["endpoint"] == "https://api.deepseek.com/chat/completions"
    assert routes["minimax"]["model"] == "MiniMax-M4"
    assert routes["minimax"]["key_env"] == "MINIMAX_API_KEY"
    assert routes["minimax"]["input_rate"] == 0.0
    assert routes["minimax"]["reasoning_effort"] == "low"
    assert routes["glm"]["model"] == "glm-5.4"
    assert routes["glm"]["endpoint"] == "https://api.z.ai/api/coding/paas/v4/chat/completions"
    assert routes["glm"]["key_env"] == "ZAI_API_KEY"
    assert routes["glm"]["reasoning_effort"] == "medium"
    assert routes["mimo_pro"]["model"] == "mimo-v2.6-pro"
    assert routes["mimo_pro"]["thinking"] == "enabled"
    assert routes["minimax_flash"]["model"] == "MiniMax-M3.1-Flash"


def test_provider_profiles_match_the_model_config():
    profiles = json.loads((ROOT / "examples/provider-connectivity-profiles.json").read_text(encoding="utf-8"))
    minimax = [p for p in profiles["profiles"] if p["provider"] == "minimax"]
    assert minimax
    configured_minimax_models = {m["model"] for m in model_config.models() if m["provider"] == "minimax"}
    assert {p["model"] for p in minimax} <= configured_minimax_models


def test_unknown_model_id_is_rejected():
    try:
        model_config.get("does-not-exist")
    except KeyError as error:
        assert "unknown model id" in str(error)
    else:
        raise AssertionError("unknown model id was accepted")


def test_batching_routes_are_loaded_from_the_config():
    from iqs_scan.experiments import batching_benchmark
    assert batching_benchmark.configured_routes() == model_config.routes()


def test_search_entries_expose_key_env_like_routes_do():
    """RED regression: config/models.json stores `api_key_env`, but consumers read `key_env`.

    model_config.routes() maps the field; search() must map it too, otherwise
    thin_scan.py's search() raises KeyError('key_env') before any request is made.
    """
    providers = model_config.search()
    assert providers, "config must declare at least one search provider"
    for provider in providers:
        assert "key_env" in provider, f"search provider {provider.get('id')} lacks key_env"
        assert "api_key_env" not in provider, "consumers read key_env; do not leak the raw field"
        assert provider["key_env"], "key_env must not be empty"
        assert provider["endpoint"].startswith("https://")


def test_thin_scan_consumes_the_mapped_search_provider():
    """The real failure: thin_scan took search()[0] and indexed ['key_env']."""
    from iqs_scan.execution import thin_scan

    provider = model_config.search()[0]
    # Every key thin_scan reads off the provider must be present.
    for field in ("key_env", "endpoint", "cost_micros"):
        assert field in provider, f"thin_scan needs {field} on the search provider"
    assert hasattr(thin_scan, "search"), "thin_scan must keep its search entrypoint"
    # The scan must not resolve credentials through the raw config field name.
    source = (ROOT / "scripts/iqs_scan/execution/thin_scan.py").read_text(encoding="utf-8")
    assert 'provider["api_key_env"]' not in source

def test_hardcoded_provider_tables_do_not_drift_from_the_config():
    """Scripts with their own provider table must still agree with models.json.

    company_agent_contrast_launcher.py and batching_benchmark_report.py keep local
    tables (predating the single-source change). They are not rewritten here, but
    their endpoint/model/key_env triples must match the canonical config so a model
    rename cannot silently leave one script pointing at a retired model.
    """
    canonical = {(m["model"], m["endpoint"], m["key_env"]): m["id"]
                 for m in model_config.models()}

    from iqs_scan.experiments import company_agent_contrast_launcher as launcher

    for alias, entry in launcher.PROVIDERS.items():
        triple = (entry["model"], entry["endpoint"], entry["key_env"])
        assert triple in canonical, f"{alias} in contrast launcher is not in config/models.json"

    # batching_benchmark_report keeps LEGACY_ROUTES: a frozen pricing snapshot for
    # historical receipts. It is intentionally NOT required to track models.json,
    # but its credential field must stay `key_env` so the shared readers work.
    from iqs_scan.experiments import batching_benchmark_report as report

    for alias, entry in report.LEGACY_ROUTES.items():
        assert "key_env" in entry, f"LEGACY_ROUTES[{alias}] lost its key_env field"
        assert entry["key_env"].endswith("_API_KEY")
