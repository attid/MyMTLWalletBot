import json

import pytest
from fastapi import HTTPException

from backups import encode, validate

CONTEXT = [encode(bytes(32)), encode(bytes(24)), "G" * 56]
ROW = [
    "mtl-remote-v1",
    "A256GCM",
    "stellar-testnet",
    *CONTEXT,
    *(encode(bytes(n)) for n in (16, 12, 72, 12, 48)),
]


def compact(row):
    return json.dumps(row, separators=(",", ":"))


def test_canonical_copy():
    assert validate(compact(ROW), *CONTEXT) == ROW[6]


@pytest.mark.parametrize("index", range(len(ROW)))
def test_invalid_copy_field(index):
    row = ROW.copy()
    row[index] += "!"
    with pytest.raises(HTTPException) as error:
        validate(compact(row), *CONTEXT)
    assert error.value.status_code == 422
