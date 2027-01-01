# Provider network readiness

The isolated HTTPS contract service was reachable from R13-08 Core over its
private container network. Certificate and hostname checks stayed enabled;
the explicit test trust anchor is limited to this isolated certificate.
`/models` returned the contract model list. This is network/protocol evidence,
not evidence of a successful commercial model generation.

No real supplier hostname, DNS path, commercial CA chain, authentication,
quota, model availability or paid generation was tested. No external
Provider key was available or searched for. The only verified Provider is
`CONTRACT_PROVIDER`; real-provider network readiness remains unverified.

Do not infer authentication success from a model-list response, and do not
infer generation success from HTTP reachability.
