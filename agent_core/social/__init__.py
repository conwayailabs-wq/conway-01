"""Row 22 - agent-to-agent social messages (docs/DESIGN_ROW22_SOCIAL.md).

Phase 1 is receive-and-store for audit only. Inbound messages are untrusted
external data: no module here wakes the agent, starts a turn, feeds the LLM or
touches a tool. The social identity is a dedicated Ed25519 key that is never
the treasury, self-wallet or remote-signer key.
"""
