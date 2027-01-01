# External Provider setup

No commercial Provider endpoint or key was supplied in this acceptance.
The only active test target is an isolated HTTPS `CONTRACT_PROVIDER`, clearly
labelled as non-commercial.

For a future explicitly approved integration, operations must obtain:

- Provider/vendor and approved official API hostname/region.
- Compatible API protocol, model ID and display alias.
- Secret reference supplied only through the protected deployment secret
  mechanism (never in browser storage, reports, Git or ordinary logs).
- Published input/output/cached-token prices, currency, quotas and budget
  limits.
- Approval for connectivity probes and whether any paid generation is
  authorized.

Validate DNS, TLS chain, SNI, hostname, allowlist and authentication
separately. A successful `/models` response is only a network/catalog result.
Do not claim generation, usage accuracy or billing correctness until an
explicitly authorized synthetic request has been recorded and reconciled.
