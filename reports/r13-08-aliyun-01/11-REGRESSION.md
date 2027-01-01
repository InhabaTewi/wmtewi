# Regression results

| Check | Result |
|---|---|
| Focused routing/Web-chat backend tests | Passed; 2 skipped in the latest run. |
| Web unit tests | 42 passed across 14 files, including failure-reason rendering. |
| TypeScript and production Web build | Passed; build generated corrected `/tewi/` assets and build-info. |
| Chromium candidate Web smoke | Login form rendered; build-info SHA and bases matched. |
| PostgreSQL migration/backup/restore | Passed in the isolated candidate and temporary restore database. |
| PostgreSQL concurrent cross-model budget test | Passed independently. |
| R13-07 Core/Web safety check | Both Core and Web responsive; R13-07 was not modified. |
| Full Python suite | Earlier run had 7 failures in `tests/test_personal_work.py` because the environment's SQLite does not support the used `UPDATE ... RETURNING` statement. This known failure was not represented as a pass. |

The focused checks are not a substitute for the complete 828-test Windows
suite, full end-to-end Playwright matrix, real Worker run or commercial
Provider acceptance.
