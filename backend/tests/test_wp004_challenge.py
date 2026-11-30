"""The second reader's challenge of the checklist (work package 004): behind its own switch, off by default, and then the attack
prompt is main's word for word. Invented values only."""

from __future__ import annotations

from app.aim_review import prompts as P
from app.aim_review import updates
from app.config import settings


def test_off_by_default_and_the_method_version_is_mains(monkeypatch):
    assert settings.aim_challenge_enabled is False and updates.challenge() is False
    plain = updates.checklist_method()
    monkeypatch.setattr(settings, "aim_challenge_enabled", True)
    assert updates.challenge() is True
    assert (
        updates.checklist_method() == plain + "+challenge"
    )  # a checklist built without the challenge is not reused


def test_the_challenge_prompt_is_the_attack_prompt_plus_the_four_duties_and_names_no_equipment_or_standard():
    assert P.ATTACK_TASK in (P.ATTACK_TASK,) and P.ATTACK_CHALLENGE not in P.ATTACK_TASK
    assert (
        P.ATTACK_TASK_CHALLENGE.replace(";" + P.ATTACK_CHALLENGE + "\n", ". ")
        == P.ATTACK_TASK
    )
    for duty in (
        "UNCOVERED REQUIREMENTS",
        "RELATIONS",
        "EXCEPTIONS",
        "Do not agree by silence",
        "Never remove an item because",
    ):
        assert duty in P.ATTACK_CHALLENGE
    # every placeholder of the attack prompt is still there, once
    for name in (
        "%(identity)s",
        "%(kinds)s",
        "%(items)s",
        "%(not_held)s",
        "%(books)s",
        "%(material)s",
    ):
        assert P.ATTACK_TASK_CHALLENGE.count(name) == P.ATTACK_TASK.count(name) == 1
    for word in (
        "valve",
        "pump",
        "vessel",
        "API",
        "ASME",
        "SAES",
        "ISO ",
    ):  # general: no equipment, no standard
        assert word not in P.ATTACK_CHALLENGE
