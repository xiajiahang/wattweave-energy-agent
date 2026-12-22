"""Workbench exercises real Suite receipts, revisions and human evidence bindings."""

from pathlib import Path

import pytest

from wattweave_energy_agent.evaluation.suite.assets import digest, freeze, write_json
from wattweave_energy_agent.evaluation.suite.models import SuiteConfig

pytest_plugins = ["tests.test_eval_suite_execution"]


def test_missing_trials_are_visible_not_successful(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    from wattweave_energy_agent.evaluation.workbench.catalog import Catalog

    run = tmp_path / "runs" / "batch" / "run"
    freeze(suite_inputs, run)
    catalog = Catalog(tmp_path / "runs")
    batches = catalog.runs()
    assert len(batches) == 1
    detail = catalog.detail(batches[0]["id"])
    assert detail["plannedTrials"] == 2
    assert detail["actualTrials"] == 0
    assert [t["status"] for t in detail["cases"][0]["trials"]] == ["MISSING", "MISSING"]
    assert detail["unmappedRules"] == 2


def test_damaged_run_is_listed_with_reason(suite_inputs: SuiteConfig, tmp_path: Path) -> None:
    from wattweave_energy_agent.evaluation.workbench.catalog import Catalog

    root = tmp_path / "runs"
    freeze(suite_inputs, root / "damaged")
    (root / "damaged/plan.json").write_text("{}")
    item = Catalog(root).runs()[0]
    assert item["status"] == "INVALID"
    assert "hash" in item["error"].lower()


def test_catalog_rejects_projects_symlinks_and_unregistered_ids(tmp_path: Path) -> None:
    from wattweave_energy_agent.evaluation.workbench.catalog import Catalog

    with pytest.raises(ValueError):
        Catalog(tmp_path / "projects")
    root = tmp_path / "runs"
    root.mkdir()
    (root / "link").symlink_to(tmp_path, target_is_directory=True)
    catalog = Catalog(root)
    assert catalog.runs() == []
    with pytest.raises(ValueError):
        catalog.detail("../../outside")


def test_checked_revision_preserves_fields_gold_and_source(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    from wattweave_energy_agent.evaluation.workbench.store import Store

    gold = tmp_path / "gold.json"
    gold.write_text('{ "statement": "原依据", "privateField": [1, 2] }\n')
    suite_inputs.assets["gold"] = gold
    from wattweave_energy_agent.evaluation.suite.assets import read_json

    cases = read_json(suite_inputs.dataset)
    cases[0]["evidence"] = {"basis": "gold"}
    cases[0]["legacy"] = {"mustSurvive": True}
    suite_inputs.dataset.unlink()
    write_json(suite_inputs.dataset, cases)
    config = tmp_path / "config.json"
    write_json(config, suite_inputs.wire())
    store = Store(tmp_path / "state", [config])
    source = store.sources()[0]
    original = digest(suite_inputs.dataset)
    draft = store.source(source["id"], "reserve")
    draft["case"]["userScenario"] = "修订家庭目标"
    saved = store.save_revision(source["id"], "reserve", draft)
    assert saved["checked"] is True
    assert saved["case"]["legacy"] == {"mustSurvive": True}
    assert saved["case"]["caseRevision"] != "r1"
    assert saved["gold"]["basis"]["text"] == gold.read_text()
    assert digest(suite_inputs.dataset) == original
    assert saved["review"]["status"] == "DRAFT"
    reopened = Store(tmp_path / "state", [config])
    assert reopened.source(saved["sourceId"], "reserve")["case"]["userScenario"] == "修订家庭目标"


def test_invalid_and_stale_revisions_do_not_publish(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    from wattweave_energy_agent.evaluation.workbench.store import Store

    config = tmp_path / "config.json"
    write_json(config, suite_inputs.wire())
    store = Store(tmp_path / "state", [config])
    source = store.sources()[0]["id"]
    draft = store.source(source, "reserve")
    draft["case"]["turns"][0]["clock"] = "no-offset"
    with pytest.raises(ValueError):
        store.save_revision(source, "reserve", draft)
    assert list((tmp_path / "state/revisions").glob("*")) == []
    draft = store.source(source, "reserve")
    suite_inputs.dataset.write_text(suite_inputs.dataset.read_text() + "\n")
    with pytest.raises(ValueError, match="changed"):
        store.save_revision(source, "reserve", draft)


@pytest.fixture
def recorded(suite_inputs: SuiteConfig, tmp_path: Path) -> tuple[Path, Path]:
    from wattweave_energy_agent.evaluation.suite.execution import run_suite
    from wattweave_energy_agent.evaluation.suite.grading import grade_run

    run, grading = tmp_path / "runs/run", tmp_path / "runs/grading"
    suite_inputs.repetitions = {"reserve": 1}
    run_suite(suite_inputs, run)
    grade_run(run, grading)
    return run, grading


def test_review_reopens_with_disagreement_and_automatic_grade_untouched(
    recorded: tuple[Path, Path], tmp_path: Path
) -> None:
    from wattweave_energy_agent.evaluation.workbench.catalog import Catalog
    from wattweave_energy_agent.evaluation.workbench.store import Store

    run, grading = recorded
    catalog, store = Catalog(run.parent), Store(tmp_path / "state", [])
    detail = catalog.detail(catalog.runs()[0]["id"])
    automatic = digest(grading / "grading.json")
    body = {
        "caseId": "reserve",
        "trialId": "trial-001",
        "assertionId": "remember",
        "gradingHash": automatic,
        "status": "FAIL",
        "reviewer": "领域审核员",
        "reason": "需补充实际保障边界",
        "evidenceRefs": ["turns/t2"],
    }
    store.save_review(catalog, detail["id"], detail["gradingId"], body)
    reopened = Store(tmp_path / "state", [])
    summary = reopened.enrich(catalog.detail(detail["id"]), catalog)
    assert summary["reviewProgress"] == {
        "applicable": 2,
        "reviewed": 1,
        "pending": 1,
        "disagreements": 1,
    }
    assert summary["categorySummary"]["unmapped"]["PASS"] == 2
    assert digest(grading / "grading.json") == automatic
    assert summary["cases"][0]["trials"][0]["reviews"][0]["status"] == "FAIL"
    with pytest.raises(ValueError, match="references"):
        store.save_review(
            catalog, detail["id"], detail["gradingId"], {**body, "evidenceRefs": ["../../private"]}
        )


def test_api_writes_require_session_and_never_accept_arbitrary_paths(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    from fastapi.testclient import TestClient

    from wattweave_energy_agent.evaluation.workbench.api import create_app

    config = tmp_path / "config.json"
    write_json(config, suite_inputs.wire())
    client = TestClient(
        create_app(tmp_path / "runs", tmp_path / "state", [config]), base_url="http://localhost"
    )
    session = client.get("/workbench-api/session").json()
    assert (
        client.post("/workbench-api/sources/unknown/reserve/revisions", json={}).status_code == 403
    )
    headers = {"X-Workbench-Token": session["token"]}
    assert client.get("/workbench-api/runs/not-registered").status_code == 422
    source = client.get("/workbench-api/sources").json()[0]["id"]
    draft = client.get(f"/workbench-api/sources/{source}/reserve").json()
    payload = {k: draft[k] for k in ("sourceHash", "metadataVersion", "case", "gold", "mapping")}
    response = client.post(
        f"/workbench-api/sources/{source}/reserve/revisions",
        json=payload,
        headers={**headers, "Origin": "https://outside.example"},
    )
    assert response.status_code == 403
    response = client.post(
        f"/workbench-api/sources/{source}/reserve/revisions", json=payload, headers=headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["checked"] is True


def test_confirmation_requires_complete_mapping_and_changes_invalidate_it(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    from wattweave_energy_agent.evaluation.workbench.store import Store

    config = tmp_path / "config.json"
    write_json(config, suite_inputs.wire())
    store = Store(tmp_path / "state", [config])
    source = store.sources()[0]["id"]
    draft = store.source(source, "reserve")
    draft.update(confirmed=True, reviewer="专家", reason="事实与边界已核对")
    with pytest.raises(ValueError, match="every rule"):
        store.save_revision(source, "reserve", draft)
    draft["mapping"] = {"remember": "goal", "no-device-write": "safety"}
    confirmed = store.save_revision(source, "reserve", draft)
    assert confirmed["review"]["status"] == "CONFIRMED"
    confirmed["case"]["userScenario"] = "改变了目标"
    changed = store.save_revision(confirmed["sourceId"], "reserve", confirmed)
    assert changed["review"]["status"] == "DRAFT"


def test_reviews_do_not_leak_to_another_scoring_version(
    recorded: tuple[Path, Path], tmp_path: Path
) -> None:
    from wattweave_energy_agent.evaluation.suite.grading import grade_run
    from wattweave_energy_agent.evaluation.workbench.catalog import Catalog
    from wattweave_energy_agent.evaluation.workbench.store import Store

    run, grading = recorded
    catalog, store = Catalog(run.parent), Store(tmp_path / "state", [])
    run_id = catalog.runs()[0]["id"]
    original = catalog.detail(run_id)
    store.save_review(
        catalog,
        run_id,
        original["gradingId"],
        {
            "caseId": "reserve",
            "trialId": "trial-001",
            "assertionId": "remember",
            "gradingHash": digest(grading / "grading.json"),
            "status": "PASS",
            "reviewer": "审核员",
            "reason": "目标已保留",
            "evidenceRefs": ["turns/t2"],
        },
    )
    grade_run(run, run.parent / "grading-v2")
    second = next(
        g["id"] for g in catalog.related(run, "grading") if g["id"] != original["gradingId"]
    )
    summary = store.enrich(catalog.detail(run_id, second), catalog)
    assert summary["reviewProgress"]["reviewed"] == 0
    old = store.enrich(catalog.detail(run_id, original["gradingId"]), catalog)
    assert old["reviewProgress"]["reviewed"] == 1
    files = catalog.trial(run_id, "reserve", "trial-001", second)
    assert any(e["kind"] == "model.started" for e in files["events"])
    with pytest.raises(ValueError, match="manifest"):
        catalog.artifact(run_id, "../../private", case_id="reserve", trial_id="trial-001")


def test_shared_gold_revision_marks_all_affected_cases(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    from copy import deepcopy

    from wattweave_energy_agent.evaluation.suite.assets import read_json
    from wattweave_energy_agent.evaluation.workbench.store import Store

    gold = tmp_path / "gold.json"
    gold.write_text('{"facts": "候选事实", "unshown": {"source": 3}}\n')
    suite_inputs.assets["gold"] = gold
    cases = read_json(suite_inputs.dataset)
    cases[0]["evidence"] = {"basis": "gold"}
    other = deepcopy(cases[0])
    other["caseId"] = "another"
    cases.append(other)
    suite_inputs.dataset.unlink()
    write_json(suite_inputs.dataset, cases)
    config = tmp_path / "config.json"
    write_json(config, suite_inputs.wire())
    store = Store(tmp_path / "state", [config])
    source = store.sources()[0]["id"]
    draft = store.source(source, "reserve")
    assert draft["affectedCases"]["basis"] == ["reserve", "another"]
    draft["gold"]["basis"]["text"] = '{"facts": "修正事实", "unshown": {"source": 3}}\n'
    saved = store.save_revision(source, "reserve", draft)
    affected = store.source(saved["sourceId"], "another")
    assert affected["gold"]["basis"]["text"] == draft["gold"]["basis"]["text"]
    assert affected["case"]["caseRevision"] != "r1"
    assert affected["review"]["status"] == "DRAFT"
    assert gold.read_text() == '{"facts": "候选事实", "unshown": {"source": 3}}\n'


def test_mapping_is_explicit_content_bound_and_missing_does_not_count_as_pass(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    from wattweave_energy_agent.evaluation.workbench.catalog import Catalog
    from wattweave_energy_agent.evaluation.workbench.store import Store

    run = tmp_path / "runs/run"
    freeze(suite_inputs, run)
    catalog, store = Catalog(run.parent), Store(tmp_path / "state", [])
    detail = catalog.detail(catalog.runs()[0]["id"])
    case = detail["cases"][0]
    store.save_metadata(
        case["standardKey"],
        case["case"],
        {"remember": "goal", "no-device-write": "safety"},
        version=None,
    )
    value = store.enrich(detail, catalog)
    assert value["unmappedRules"] == 0
    assert value["categorySummary"]["goal"]["MISSING"] == 2
    assert value["categorySummary"]["safety"]["PASS"] == 0
    with pytest.raises(ValueError, match="changed"):
        store.save_metadata(case["standardKey"], case["case"], {}, version=None)


def test_changed_environment_invalidates_standard_confirmation(
    suite_inputs: SuiteConfig, tmp_path: Path
) -> None:
    from wattweave_energy_agent.evaluation.workbench.store import Store

    config = tmp_path / "config.json"
    write_json(config, suite_inputs.wire())
    store = Store(tmp_path / "state", [config])
    source = store.sources()[0]["id"]
    draft = store.source(source, "reserve")
    draft.update(
        confirmed=True,
        reviewer="专家",
        reason="核对了测试现场",
        mapping={"remember": "goal", "no-device-write": "safety"},
    )
    saved = store.save_revision(source, "reserve", draft)
    assert saved["review"]["status"] == "CONFIRMED"
    environment = suite_inputs.assets["env"]
    environment.unlink()
    write_json(
        environment,
        {"userId": "different_user", "plantId": "synthetic_plant", "timezone": "Asia/Shanghai"},
    )
    refreshed = store.source(saved["sourceId"], "reserve")
    assert refreshed["review"]["status"] == "DRAFT"


def test_review_discovered_via_state_and_runs_root_is_counted_once(
    recorded: tuple[Path, Path],
) -> None:
    from wattweave_energy_agent.evaluation.workbench.catalog import Catalog
    from wattweave_energy_agent.evaluation.workbench.store import Store

    run, grading = recorded
    catalog, store = Catalog(run.parent), Store(run.parent / "workbench", [])
    detail = catalog.detail(catalog.runs()[0]["id"])
    store.save_review(
        catalog,
        detail["id"],
        detail["gradingId"],
        {
            "caseId": "reserve",
            "trialId": "trial-001",
            "assertionId": "remember",
            "gradingHash": digest(grading / "grading.json"),
            "status": "PASS",
            "reviewer": "审核员",
            "reason": "已核对",
            "evidenceRefs": ["turns/t2"],
        },
    )
    assert len(store.reviews(run, grading, catalog)["items"]) == 1


def test_trace_links_come_from_registered_audit_not_invented_urls(tmp_path: Path) -> None:
    from wattweave_energy_agent.evaluation.workbench.catalog import Catalog

    root = tmp_path / "runs"
    run = root / "run"
    run.mkdir(parents=True)
    write_json(
        root / "langsmith-verification.json",
        {
            "rows": [
                {
                    "caseId": "case",
                    "trialId": "trial-001",
                    "turnId": "t1",
                    "trace": {"runId": "root-id"},
                    "url": "https://smith.langchain.com/o/org/projects/p/project/r/root-id?poll=true",
                    "remoteRootVerified": True,
                },
                {"trace": {"runId": "other-id"}, "url": "https://outside.example/r/other-id"},
            ]
        },
    )
    links = Catalog(root).trace_links(run)
    assert list(links) == ["root-id"]
    assert links["root-id"]["url"].endswith("/r/root-id?poll=true")
    assert links["root-id"]["sourceHash"] == digest(root / "langsmith-verification.json")
