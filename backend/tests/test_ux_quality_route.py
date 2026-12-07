"""The measured scores of each paper kind are for administrators only (owner, 7 Dec 2026)."""
from tests.r2_security_support import h, temp_storage, world  # noqa: F401


def test_an_administrator_reads_every_kind_and_a_kind_without_a_score_says_so(world):
    r = world.get("/api/admin/quality", headers=h("u_admin"))
    assert r.status_code == 200, r.text
    rows = r.json()["rows"]
    assert rows and all(row["verdict"] in ("at or above target", "below target", "not measured") for row in rows)
    assert all(row["found"] is None for row in rows if row["verdict"] == "not measured")  # never a made-up number


def test_a_person_without_the_admin_capability_gets_nothing(world):
    assert world.get("/api/admin/quality", headers=h("u_sub")).status_code == 404
