# Provider connection

The running isolated Core resolved the two candidate hosts to addresses accepted
by the existing public DNS address validator. A direct GET used the pinned
address, original SNI, system certificate verification, HTTP/1.1, no redirect
following, no proxy, and no authentication header. Both endpoints returned 401.
The separate product-policy check accepts the official DeepSeek origin but
rejects 4sapi until the exact account-confirmed origin is configured in
`EXTERNAL_MODEL_ENDPOINTS`. The network probe did not change the product policy.
