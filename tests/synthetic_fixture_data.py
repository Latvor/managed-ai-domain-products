"""Synthetic fixture data used by the gate tests, stated plainly.

Every value is invented. The addresses sit on reserved documentation names
(`example.com`, `example.test`, `.example`; RFC 2606), so none names a real
mailbox. The IPv6 literal is a unique-local address (fc00::/7, RFC 4193) that
stands in for a private-network host; it is not in a documentation prefix. The
tests use these values to check that a gate detects, or correctly ignores, an
address of that shape. They claim no real address or host leaks.
"""

VISITOR_EMAIL = "visitor@example.test"
OPS_EMAIL = "ops@example.com"
PILOT_RECIPIENT = "pilot@alpha.example"
CONTACT_RECIPIENT = "contact@beta.example"
WRONG_RECIPIENT = "wrong@example.test"
ELSEWHERE_RECIPIENT = "elsewhere@example.test"
PRIVATE_NETWORK_URL = "https://[fd00::1]/"
