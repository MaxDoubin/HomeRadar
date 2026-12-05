# Home Radar 2.0 overhaul: audit record

After Home Radar placed third in the 2026 Congressional App Challenge (Nevada District 3),
the whole project was audited before the 2.0 overhaul. Each area was reviewed by a
specialist auditor, and every bug, security, reliability, performance and accessibility
claim was then handed to an independent verifier that tried to refute it.

| Area | File |
|---|---|
| DNS firewall | [audit/backend-dns.md](audit/backend-dns.md) |
| Trust scores, grades and threat intelligence | [audit/backend-intelligence.md](audit/backend-intelligence.md) |
| Device discovery and fingerprinting | [audit/backend-discovery.md](audit/backend-discovery.md) |
| API, security boundary and data layer | [audit/backend-api-platform.md](audit/backend-api-platform.md) |
| Packaging, deployment, CI and docs | [audit/platform.md](audit/platform.md) |
| Android and iOS companion apps | [audit/mobile.md](audit/mobile.md) |
| Dashboard code | [audit/frontend-code.md](audit/frontend-code.md) |
| Dashboard UX, design and accessibility | [audit/frontend-ux.md](audit/frontend-ux.md) |
| Product strategy and feature gaps | [audit/product.md](audit/product.md) |
| Reliability under real-world conditions and test quality | [audit/reliability-tests.md](audit/reliability-tests.md) |

Line numbers in the findings refer to the code before the overhaul (main at `f79f4ce`).
