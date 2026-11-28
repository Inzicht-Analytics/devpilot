# M3.17 trusted registry foundation

The trusted host creates task identities and generates plans internally using the existing read-only planner. Callers resolve pending plans by UUID, not by supplying reconstructed task or plan objects. Capacity and title length are bounded; a process-local lock serializes planning.

This is an in-memory foundation only. The host must control access to the registry and supply trusted snapshots. It does not replace existing authorization gates, authenticate callers, persist across restarts, or enable execution. Next: durable transactional storage, integration into authorization and runtime, and restart/replay tests. No approval or execution authority is granted by registry lookup.
