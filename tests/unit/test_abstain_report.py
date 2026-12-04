"""Per-rule abstain rate — the metric that makes a rule which CANNOT fire visible.

The whole point of these tests is the LEFT JOIN. A `GROUP BY rule_id` over
eligibility_requirements emits no group for a rule that has never been detected, so the
rules most worth knowing about are exactly the ones such a query cannot show. Every test
here that asserts on a never-fired rule is guarding that.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from boardwatch.eligibility.catalog import RulesCatalog, load_rules
from boardwatch.eligibility.engine import evaluate
from boardwatch.eligibility.facts import Facts, Policy
from boardwatch.reports import abstain
from boardwatch.reports.abstain import DispositionCounts, build_abstain_report

# No override dir exists here, so load_rules falls back to the bundled catalog.
BUNDLED = Path("does-not-exist")

# The two ids D-253 exempted as structurally undecidable, both of which now DECIDE: D-326 gave
# `clearable_required` the `security_clearance.obtainable` bit, and the scoped-years resolver
# rejects a scoped bar the declared total cannot reach.
FORMERLY_EXEMPT = frozenset(
    {"experience_years:scoped_years_minimum", "clearance:clearable_required"}
)

# All four families as blockers, and a one-year near-miss ceiling so a 12-year bar lands
# outside the band and resolves rather than abstaining into it.
_POLICY = Policy(
    families={
        "work_auth": "blocker",
        "experience_years": "blocker",
        "clearance": "blocker",
        "degree": "blocker",
    },
    near_miss_years_ceilings={"experience_years": 1},
)
# (body, can the profile obtain a clearance) — the clearance body is evaluated BOTH ways so the
# rule is shown deciding in each direction, not merely rejecting.
_BODIES = (
    ("Minimum of 12 years of experience in software development.", False),
    ("Must be able to obtain a security clearance.", False),
    ("Must be able to obtain a security clearance.", True),
)


def catalog() -> RulesCatalog:
    return load_rules(BUNDLED)


def rule_ids(cat: RulesCatalog) -> list[str]:
    return [pattern.rule_id for family in cat.families for pattern in family.patterns]


def evaluated_counts(cat: RulesCatalog) -> DispositionCounts:
    """Real rows from `engine.evaluate`, tallied the way the store's GROUP BY hands them over."""
    counts: dict[tuple[str | None, str], int] = {}
    for body, obtainable in _BODIES:
        facts = Facts.model_validate(
            {
                "work_authorization": {
                    "status": "ead_or_similar",
                    "jurisdiction": "us",
                    "needs_sponsorship": True,
                },
                "security_clearance": {
                    "level": "none",
                    "state": "none",
                    "obtainable": obtainable,
                },
                "total_years_experience": 1,
            }
        )
        for item in evaluate(body, facts, _POLICY, cat).requirements:
            key = (item.rule_id, item.disposition)
            counts[key] = counts.get(key, 0) + 1
    return counts


def test_every_catalog_rule_appears_even_with_no_rows() -> None:
    """The keystone requirement: enumeration comes from the catalog, not from the data."""
    cat = catalog()
    report = build_abstain_report(cat, {})

    assert [rule.rule_id for rule in report.rules] == rule_ids(cat)
    assert len(report.rules) == 72  # 71 -> 72: in_authorization_required (D-677); 69 -> 71: the D-651 bare degree bar and its carrier; 57 -> 59: the two months patterns (2026-09-04); 59 -> 60: `labeled_years_minimum` (2026-09-05); 60 -> 62: the two T178 ceilings; 62 -> 64: the two T200 domain range twins; 64 -> 65: the `scoped_years_preferred` carrier (T173); 65 -> 69: the two T221 degree-length patterns and their carriers


def test_a_rule_that_never_fired_has_no_rate_rather_than_zero() -> None:
    """`None` and `0.0` mean opposite things: 'cannot be measured' vs 'never abstains'.

    Folding never-fired into 0% would report a rule that has never once fired as the
    healthiest rule in the catalog.
    """
    cat = catalog()
    fired, never = rule_ids(cat)[0], rule_ids(cat)[1]
    report = build_abstain_report(cat, {(fired, "met"): 3})

    by_id = {rule.rule_id: rule for rule in report.rules}
    assert by_id[never].observed == 0
    assert by_id[never].abstain_rate is None
    assert by_id[fired].abstain_rate == 0.0

    assert [rule.rule_id for rule in report.never_fired] == [
        rid for rid in rule_ids(cat) if rid != fired
    ]


def test_abstain_rate_is_unknown_over_observed() -> None:
    cat = catalog()
    rid = rule_ids(cat)[0]
    report = build_abstain_report(
        cat, {(rid, "met"): 1, (rid, "unmet"): 1, (rid, "unknown"): 2}
    )

    rule = report.rules[0]
    assert (rule.met, rule.unmet, rule.unknown, rule.observed) == (1, 1, 2, 4)
    assert rule.abstain_rate == 0.5


def test_a_rule_that_only_ever_abstains_is_reported_as_fully_abstaining() -> None:
    """The live pathology this metric exists to surface (17 rules, as of 2026-08-06)."""
    cat = catalog()
    always, sometimes = rule_ids(cat)[0], rule_ids(cat)[1]
    report = build_abstain_report(
        cat,
        {(always, "unknown"): 11670, (sometimes, "unknown"): 1, (sometimes, "met"): 1},
    )

    assert [rule.rule_id for rule in report.fully_abstaining] == [always]
    assert report.rules[0].abstain_rate == 1.0


def test_never_fired_is_not_counted_as_fully_abstaining() -> None:
    """Both are broken, but differently: one cannot fire, the other fires and never decides.

    Merging them would hide the never-fired rules inside a number that looks measured.
    """
    cat = catalog()
    report = build_abstain_report(cat, {})

    assert report.fully_abstaining == ()
    assert len(report.never_fired) == 72  # 71 -> 72: in_authorization_required (D-677); 69 -> 71: the D-651 bare degree bar and its carrier; 57 -> 59: the two months patterns (2026-09-04); 59 -> 60: `labeled_years_minimum` (2026-09-05); 60 -> 62: the two T178 ceilings; 62 -> 64: the two T200 domain range twins; 64 -> 65: the `scoped_years_preferred` carrier (T173); 65 -> 69: the two T221 degree-length patterns and their carriers


def test_the_formerly_exempt_rules_decide_and_are_not_flagged_undecidable() -> None:
    """D-326 and the scoped-years resolution made both former exemptions DECIDE.

    `clearance:clearable_required` reads `security_clearance.obtainable` and returns met/unmet
    from the bit; `experience_years:scoped_years_minimum` returns unmet for a scoped bar the
    declared total cannot reach. Rows are taken from a real `engine.evaluate`, not hand-typed,
    so a resolver that goes back to abstaining moves this test rather than sitting behind a
    fixture that agrees with the old behaviour.
    """
    cat = catalog()
    counts = evaluated_counts(cat)
    report = build_abstain_report(cat, counts)

    by_id = {rule.rule_id: rule for rule in report.rules}
    for rule_id in FORMERLY_EXEMPT:
        rule = by_id[rule_id]
        assert rule.unknown == 0, rule_id
        assert rule.met + rule.unmet > 0, rule_id
        assert rule.abstain_rate == 0.0, rule_id
        assert rule.structurally_undecidable is False, rule_id
        assert rule.fully_abstaining is False, rule_id
    # Nothing in the catalog is exempt any more: the renderer's "100% (schema gap)" branch and
    # the summary's "N structurally undecidable" count are both empty.
    assert report.structurally_undecidable == ()


def test_unknown_only_rows_for_the_formerly_exempt_rules_are_actionable() -> None:
    """A rule that CAN decide but abstained on every row is a fixable blind spot.

    While these two ids were exempt, that condition was dropped from the actionable headline —
    the one number the report exists to make true.
    """
    cat = catalog()
    report = build_abstain_report(cat, {(rid, "unknown"): 9 for rid in FORMERLY_EXEMPT})

    fixable = {rule.rule_id for rule in report.fully_abstaining_fixable}
    assert FORMERLY_EXEMPT <= fixable


def test_the_formerly_exempt_rules_with_no_rows_still_read_as_never_fired() -> None:
    """CONTROL, green before and after: zero rows is `None`, never 0% and never a rate."""
    cat = catalog()
    report = build_abstain_report(cat, {})

    by_id = {rule.rule_id: rule for rule in report.rules}
    for rule_id in FORMERLY_EXEMPT:
        assert by_id[rule_id].abstain_rate is None, rule_id
        assert by_id[rule_id].never_fired is True, rule_id


def test_a_structurally_undecidable_member_is_still_reported_apart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CONTROL for D-253's MECHANISM, which outlives its members.

    The allowlist is empty today, so nothing else exercises the branch. Monkeypatching one id
    in keeps the separation under test: a member must stay visible in `fully_abstaining` and
    be withheld from the actionable `fully_abstaining_fixable`.
    """
    cat = catalog()
    member, fixable = rule_ids(cat)[0], rule_ids(cat)[1]
    monkeypatch.setattr(abstain, "STRUCTURALLY_UNDECIDABLE", frozenset({member}))
    report = build_abstain_report(cat, {(member, "unknown"): 4, (fixable, "unknown"): 5})

    by_id = {rule.rule_id: rule for rule in report.rules}
    assert by_id[member].structurally_undecidable is True
    assert by_id[fixable].structurally_undecidable is False
    # Unchanged semantics: both still fire and never decide...
    assert {member, fixable} <= {rule.rule_id for rule in report.fully_abstaining}
    # ...but only the member is bucketed apart and withheld from the actionable count.
    assert [rule.rule_id for rule in report.structurally_undecidable] == [member]
    assert [rule.rule_id for rule in report.fully_abstaining_fixable] == [fixable]


def test_a_rule_id_outside_the_catalog_is_surfaced_not_bucketed() -> None:
    """Closed catalog: an unknown rule_id is a failure, never a new row in the table."""
    cat = catalog()
    report = build_abstain_report(cat, {("ghost:retired_rule", "met"): 7})

    assert report.out_of_catalog == ("ghost:retired_rule",)
    assert all(rule.rule_id != "ghost:retired_rule" for rule in report.rules)


def test_rows_with_no_rule_id_are_their_own_bucket() -> None:
    """NULL rule_id is allowed by the schema; it must not be folded into any real rule."""
    cat = catalog()
    report = build_abstain_report(cat, {(None, "unknown"): 5, (None, "met"): 2})

    assert report.unattributed == 7
    assert report.out_of_catalog == ()
    assert all(rule.observed == 0 for rule in report.rules)


def test_family_is_carried_so_the_report_can_group_without_reparsing() -> None:
    cat = catalog()
    report = build_abstain_report(cat, {})

    for rule in report.rules:
        assert rule.rule_id.startswith(f"{rule.family}:")
    assert {rule.family for rule in report.rules} == {f.id for f in cat.families}


def test_totals_reconcile_to_every_row_handed_in() -> None:
    """B6's reconciliation invariant in miniature: no row may vanish between input and report."""
    cat = catalog()
    known = rule_ids(cat)[0]
    counts = {
        (known, "met"): 3,
        (known, "unknown"): 4,
        ("ghost:retired_rule", "unmet"): 5,
        (None, "unknown"): 6,
    }
    report = build_abstain_report(cat, counts)

    assert report.total_rows == sum(counts.values()) == 18
    assert report.observed_rows == 7
    assert report.out_of_catalog_rows == 5
    assert report.unattributed == 6


def test_an_unrecognised_disposition_still_counts_toward_observed() -> None:
    """Impossible while the DB CHECK holds. Guarded so that widening it cannot silently shrink
    every denominator in the report — a lost row would inflate abstain rates, not just vanish."""
    cat = catalog()
    rid = rule_ids(cat)[0]
    report = build_abstain_report(cat, {(rid, "unknown"): 1, (rid, "not_a_disposition"): 3})

    rule = report.rules[0]
    assert (rule.other, rule.observed) == (3, 4)
    assert rule.abstain_rate == 0.25
    assert report.total_rows == 4


def test_a_family_outside_the_catalog_is_surfaced_as_a_failure() -> None:
    """Closed catalog at the FAMILY level: a disposition observed under a family the catalog
    does not declare is a failure, never a silent new bucket. Distinct from the rule_id
    surfacing, so a report reader learns which VOCABULARY drifted, not only which id."""
    cat = catalog()
    report = build_abstain_report(cat, {("ghost:retired_rule", "met"): 7})

    assert report.out_of_catalog_families == ("ghost",)
    # A catalog family never appears here, and the failure is not folded into any real rule.
    assert all(f not in {f.id for f in cat.families} for f in report.out_of_catalog_families)
    assert all(rule.family != "ghost" for rule in report.rules)


def test_a_bogus_disposition_token_is_surfaced_as_a_failure() -> None:
    """Closed token set: a disposition outside {met, unmet, unknown} — including a stray
    verdict literal like 'eligible' leaking into the disposition column — is surfaced as a
    FAILURE rather than only counted. It still reconciles into `observed`/`total_rows` (the
    denominator invariant one level up), but it is never invisible: the anomaly gets its own
    failure line instead of being quietly absorbed."""
    cat = catalog()
    rid = rule_ids(cat)[0]
    report = build_abstain_report(
        cat, {(rid, "met"): 1, (rid, "eligible"): 2, (rid, "not_a_disposition"): 3}
    )

    assert report.bad_dispositions == ("eligible", "not_a_disposition")
    # Surfaced AND still reconciled — not dropped, not hidden.
    assert report.total_rows == 6
    assert report.rules[0].observed == 6


def test_valid_dispositions_produce_no_bogus_token_failure() -> None:
    """The closed-token guard must not fire on the legitimate vocabulary."""
    cat = catalog()
    rid = rule_ids(cat)[0]
    report = build_abstain_report(
        cat, {(rid, "met"): 1, (rid, "unmet"): 1, (rid, "unknown"): 1}
    )

    assert report.bad_dispositions == ()
    assert report.out_of_catalog_families == ()


def test_skip_family_reports_not_applicable_not_never_fired() -> None:
    import pathlib
    import tempfile

    import yaml

    from boardwatch.eligibility.catalog import bundled_rules_text, load_rules

    doc = yaml.safe_load(bundled_rules_text())
    doc["career_fields"] = ["software", "data"]
    for fam in doc["families"]:
        if fam["id"] == "internship":
            fam["tier"] = "field"
            fam["applies_to"] = ["software"]
    d = pathlib.Path(tempfile.mkdtemp())
    (d / "rules.yaml").write_text(yaml.safe_dump(doc), encoding="utf-8")
    catalog = load_rules(d)
    # internship is skipped for a "data" profile → zero rows → must be not_applicable, not never_fired
    na = frozenset({"internship"})
    report = build_abstain_report(catalog, {}, not_applicable_families=na)
    internship_rules = [r for r in report.rules if r.family == "internship"]
    assert internship_rules and all(r.not_applicable for r in internship_rules)
    assert all(not r.never_fired for r in internship_rules)
    assert all(r.rule_id in {x.rule_id for x in report.not_applicable} for r in internship_rules)
    # a genuinely never-fired family is still never_fired
    assert any(r.never_fired for r in report.rules if r.family != "internship")
