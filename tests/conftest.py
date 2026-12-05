"""Every test runs under the documentation prefix (RFC 5737), never the real one.

The real prefix is a fact about the machine (~/.config/lan-prefix), so a test
that read it would pass or fail by host. LAN_PREFIX overrides the file.
"""

import pytest


@pytest.fixture(autouse=True)
def documentation_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAN_PREFIX", "192.0.2")
