# Sakhi Phase 12A integration dependencies

This note records integration work that remains outside the GenAI-only acceptance fixes. No backend contract or endpoint is implied by this list.

1. **Trusted founder identity and session verification** ? the dashboard host must authenticate the founder, verify the credential with the backend, and construct trusted founder/session context. A client-supplied founder identifier is not proof of ownership.
2. **Durable conversation state and backend idempotency** ? replace the in-memory conversation store for production and agree a durable idempotency claim/response contract so retries or process restarts cannot duplicate a write.
3. **Final endpoint mappings** ? backend owners must provide agreed method, path, request, response, authorization and error contracts for each enabled operation. The HTTP adapter intentionally has no guessed production mappings.
4. **Typed backend response contracts** ? define and version typed cash, inventory, receivable, feasibility and progress response models, including `Reading` states and unknown/null semantics. Current response formatting accepts documented provisional dictionaries.
5. **Order feasibility authorization and pending-order creation** ? the documented check creates a pending order. Agree whether that mutation requires founder confirmation and define its lifecycle/cleanup before enabling the operation. It remains disabled in the tool registry.
6. **Voice adapter integration** ? route dashboard voice turns through `VoiceTurnService`, preserve the spoken read-back gate for financial confirmation, and keep text fallback visible when STT/TTS is unavailable. Direct text orchestration is not itself proof that speech was played.

These dependencies block production backend integration. The GenAI extraction, deterministic validation, conversation, confirmation, response and allowlisted tool layers remain testable with mocks and provisional interfaces.
