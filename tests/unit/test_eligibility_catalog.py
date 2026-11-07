"""The catalog is a TRUST ROOT: a wrong pattern is a wrong verdict (D-P2-7). Every
malformed shape has its own raise site and its own test, and every raise site names the
offending document so a user editing an override gets a usable message.

The suppressor and cue-consumption tests are POSITIVE CONTROLS against silent drop: the
catalog carries five suppressor kinds plus per-pattern consumed cues and doc-level idioms,
and a loader that quietly modelled only one of them would report green while dropping the
mechanism that keeps a hedge, a company-side subject or a cross-sentence escape from
turning into a wrong verdict. Those are prototype findings 31 and 59; the loader ports
their load-time guards, and each guard has a test beside its positive control."""

import re
from pathlib import Path

import pytest
import yaml

from boardwatch.eligibility.catalog import (
    CATALOG_REVISION,
    CatalogError,
    bundled_rules_text,
    load_rules,
)
from boardwatch.eligibility.facts import Policy


def _write(config_dir: Path, body: str) -> Path:
    config_dir.mkdir(parents=True, exist_ok=True)
    path = config_dir / "rules.yaml"
    path.write_text(body, encoding="utf-8")
    return path


MINIMAL = """
version: 1
negation_cues: ["not"]
families:
  - id: degree
    label: Degree
    tier: profile
    fact: highest_degree
    answer_type: choice
    default_policy: preference
    question: "Highest degree?"
    fields:
      - name: highest_degree
        type: choice
        choices: [none, bachelor]
        ranks: {none: 0, bachelor: 3}
    implies_vocabulary: [degree_required]
    exclusive_groups: []
    patterns:
      - id: bachelor_required
        requiredness: required
        implies: degree_required
        scope: sentence
        required_rank: 3
        requirement_text: "A bachelor's degree is required"
        pattern: "bachelor"
"""


# A family carrying one of every optional pattern member, so the loader is proven to
# COMPILE and CARRY each rather than silently drop it. negation_cues declares the cue this
# pattern consumes and the idiom list is non-empty so cue_idioms is stamped.
MINIMAL_RICH = """
version: 1
negation_cues: ["not", "no"]
negation_cue_idioms:
  - "unless\\\\s+otherwise\\\\s+noted"
families:
  - id: degree
    label: Degree
    tier: profile
    fact: highest_degree
    answer_type: choice
    default_policy: preference
    question: "Highest degree?"
    fields:
      - name: highest_degree
        type: choice
        choices: [none, bachelor]
        ranks: {none: 0, bachelor: 3}
    implies_vocabulary: [degree_required]
    exclusive_groups: []
    patterns:
      - id: bachelor_required
        requiredness: required
        implies: degree_required
        scope: sentence
        required_rank: 3
        requirement_text: "A bachelor's degree is required"
        subject_suppressors:
          - "our team"
        suppressed_by_unit:
          - "or equivalent"
        suppressed_by_sentence:
          - "or an? equivalent"
        suppressed_by_predicate:
          - " may be substituted"
        abstain_by:
          - "or equivalent experience"
        abstain_by_sentence:
          - "or [0-9]+ years"
        abstain_by_adjacent:
          - "may be substituted"
        consumes_cues: ["no"]
        pattern: "bachelor"
"""


def test_the_bundled_catalog_loads(tmp_path: Path) -> None:
    catalog = load_rules(tmp_path / "no-override")
    assert catalog.source == "bundled"
    assert [f.id for f in catalog.families] == [
        "work_auth", "experience_years", "clearance", "degree",
        "contract_not_fte", "internship", "student_status",
    ]
    # E6: 26 -> 27, `don’t` with the typographic apostrophe (U+2019).
    assert len(catalog.negation_cues) == 27
    # 2026-09-04: 57 -> 59. `total_months_minimum` and `scoped_months_minimum`: every pattern
    # above them requires `years?`, so a bar stated in months wrote no row at all.
    # 2026-09-05: 59 -> 60. `labeled_years_minimum`: every pattern above it reads left to right
    # from the NUMBER, so "Experience Required: 3 to 5 years" -- the noun first, nothing after
    # the count -- gave none of them a tail to anchor on and wrote no row at all.
    # T178: 60 -> 62. `total_years_maximum` and `scoped_years_maximum`, the ceiling readings an
    # upper-bound cue carries a minimum bar into.
    # T200: 62 -> 64. `domain_range_years_minimum` and `domain_list_range_years_minimum`, the
    # range twins of the two domain patterns, which read a digit range's low end.
    # T173: 64 -> 65. `scoped_years_preferred`, a regex-less carrier: a hedged scoped bar has no
    # preferred wording, so it wrote no row at all.
    # T221: 65 -> 69. `bachelor_length_or_equivalent_required` and `associate_length_or_equivalent_required`,
    # a degree's length before its `or equivalent` read as the degree bar it is, and their two carriers.
    # D-651: 69 -> 71. `bachelor_in_field_listed`, the bare list-item degree bar whose marker is its
    # heading, and `bachelor_in_field_listed_preferred`, the carrier its hedge writes.
    assert sum(len(f.patterns) for f in catalog.families) == 72


def test_the_bundled_catalog_carries_every_suppressor_kind(tmp_path: Path) -> None:
    """A loader that modelled only one suppressor kind would load GREEN and silently
    drop the rest, which is prototype finding 31's silent class. Census the loaded
    catalog against the reviewed artifact so a dropped kind fails here, not at resolve
    time (D-P2-7)."""
    catalog = load_rules(tmp_path / "no-override")
    patterns = [p for f in catalog.families for p in f.patterns]
    census = {
        "suppressed_by_unit": sum(bool(p.suppressed_by_unit) for p in patterns),
        "suppressed_by_sentence": sum(bool(p.suppressed_by_sentence) for p in patterns),
        "suppressed_by_predicate": sum(bool(p.suppressed_by_predicate) for p in patterns),
        "subject_suppressors": sum(bool(p.subject_suppressors) for p in patterns),
        "abstain_by": sum(bool(p.abstain_by) for p in patterns),
        "abstain_by_sentence": sum(bool(p.abstain_by_sentence) for p in patterns),
        "abstain_by_adjacent": sum(bool(p.abstain_by_adjacent) for p in patterns),
        "jurisdiction_map": sum(bool(p.jurisdiction_map) for p in patterns),
        "consumes_cues": sum(bool(p.consumes_cues) for p in patterns),
    }
    assert census == {
        # P9 added two CLAUSE-scoped stand-downs (the benign `customer/government/... contract`
        # noun, and the internship family's three-entry list) and two SENTENCE-scoped ones.
        # The scope split is deliberate: a refusal to engage contractors sits in a different
        # clause of the same sentence ("we are not able to ... or employ corp-to-corp"), which
        # a clause-scoped suppressor cannot see, so it lives on suppressed_by_sentence.
        # 2026-08-30 audit: +3 unit and +1 sentence. `clearable_leveled_required`,
        # `domain_list_years_minimum` and `domain_years_minimum` each carry a hedge list, and
        # `us_citizen_standalone_required` carries the sentence-scoped stand-down that keeps the
        # `U.S. Citizenship and Immigration Services` E-Verify boilerplate out.
        # 2026-09-04: +2, one per months pattern. A months bar is exactly as vulnerable to a
        # hedge as its years twin, and both also carry the `count as` conversion-note guard.
        # 2026-09-05: +1, `labeled_years_minimum`. "Experience Preferred: 5 years" is the
        # labelled block's own hedge, and it must stand the bar down like any other.
        # T200: +2, the two domain range twins, which carry their siblings' suppressors.
        # T221: +2, the two degree-length patterns' hedge lists.
        # D-651: +1, `bachelor_in_field_listed`'s hedge list.
        "suppressed_by_unit": 26,
        # 2026-09-22 (T157): +13 sentence, one per experience pattern carrying
        # `company_side_years`. That anchor reaches only a subject BEFORE the bar;
        # `company_tenure_after_bar` is its narrow after-span complement.
        # T200: +2, the domain range twins.
        # D-651: +1, `bachelor_in_field_listed`'s alternative and who-may-apply stand-downs.
        "suppressed_by_sentence": 21,
        # T201: one per experience pattern carrying `company_tenure_after_bar`, the same set. A
        # credit or substitution rule whose subject is the bar ("One year of experience will be
        # credited ...") is matched at the span's end, which a sentence scope cannot express.
        # T200: +2, the domain range twins.
        "suppressed_by_predicate": 15,
        # P9 added three BEFORE-ONLY subject suppressors. Direction is the discriminator for
        # all three: a staffing word before a contract trigger says whose contract it is, and
        # an ownership verb before an internship mention says the JD runs the programme. The
        # same words AFTER the trigger are ordinary prose in a genuine posting.
        # `scoped_years_activity` carries both a subject suppressor and a unit one: an activity
        # gerund is exactly as vulnerable to the company's own tenure ("Our engineers have 30
        # years working with ...") and to a hedge as the noun forms it sits beside.
        # 2026-08-30 audit: +3, one per new pattern that can be fooled by company-side prose --
        # the two years siblings and the clearance one. A recall pattern inherits its twin's
        # exposure to "Our engineers have 30 years ..." the moment it widens the twin's reach.
        # 2026-09-04: +2, one per months pattern -- "Our team has 30 months of experience" is
        # the same company-side prose the years twins are guarded against.
        # 2026-09-05: +1, `labeled_years_minimum` inherits the same exposure to "Our team has
        # 25 years of experience" as every other pattern in the family.
        # T200: +2, the domain range twins.
        "subject_suppressors": 30,
        # 7 on the degree family (degree_equivalence) + 2 on the experience family
        # (degree_alternative_to_years, D-073): a degree-gated disjunctive alternative makes
        # the years bar abstain, not resolve unmet.
        #
        # 2026-09-04: +1, `total_months_minimum` inherits its years twin's degree-disjunction
        # abstain. (The regex names `years?`, so it is inert on a months sentence today; it is
        # carried so the two arms cannot drift when that regex is widened.)
        #
        # 2026-09-05: +1, `labeled_years_minimum` implies `total_years_minimum`, so it carries
        # that value's degree-disjunction abstain rather than deciding where its twin abstains.
        "abstain_by": 0,
        # The SAME regex as two of those nine, at a different SCOPE, on the six
        # scoped/domain minimum patterns. The owner ruled that the `or` in
        # "a Bachelor's OR N years of X experience" clears the bar it joins, and the word
        # `or` is also what bounds the ruling -- a disjunction in ANOTHER sentence waives
        # nothing, which is his separate earlier ruling and 7 postings' worth of behaviour.
        # Two scopes because one cannot express both answers.
        # 2026-09-04: +1, `scoped_months_minimum`, same sentence-scoped form as the six
        # scoped/domain years patterns it mirrors.
        # T200: +2, the domain range twins.
        # E6: +1, `graduation_window_required`. "..., or graduated within the last 24 months"
        # opens the window for recent graduates in its own sentence only.
        "abstain_by_sentence": 10,
        # T104/D-531: ALL ELEVEN document-scoped escapes moved here, so `abstain_by` above is
        # now ZERO -- the field stays in the loader for an override, but no bundled pattern
        # uses it. The pair must move together: an `abstain_by` that climbs off 0 means a new
        # pattern took the UNBOUNDED reach that finding 4 exists to remove.
        # D-651: +1, `bachelor_in_field_listed` carries the degree equivalence escape.
        "abstain_by_adjacent": 12,
        "jurisdiction_map": 2,
        "consumes_cues": 3,
    }
    # The doc-level idioms are stamped identically onto every pattern (prototype's
    # split-brain note: they ride on the pattern, not a module global).
    # 2026-09-04: 3 -> 4. `(no|not) (less|fewer) than` is a comparative FLOOR, and the bare
    # cue inside it used to delete the bar it introduces.
    assert all(len(p.cue_idioms) == 4 for p in patterns)


def test_an_override_wins_and_is_labelled(tmp_path: Path) -> None:
    _write(tmp_path, MINIMAL)
    catalog = load_rules(tmp_path)
    assert catalog.source == "override"
    assert [f.id for f in catalog.families] == ["degree"]


def test_optional_pattern_members_are_compiled_and_carried(tmp_path: Path) -> None:
    """Every suppressor list becomes a tuple of compiled patterns, consumes_cues a tuple
    of strings, cue_idioms a tuple of compiled idioms, and the absent kinds stay empty."""
    _write(tmp_path, MINIMAL_RICH)
    pattern = load_rules(tmp_path).family("degree").patterns[0]
    for carried in (
        pattern.subject_suppressors,
        pattern.suppressed_by_unit,
        pattern.suppressed_by_sentence,
        pattern.suppressed_by_predicate,
        pattern.abstain_by,
        pattern.abstain_by_sentence,
        pattern.abstain_by_adjacent,
        pattern.cue_idioms,
    ):
        assert len(carried) == 1
        assert isinstance(carried[0], re.Pattern)
    assert pattern.consumes_cues == ("no",)
    assert pattern.suppressed_by == ()
    assert pattern.jurisdiction_map == {}


def test_the_version_is_stable_and_content_addressed(tmp_path: Path) -> None:
    first = load_rules(tmp_path / "a").version
    assert first == load_rules(tmp_path / "b").version
    assert len(first) == 64


def test_reformatting_does_not_change_the_version(tmp_path: Path) -> None:
    """The version hashes the CANONICAL parsed document, so indentation and key order
    never matter, exactly as extract/taxonomy.py:95-103 does it."""
    _write(tmp_path / "one", MINIMAL)
    reordered = MINIMAL.replace(
        'version: 1\nnegation_cues: ["not"]', 'negation_cues: ["not"]\nversion: 1'
    )
    _write(tmp_path / "two", reordered)
    assert load_rules(tmp_path / "one").version == load_rules(tmp_path / "two").version


def test_content_changes_the_version(tmp_path: Path) -> None:
    _write(tmp_path / "one", MINIMAL)
    _write(tmp_path / "two", MINIMAL.replace('pattern: "bachelor"', 'pattern: "masters"'))
    assert load_rules(tmp_path / "one").version != load_rules(tmp_path / "two").version


def test_rule_ids_are_composite(tmp_path: Path) -> None:
    """rule_id carries family and pattern, because eligibility_requirements has NO
    family column and requirement identity must survive without one (D-P2-17)."""
    catalog = load_rules(tmp_path)
    pattern = catalog.family("degree").patterns[0]
    assert pattern.rule_id == f"degree:{pattern.id}"
    assert catalog.pattern_for(pattern.rule_id) is pattern
    assert catalog.pattern_for("degree:no_such_pattern") is None
    assert catalog.pattern_for("malformed") is None


def test_the_policy_map_is_materialised_from_catalog_defaults(tmp_path: Path) -> None:
    """An empty stored policy and a fully written one must not be two fingerprints for
    identical behaviour (D-P2-2, spec §4.1)."""
    catalog = load_rules(tmp_path)
    materialised = catalog.materialised_policy(Policy())
    assert set(materialised) == {f.id for f in catalog.families}
    # TWO families ship `blocker`, and they do so for OPPOSITE reasons. `work_auth` is the
    # canonical hard stop (D-035). `student_status` ships blocker so that it ABSTAINS
    # (D-438): severity is per-family, so a `preference` row leaves `engine.blocking()` and
    # the verdict falls through to `eligible` -- measured, an enrolment requirement read
    # `uncertain` before that family existed and `eligible` after, for a profile declaring
    # nothing. Its fact is optional and an absent fact resolves UNKNOWN, never UNMET, so the
    # blocker default cannot reject an owner who has not opted in.
    #
    # The set is pinned as a LITERAL rather than derived, so a THIRD family acquiring a
    # blocker default has to be argued for here rather than arriving silently.
    blockers = {f for f, v in materialised.items() if v == "blocker"}
    assert blockers == {"work_auth", "student_status"}
    assert {v for f, v in materialised.items() if f not in blockers} == {"preference"}
    overridden = catalog.materialised_policy(Policy(families={"degree": "blocker"}))
    assert overridden["degree"] == "blocker"
    assert overridden["clearance"] == "preference"
    # a stored family the catalog no longer declares is ignored, never crashed on
    stale = catalog.materialised_policy(Policy(families={"gone": "blocker"}))
    assert "gone" not in stale


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("::: not yaml :::", "invalid YAML"),
        ("version: 1\n", "'families' must be a non-empty list"),
        ('version: 1\nnegation_cues: ["not"]\nfamilies:\n  - just a string\n',
         "must be mappings"),
        (MINIMAL + MINIMAL.split("families:")[1], "duplicate family id"),
        (MINIMAL.replace("    fact: highest_degree\n", ""), "missing 'fact'"),
        (MINIMAL.replace("    answer_type: choice\n", ""), "missing 'answer_type'"),
        (MINIMAL.replace("        choices: [none, bachelor]\n", ""), "declares no 'choices'"),
        (MINIMAL.replace("implies: degree_required", "implies: not_in_vocabulary"),
         "outside the family's declared vocabulary"),
        (MINIMAL.replace("exclusive_groups: []", "exclusive_groups: oops"),
         "'exclusive_groups' must be a list"),
        (MINIMAL.replace("exclusive_groups: []", "exclusive_groups: [[degree_required]]"),
         "fewer than 2 members"),
        (MINIMAL.replace("exclusive_groups: []",
                         "exclusive_groups: [[degree_required, nope]]"),
         "outside the family's declared vocabulary"),
        (MINIMAL.replace("scope: sentence", "scope: paragraph"), "unknown scope"),
        (MINIMAL.replace('pattern: "bachelor"', 'pattern: "([unclosed"'), "does not compile"),
        (MINIMAL.replace("ranks: {none: 0, bachelor: 3}", "ranks: {none: 0, doctorate: 5}"),
         "ranks a value that is not a choice"),
        (MINIMAL.replace("      - id: bachelor_required", "      - id: dup") +
         "      - id: dup\n        requiredness: required\n        implies: degree_required\n"
         "        scope: sentence\n        requirement_text: x\n        pattern: y\n",
         "duplicate pattern id"),
        (MINIMAL[:MINIMAL.index("    patterns:")] + "    patterns: []\n",
         "declares no patterns"),
        (MINIMAL.replace("requiredness: required", "requiredness: essential"),
         "unknown requiredness"),
        (MINIMAL.replace("default_policy: preference", "default_policy: sometimes"),
         "unknown default_policy"),
        # A bare string is iterable, so `subject_suppressors: "our team"` would compile a
        # regex per CHARACTER, one of them " ", which matches every unit. Prototype finding
        # 31: reject it at load rather than let the family stop producing rows in silence.
        (MINIMAL.replace('        pattern: "bachelor"',
                         '        subject_suppressors: "our team"\n        pattern: "bachelor"'),
         "must be a list"),
        (MINIMAL.replace('        pattern: "bachelor"',
                         '        abstain_by: ["([bad"]\n        pattern: "bachelor"'),
         "does not compile"),
        # Prototype finding 59: a cue this pattern claims to consume must be a DECLARED
        # negation cue, or the cue-inside guard would never have dropped anything for it.
        (MINIMAL.replace('        pattern: "bachelor"',
                         '        consumes_cues: ["never"]\n        pattern: "bachelor"'),
         "not a declared negation cue"),
        # Unquoted `no` is a YAML 1.1 boolean, the exact shape of finding 59: it arrives as
        # False, str(False) is "False", and the guard silently consumes nothing.
        (MINIMAL.replace('        pattern: "bachelor"',
                         '        consumes_cues: [no]\n        pattern: "bachelor"'),
         "QUOTE it"),
        (MINIMAL.replace('negation_cues: ["not"]',
                         'negation_cues: ["not"]\nnegation_cue_idioms: "boom"'),
         "must be a list"),
        # A root negation_cue that is a YAML 1.1 boolean is finding 59's silent class one
        # level up: unquoted `no` arrives as False, str(False) is "False", the `no` cue is
        # never matched, and a negated requirement survives as a false `ineligible`.
        (MINIMAL.replace('negation_cues: ["not"]', 'negation_cues: [no]'), "QUOTE it"),
        # A custom override can declare a family that no resolver serves, or whose fact is
        # absent from Facts; without the forward check the first command to touch it dies with
        # a raw AttributeError/RegistryError. Both must fail cleanly at load instead.
        (MINIMAL.replace("id: degree", "id: made_up"), "no resolver"),
        (MINIMAL.replace("fact: highest_degree", "fact: not_a_field"), "not a field on Facts"),
    ],
)
def test_each_malformed_shape_has_its_own_raise_site(
    tmp_path: Path, mutation: str, message: str
) -> None:
    _write(tmp_path, mutation)
    with pytest.raises(CatalogError) as exc:
        load_rules(tmp_path)
    assert message in str(exc.value)
    assert "rules.yaml" in str(exc.value)  # the message names the offending document


def test_a_season_outside_the_closed_vocabulary_is_refused_at_load(tmp_path: Path) -> None:
    """The resolver reads a posting's season word straight against the table's keys, so a key
    the catalog did not declare would be a bucket invented at load, and a misspelt one a season
    no posting could ever match (T182 review)."""
    body = bundled_rules_text().replace(
        "        summer: [6, 8]\n", "        summer: [6, 8]\n        monsoon: [6, 8]\n", 1
    )
    assert "monsoon" in body
    _write(tmp_path, body)
    with pytest.raises(CatalogError, match="unknown season 'monsoon'"):
        load_rules(tmp_path)


def test_a_structured_family_needs_at_least_two_fields(tmp_path: Path) -> None:
    _write(tmp_path, MINIMAL.replace("answer_type: choice", "answer_type: structured"))
    with pytest.raises(CatalogError, match="structured"):
        load_rules(tmp_path)


def test_a_scalar_family_field_type_must_match_the_answer_type(tmp_path: Path) -> None:
    _write(tmp_path, MINIMAL.replace("        type: choice", "        type: int"))
    with pytest.raises(CatalogError, match="answer_type"):
        load_rules(tmp_path)


def test_an_exclusive_implies_value_may_not_appear_in_two_groups(tmp_path: Path) -> None:
    """Overlap would make the conflict rewrite order-dependent, and order dependence is
    how a shape rule becomes a semantic rule (spec §4.4 stage 1)."""
    body = MINIMAL.replace(
        "implies_vocabulary: [degree_required]",
        "implies_vocabulary: [degree_required, a, b]",
    ).replace(
        "exclusive_groups: []",
        "exclusive_groups: [[degree_required, a], [degree_required, b]]",
    )
    _write(tmp_path, body)
    with pytest.raises(CatalogError, match="more than one group"):
        load_rules(tmp_path)


def test_refinement_groups_parse_as_a_second_group_kind(tmp_path: Path) -> None:
    """Without the new loader field, a refinement group is silently unavailable to the
    engine, so parallel experience bars would retain exclusive-group semantics."""
    body = MINIMAL.replace(
        "implies_vocabulary: [degree_required]",
        "implies_vocabulary: [degree_required, related_degree_required]",
    ).replace(
        "    exclusive_groups: []\n",
        "    refinement_groups: [[degree_required, related_degree_required]]\n",
    )
    _write(tmp_path, body)
    catalog = load_rules(tmp_path)
    assert catalog.family("degree").exclusive_groups == ()
    assert catalog.family("degree").refinement_groups == (
        frozenset({"degree_required", "related_degree_required"}),
    )


def test_a_group_member_cannot_be_both_exclusive_and_refinement(tmp_path: Path) -> None:
    """Without the cross-kind guard, applying the two rewrites in the other order can
    change which rationale wins for the same row."""
    body = MINIMAL.replace(
        "implies_vocabulary: [degree_required]",
        "implies_vocabulary: [degree_required, related_degree_required]",
    ).replace(
        "    exclusive_groups: []\n",
        "    exclusive_groups: [[degree_required, related_degree_required]]\n"
        "    refinement_groups: [[degree_required, related_degree_required]]\n",
    )
    _write(tmp_path, body)
    with pytest.raises(CatalogError, match="order-dependent"):
        load_rules(tmp_path)


def test_a_family_omitting_both_group_kinds_loads_empty_groups(tmp_path: Path) -> None:
    """Without absent-block defaults for both kinds, existing families that need no
    grouping stop loading when refinement_groups is introduced."""
    _write(tmp_path, MINIMAL.replace("    exclusive_groups: []\n", ""))
    catalog = load_rules(tmp_path)
    family = catalog.family("degree")
    assert family.exclusive_groups == ()
    assert family.refinement_groups == ()


_STUDY = """
    fields_of_study:
      - id: computer_science
        surfaces: ["computer\\\\s+science"]
      - id: software_engineering
        surfaces: ["software\\\\s+engineering"]
      - id: nursing
        surfaces: ["nursing"]
    related_fields_of_study: [[computer_science, software_engineering]]
    related_field_escapes: ["or\\\\s+a\\\\s+related\\\\s+field"]
"""


def _with_study(body: str = _STUDY) -> str:
    return MINIMAL.replace("    exclusive_groups: []\n", "    exclusive_groups: []" + body)


def test_the_bundled_catalog_carries_the_field_of_study_vocabulary(tmp_path: Path) -> None:
    """A POSITIVE CONTROL against silent drop, the same shape as the suppressor census: a
    loader that stopped carrying the vocabulary, the partition or the escapes would report
    green while every in-field row abstained forever, which raises nothing."""
    catalog = load_rules(tmp_path / "no-override")
    degree = catalog.family("degree")
    ids = [spec.id for spec in degree.fields_of_study]
    assert len(ids) == 31
    assert len(set(ids)) == len(ids)
    assert all(spec.surfaces for spec in degree.fields_of_study)
    assert len(degree.related_fields_of_study) == 6
    grouped = [member for group in degree.related_fields_of_study for member in group]
    assert set(grouped) <= set(ids)
    assert len(grouped) == len(set(grouped))  # the partition is disjoint
    assert len(degree.related_field_escapes) == 3
    # The CLI validates what a user types against this view, so it has to see the same set.
    assert [spec.id for spec in catalog.fields_of_study] == ids


def test_a_field_of_study_with_no_surfaces_is_rejected(tmp_path: Path) -> None:
    """An id nothing can match is an answer a user could store that no posting could ever
    name: a permanent abstain with nothing raised."""
    _write(tmp_path, _with_study(_STUDY.replace('surfaces: ["nursing"]', "surfaces: []")))
    with pytest.raises(CatalogError, match="declares no 'surfaces'"):
        load_rules(tmp_path)


def test_a_duplicate_field_of_study_is_rejected(tmp_path: Path) -> None:
    _write(tmp_path, _with_study(_STUDY.replace("id: nursing", "id: computer_science")))
    with pytest.raises(CatalogError, match="duplicate field of study"):
        load_rules(tmp_path)


def test_a_related_group_member_outside_the_vocabulary_is_rejected(tmp_path: Path) -> None:
    """A typo in the partition is a relation that can never fire, which is indistinguishable
    from having declared no relation at all."""
    _write(tmp_path, _with_study(
        _STUDY.replace("[[computer_science, software_engineering]]", "[[computer_science, sofware]]")
    ))
    with pytest.raises(CatalogError, match="related fields group member"):
        load_rules(tmp_path)


def test_a_field_of_study_in_two_related_groups_is_rejected(tmp_path: Path) -> None:
    """Relatedness must not depend on which group is consulted first."""
    _write(tmp_path, _with_study(_STUDY.replace(
        "related_fields_of_study: [[computer_science, software_engineering]]",
        "related_fields_of_study: [[computer_science, software_engineering], "
        "[computer_science, nursing]]",
    )))
    with pytest.raises(CatalogError, match="more than one group"):
        load_rules(tmp_path)


def test_a_bare_string_surface_list_is_rejected(tmp_path: Path) -> None:
    """Prototype finding 31's silent class: a bare string is iterable, so it would compile
    one regex per character and a space would match every phrase."""
    _write(tmp_path, _with_study(_STUDY.replace('surfaces: ["nursing"]', "surfaces: nursing")))
    with pytest.raises(CatalogError, match="surfaces must be a list"):
        load_rules(tmp_path)


def test_a_family_declaring_no_fields_of_study_carries_empty_ones(tmp_path: Path) -> None:
    """A partial override that omits the block must load, not fail: the family then resolves
    every in-field row to `unknown`, which is the safe direction."""
    _write(tmp_path, MINIMAL)
    degree = load_rules(tmp_path).family("degree")
    assert degree.fields_of_study == ()
    assert degree.related_fields_of_study == ()
    assert degree.related_field_escapes == ()


def test_family_missing_tier_is_rejected(tmp_path: Path) -> None:
    body = MINIMAL.replace("    tier: profile\n", "")  # drop the tier line
    _write(tmp_path, body)
    with pytest.raises(CatalogError, match="tier"):
        load_rules(tmp_path)


def test_family_unknown_tier_is_rejected(tmp_path: Path) -> None:
    _write(tmp_path, MINIMAL.replace("tier: profile", "tier: galaxy"))
    with pytest.raises(CatalogError, match="unknown tier"):
        load_rules(tmp_path)


def test_field_tier_family_without_applies_to_is_rejected(tmp_path: Path) -> None:
    body = MINIMAL.replace("tier: profile", "tier: field")  # field tier, no applies_to
    _write(tmp_path, body + "\ncareer_fields: [software]\n")
    with pytest.raises(CatalogError, match="applies_to"):
        load_rules(tmp_path)


def test_non_field_tier_family_with_applies_to_is_rejected(tmp_path: Path) -> None:
    body = MINIMAL.replace(
        "tier: profile", "tier: profile\n    applies_to: [software]"
    )
    _write(tmp_path, body + "\ncareer_fields: [software]\n")
    with pytest.raises(CatalogError, match="only a field-tier family"):
        load_rules(tmp_path)


def test_applies_to_outside_career_fields_is_rejected(tmp_path: Path) -> None:
    body = MINIMAL.replace(
        "tier: profile", "tier: field\n    applies_to: [nursing]"
    )
    _write(tmp_path, body + "\ncareer_fields: [software]\n")
    with pytest.raises(CatalogError, match="career_fields"):
        load_rules(tmp_path)


def test_career_fields_with_blank_or_duplicate_is_rejected(tmp_path: Path) -> None:
    _write(tmp_path, MINIMAL + "\ncareer_fields: [software, software]\n")
    with pytest.raises(CatalogError, match="duplicate entry"):
        load_rules(tmp_path)
    _write(tmp_path, MINIMAL + '\ncareer_fields: ["", software]\n')
    with pytest.raises(CatalogError, match="blank entry"):
        load_rules(tmp_path)


def test_career_fields_with_a_non_string_entry_is_rejected(tmp_path: Path) -> None:
    """Prototype finding 59's class, in the newest list: an unquoted `no` is a YAML 1.1
    boolean, so a coercing parser would admit the career field "False" and the user could
    then never type a value that matches the closed vocabulary."""
    _write(tmp_path, MINIMAL + "\ncareer_fields: [software, no]\n")
    with pytest.raises(CatalogError, match="career_fields entry"):
        load_rules(tmp_path)


def test_applies_to_with_a_non_string_entry_is_rejected(tmp_path: Path) -> None:
    """The same coercion on the other new list. Without the guard the entry becomes
    "False", which is outside career_fields, so the failure surfaces as a confusing
    membership error about a value nobody wrote."""
    body = MINIMAL.replace("tier: profile", "tier: field\n    applies_to: [software, no]")
    _write(tmp_path, body + "\ncareer_fields: [software]\n")
    with pytest.raises(CatalogError, match="applies_to entry"):
        load_rules(tmp_path)


def test_bundled_families_are_all_profile_tier(tmp_path: Path) -> None:
    catalog = load_rules(tmp_path / "no-override")  # bundled
    assert {f.tier for f in catalog.families} == {"profile"}
    assert catalog.career_fields == frozenset({"software"})


def test_the_bundled_text_is_readable_without_a_config_dir() -> None:
    assert "families:" in bundled_rules_text()
    assert CATALOG_REVISION == 2


# `load_rules` caches the parsed catalog on the file's text (T229). The pipeline calls it about
# 18 times per run, and each parse of the bundled 210 KB file cost 55 ms in pure Python.


def _count_parses(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Count the override parses: an override goes through plain `yaml.safe_load`."""
    parsed: list[str] = []
    real = yaml.safe_load

    def counting(text: str) -> object:
        parsed.append(text)
        return real(text)

    monkeypatch.setattr(yaml, "safe_load", counting)
    return parsed


def test_the_same_text_is_parsed_once_and_loads_equal_catalogs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parsed = _count_parses(monkeypatch)
    _write(tmp_path, MINIMAL)
    first, second = load_rules(tmp_path), load_rules(tmp_path)
    assert first == second
    assert len(parsed) == 1


def test_an_edited_override_is_read_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    parsed = _count_parses(monkeypatch)
    _write(tmp_path, MINIMAL)
    assert load_rules(tmp_path).family("degree").label == "Degree"
    _write(tmp_path, MINIMAL.replace("label: Degree", "label: Schooling"))
    assert load_rules(tmp_path).family("degree").label == "Schooling"
    assert len(parsed) == 2


def test_a_caller_writing_into_its_catalog_cannot_change_the_next_callers(
    tmp_path: Path,
) -> None:
    _write(tmp_path, MINIMAL)
    first = load_rules(tmp_path)
    first.family("degree").ranks["bachelor"] = 99
    object.__setattr__(first, "negation_cues", ("poisoned",))
    second = load_rules(tmp_path)
    assert second.family("degree").ranks == {"none": 0, "bachelor": 3}
    assert second.negation_cues == ("not",)


def test_the_bundled_catalogs_dicts_are_not_shared_between_callers(tmp_path: Path) -> None:
    first = load_rules(tmp_path)
    for family in first.families:
        for table in family.season_months_by_hemisphere.values():
            table.clear()
        for pattern in family.patterns:
            pattern.jurisdiction_map.clear()
    second = load_rules(tmp_path)
    assert any(family.season_months_by_hemisphere for family in second.families)
    assert any(p.jurisdiction_map for family in second.families for p in family.patterns)
    assert all(
        not table
        for family in first.families
        for table in family.season_months_by_hemisphere.values()
    )


def test_a_cached_catalog_is_still_checked_against_the_resolver_registry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wiring check reads the registry, not the text, so it must run on a cache hit too."""
    from boardwatch.eligibility import resolve

    _write(tmp_path, MINIMAL)
    load_rules(tmp_path)
    monkeypatch.delitem(resolve._REGISTRY, "degree")
    with pytest.raises(CatalogError, match="family 'degree' has no resolver"):
        load_rules(tmp_path)
