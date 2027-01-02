# R13-08 rollback verification

## Result

An actual Core rollback and recovery rehearsal passed without changing the
R13-08 database:

1. The deployed R13-08 Core was stopped and preserved.
2. The preserved `6f1d18aa` R13-08 Core was restored as `inaba-core-r13-08`.
3. Its live health returned `ok`; the database remained at `20270103_0043`.
4. The new Core was redeployed and returned healthy at
   `d14774d619497b2de90e4dbb3e9d64437d1edcd0`.
5. The matching Web build was republished; both final revisions match.

The verified backup is the R13-08-only runtime backup. Its checksum manifest
and database archive validation passed; the saved database restore drill
records revision `20270103_0043`, and the saved image health check passed.

## Control-tool correction

The first rollback dry-run exposed a Podman behavior: `podman port` does not
report a published port for a stopped container, although the binding remains
in `HostConfig.PortBindings`. The R13-08 rollback guard now checks that stored
loopback binding directly. The dry-run and actual rehearsal passed after this
correction. R13-07 control logic was not changed.

No business rows were deleted, no global Podman prune was used, and no
R13-07 database/container was included in the rollback.
