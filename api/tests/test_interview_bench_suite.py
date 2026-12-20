import pytest
from pydantic import ValidationError

from scripts.interview_bench.suite import Case, Group, fingerprint, load_suite


def test_offline_cases_cover_all_levels_and_edge_cases():
    groups = load_suite()
    assert len(groups) == 5
    assert sum(len(g.cases) for g in groups) == 30
    assert sum(g.ladder for g in groups) == 4
    assert sum(bool(g.rubric) for g in groups) == 1
    assert len({g.role for g in groups}) == 4
    assert len(load_suite(("transfer",))) == 2
    assert fingerprint(groups) == fingerprint(load_suite())
    groups[0].cases[0].max_score += 1
    assert fingerprint(groups) != fingerprint(load_suite())


def test_fieldwork_compares_direct_answers_with_repairs_on_unseen_jobs():
    known = load_suite(
        ("backend", "controls", "transfer", "dialogue", "dialogue_holdout", "validation")
    )
    groups = load_suite(("fieldwork",))
    assert len({g.role for g in groups}) == 3
    assert not {g.role for g in groups}.intersection(g.role for g in known)
    for group in groups:
        direct, repair, correction, second = group.cases
        assert [c.expected_turns for c in group.cases] == [0, 1, 1, 2]
        assert all(c.equivalent_to == direct.id for c in (repair, correction, second))


@pytest.mark.parametrize("suite", ["confirmation", "reserve"])
def test_confirmation_keeps_refusals_distinct_from_completed_repairs(suite):
    groups = load_suite((suite,))
    assert len(groups) == 2
    if suite == "reserve":
        assert fingerprint(groups).startswith("9bbc33d611e5")
    other = "reserve" if suite == "confirmation" else "confirmation"
    assert not {g.role for g in groups}.intersection(
        g.role for g in load_suite(("fieldwork", other))
    )
    for group in groups:
        assert sorted(c.expected_turns for c in group.cases) == [0, 1, 1, 1, 2]
        assert len([c for c in group.cases if c.equivalent_to]) == 3
        assert sum(c.max_score < 80 for c in group.cases) == 1


@pytest.mark.parametrize("names", [(), ("backend", "backend"), ("../private",)])
def test_refuse_empty_duplicate_or_unknown_suite(names):
    with pytest.raises(ValueError):
        load_suite(names)


@pytest.mark.parametrize(
    "bad",
    [
        {"min_score": -1},
        {"min_score": 80},
        {"max_score": 101},
        {"answer": "   "},
        {"max_score": True},
        {"followup": True},
        {"targets": ["指标"]},
        {"reply": "参考答案"},
        {"typo": True},
    ],
)
def test_refuse_ambiguous_expectations(bad):
    case = load_suite(("backend",))[0].cases[0]
    with pytest.raises(ValidationError):
        Case.model_validate(case.model_dump() | bad)


def test_invalid_order_weights_and_reference():
    group = load_suite(("backend",))[1].model_dump()
    group["rubric"][0]["weight"] += 1
    with pytest.raises(ValidationError, match="weights"):
        Group.model_validate(group)
    group["rubric"] = []
    group["cases"].reverse()
    with pytest.raises(ValidationError, match="order"):
        Group.model_validate(group)
    group["cases"].reverse()
    group["cases"][0]["equivalent_to"] = "advanced"
    with pytest.raises(ValidationError, match="preceding"):
        Group.model_validate(group)
