# HYBRID_AGENT acceptance

HYBRID_AGENT is not accepted end-to-end in this deployment. The R13-08
candidate has no registered local Worker, so it cannot produce the required
local final response. A 503 observed with the local backend unavailable is a
failure/unavailable result, not a successful hybrid answer.

The isolated code tests cover routing decisions and local/external provider
boundaries, but they do not replace a real candidate Web run with a local
contract Worker producing the final answer. This run does not claim that an
external analysis result was safely reintegrated into a local final answer,
or that all tool-call, instruction and memory-write restrictions were
verified live.

Next gate: provision a separate synthetic R13-08 Worker (never reuse the
R13-07 Worker/GPU lock), then verify ordinary-chat suppression, explicit
assist authorization, local final-answer control, failure behavior and
absence of direct execution of untrusted Provider output.
