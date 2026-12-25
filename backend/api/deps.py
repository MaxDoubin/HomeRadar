"""Shared building blocks for the API route modules.

Route modules take these from here so the conventions live in one place:

* ``require_token`` -- the pairing-token dependency. Any endpoint that changes
  state or exposes sensitive data declares
  ``dependencies=[Depends(require_token)]``.
* ``logger`` -- the ``homeradar.api`` logger shared by every route module.

Import ``get_conn`` straight from ``backend.db`` at module level in each route
module rather than through here: the test suite redirects the database by
patching ``get_conn`` in every ``backend.api`` module that has it.
"""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import Path
from pydantic import Field

from backend.pairing import require_token

logger = logging.getLogger("homeradar.api")

# Row ids in URLs: bounded so a huge integer is a 422, not an SQLite OverflowError.
PathId = Annotated[int, Path(ge=1, le=2**31 - 1)]
# The same bound for row ids in query strings and request bodies.
RowId = Annotated[int, Field(ge=1, le=2**31 - 1)]

__all__ = ["PathId", "RowId", "logger", "require_token"]
