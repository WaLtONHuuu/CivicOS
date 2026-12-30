# 90-day database validation

Validated snapshot: September 30–December 28, 2026 (New York creation dates).

- Requests: 994,639
- Database size: 190.5 MB
- All 90 dates completed; zero coverage mismatches or unfinished dates.
- Independently re-queried official daily totals and matched every day.
- 16 offline regression tests passed, including legacy columns, missing days, pagination, duplicate rejection and rollback.

| Window | Requests | Dashboard | Map Explorer |
|---|---:|---:|---:|
| 1 days | 12,013 | 0.97 s | 0.23 s |
| 7 days | 69,946 | 1.35 s | 0.28 s |
| 30 days | 324,220 | 3.59 s | 0.52 s |

Timings measure one local Streamlit AppTest execution per selection, including database queries and figure preparation. They exclude browser drawing and map-tile network loading; they are not a production load test.

The 30-day window is November 29–December 28; the 7-day window is December 22–28. Both pages reported the independently calculated SQL counts.

The source briefly returned inconsistent detail and count responses. Writes were rejected until matching counts were obtained. Pagination now advances by creation time and request ID, and count mismatches are retried at most three times.

Existing sample and seven-day databases were preserved. This file records a snapshot; later updates can change its counts.
