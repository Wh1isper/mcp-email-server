import pytest

from mcp_email_server.emails.revision import permits_keyword


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        pytest.param(None, False, id="not-a-tuple"),
        pytest.param(("OK",), False, id="incomplete-tuple"),
        pytest.param(("OK", b"OK"), False, id="invalid-line-container"),
        pytest.param(("OK", ["ok [permanentflags ($forwarded)]"]), True, id="text-and-case-insensitive"),
        pytest.param(("OK", [None, b"1 EXISTS"]), True, id="ignore-non-line-and-no-permanentflags"),
        pytest.param(("OK", [b"[READ-ONLY] done"]), False, id="read-only"),
        pytest.param(("OK", [b"OK [READ-ONLY] done"]), False, id="ok-read-only"),
        pytest.param(("OK", [b"* OK [read-only] done"]), False, id="untagged-ok-read-only"),
        pytest.param(("OK", [b"* [READ-ONLY] done"]), False, id="untagged-read-only"),
        pytest.param(("OK", [b"OK [PERMANENTFLAGS ()]"]), False, id="empty-permanentflags"),
        pytest.param(("OK", [rb"OK [PERMANENTFLAGS (\Seen)"]), False, id="malformed-permanentflags"),
        pytest.param(
            ("OK", [b"OK [PERMANENTFLAGS ($Forwarded)]", b"OK [PERMANENTFLAGS ()]"]),
            False,
            id="conflicting-permanentflags",
        ),
        pytest.param(
            ("OK", [b"OK [PERMANENTFLAGS ($Forwarded)]", b"OK [PERMANENTFLAGS ($forwarded)]"]),
            True,
            id="duplicate-permanentflags",
        ),
        pytest.param(("OK", (rb"OK [PERMANENTFLAGS (\Seen $Forwarded)]",)), True, id="listed-keyword"),
        pytest.param(("OK", [bytearray(rb"* OK [PERMANENTFLAGS (\Seen \*)]")]), True, id="wildcard"),
        pytest.param(("OK", [rb"OK [PERMANENTFLAGS (\$Work)]"]), True, id="collapsed-before-keyword"),
        pytest.param(("OK", [rb"OK [PERMANENTFLAGS (\\Seen)]"]), True, id="collapsed-before-system-flag"),
        pytest.param(("OK", [rb"OK [PERMANENTFLAGS (\Seen)]"]), False, id="system-flag-is-not-wildcard"),
        pytest.param(
            ("OK", [rb"OK [PERMANENTFLAGS (\*)]", b"OK [READ-ONLY] done"]), False, id="read-only-overrides-wildcard"
        ),
    ],
)
def test_permits_keyword(response: object, expected: bool) -> None:
    assert permits_keyword(response, "$Forwarded") is expected
