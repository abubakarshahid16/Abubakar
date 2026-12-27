"""A kept e-mail is found after the data folder moved to another computer (27 Dec 2026: 126 of 126 references held the old Mac's full
path; without the e-mail a reply loses the Message-ID and does not join the contractor's thread)."""

from __future__ import annotations

import hashlib

import pytest

from app import stored_paths, technical_query_eml
from app.config import settings

RAW = b"From: ann@contractor.test\r\nMessage-ID: <kept-1@mail.example.com>\r\nSubject: x\r\n\r\nWords."
SHA = hashlib.sha256(RAW).hexdigest()
OLD = f"/Users/someone/old/backend/data/technical_query_mail/{SHA}.eml"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    made = settings.data_dir / "technical_query_mail"
    made.mkdir(parents=True)
    return made


@pytest.mark.parametrize(
    "ref",
    [
        OLD,
        OLD.replace("/", "\\").replace("\\Users", "D:\\Users"),
        f"technical_query_mail/{SHA}.eml",
    ],
    ids=["other Mac", "Windows", "relative"],
)
def test_the_mail_is_found_by_its_name_in_the_moved_folder(folder, ref):
    kept = folder / f"{SHA}.eml"
    kept.write_bytes(RAW)
    assert stored_paths.stored_mail(ref) == kept.resolve()
    assert (
        technical_query_eml._stored_message_id(
            {"raw_storage_ref": ref, "raw_message_hash": SHA}
        )
        == "<kept-1@mail.example.com>"
    )


def test_a_mail_that_is_not_the_stored_one_gives_no_id(folder):
    (folder / f"{SHA}.eml").write_bytes(RAW + b" changed")
    assert (
        technical_query_eml._stored_message_id(
            {"raw_storage_ref": OLD, "raw_message_hash": SHA}
        )
        is None
    )


def test_nothing_outside_the_mail_folder_is_ever_given(folder, tmp_path):
    outside = tmp_path / f"{SHA}.eml"
    outside.write_bytes(RAW)
    assert stored_paths.stored_mail(str(outside)) is None
    (folder / f"{SHA}.eml").symlink_to(outside)
    assert stored_paths.stored_mail(OLD) is None
    (folder / "m.eml").write_bytes(RAW)
    # only a name that is a checksum is looked up: any other name says nothing about which e-mail it is
    assert stored_paths.stored_mail("/elsewhere/m.eml") is None
    assert (
        stored_paths.stored_mail(str(folder / "m.eml")) == (folder / "m.eml").resolve()
    )


@pytest.mark.parametrize("ref", [None, "", "/", "..", "technical_query_mail/.."])
def test_an_empty_or_odd_reference_is_no_mail(folder, ref):
    assert stored_paths.stored_mail(ref) is None
