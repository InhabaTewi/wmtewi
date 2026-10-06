# T09-12 Real Integration Matrix

`Planned` means no real data, QQ account, cloud runtime, or NapCat instance has been touched in T09-12A.

| Capability | Mock/E2E status | Real data required? | Real QQ required? | Test account required? | Test group required? | Cloud runtime required? | Cleanup required? | Rollback required? | Current status | Target stage |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Web Chat | Playwright mock flow passed | Yes | No | No | No | No | Yes | Yes | Planned | T09-12H |
| Dialogue Debug | Playwright admin/denial/layout passed | Yes | No | No | No | No | Yes | Yes | Planned | T09-12H |
| Character Card switch | Local admin tests passed | Yes | No | No | No | No | Yes | Yes | Planned | T09-12H |
| Provider/Profile config | Local admin tests passed | Yes, safe projection only | No | No | No | No | No | Yes | Planned | T09-12H |
| Memory Workspace read | Playwright safe read passed | Yes | No | No | No | No | No | Yes | Planned | T09-12H |
| Memory Workspace edit atom | Playwright confirmed edit passed | Yes | No | No | No | No | Yes | Yes | Planned | T09-12H |
| Memory Workspace delete atom | Playwright confirmed delete passed | Yes | No | No | No | No | Yes | Yes | Planned | T09-12H |
| Search Console | Deterministic Playwright suite passed | Yes, later | No, later | No | No | Possibly, later | Yes | Yes | Planned | Later search stage |
| QQ private inbound | Dummy fixture coverage only | Yes | Yes | Yes | No | Yes | Yes | Yes | Planned | T09-12D |
| QQ group inbound | Dummy fixture coverage only | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Planned | T09-12E |
| QQ outbound private | Mock transport coverage only | Yes | Yes | Yes | No | Yes | Yes | Yes | Planned | T09-12F |
| QQ outbound group | Mock transport coverage only | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Planned | T09-12F |
| NapCat runtime | Template/readiness docs only | No | Yes | Yes | As applicable | Yes | Yes | Yes | Planned | T09-12B |
| Channel event dedup | Local fixture coverage only | Yes | Yes | Yes | As applicable | Yes | Yes | Yes | Planned | T09-12D/E |
| Audit logs | Local safe-projection coverage | Yes | As applicable | As applicable | As applicable | Yes | Yes | Yes | Planned | T09-12G |
| Trace/timing | Local safe-projection coverage | Yes | As applicable | As applicable | As applicable | Yes | Yes | Yes | Planned | T09-12G |
| Cleanup | Local fixture reset only | Yes | As applicable | As applicable | As applicable | Yes | Yes | Yes | Planned | T09-12G |

All rows require redacted evidence. No row permits committing tokens, QR images, real account/group identifiers, raw messages, cloud logs, or production artifacts.