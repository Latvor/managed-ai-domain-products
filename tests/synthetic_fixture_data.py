"""Synthetic fixture data used by the gate tests, stated plainly.

Every value is invented. The addresses sit on reserved documentation names
(`example.com`, `example.test`, `.example`; RFC 2606), so none names a real
mailbox. The IPv6 literal is in the documentation prefix 2001:db8::/32 (RFC 3849).
The code under test decides by `ipaddress.is_global`, so any non-global address
serves; no test needs a private-network address. The tests use these values to check that a gate detects, or correctly ignores, an
address of that shape. They claim no real address or host leaks.
"""

VISITOR_EMAIL = "visitor@example.test"
OPS_EMAIL = "ops@example.com"
PILOT_RECIPIENT = "pilot@alpha.example"
CONTACT_RECIPIENT = "contact@beta.example"
WRONG_RECIPIENT = "wrong@example.test"
ELSEWHERE_RECIPIENT = "elsewhere@example.test"
NON_GLOBAL_IPV6_URL = "https://[2001:db8::1]/"
SCRUB_SAMPLE_EMAIL = "a@example.test"
SCRUB_SAMPLE_EMAIL_TWO = "user.test@example.org"
