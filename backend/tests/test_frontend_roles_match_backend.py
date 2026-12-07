"""The roles a manager can pick on screen are exactly the backend's roles (one list, no drift either way)."""
import re
from pathlib import Path
from typing import get_args

from app.schemas import DocumentRole

ROOT = Path(__file__).resolve().parents[2]


def test_frontend_role_options_equal_backend_roles():
    text = (ROOT / "frontend/src/components/classification/roleOptions.ts").read_text()
    front = re.findall(r'value:\s*"([A-Z_]+)"', text)
    assert sorted(front) == sorted(get_args(DocumentRole))
    assert len(front) == len(set(front))


def test_contract_type_lists_the_same_roles():
    text = (ROOT / "contracts/types.ts").read_text()
    block = text.split("export type DocumentRole =")[1].split(";")[0]
    assert sorted(re.findall(r'"([A-Z_]+)"', block)) == sorted(get_args(DocumentRole))
