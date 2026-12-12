"""Existing-chatbot integration and session handoff (contracts/integrations.md)."""

from ocrp.integrations.handoffs import (
    HANDOFF_SCHEMA,
    MOCK_IDP_ISSUER,
    IntegrationError,
    IntegrationHandoffService,
    demo_client_secret,
    sign_request,
)

__all__ = [
    "HANDOFF_SCHEMA",
    "MOCK_IDP_ISSUER",
    "IntegrationError",
    "IntegrationHandoffService",
    "demo_client_secret",
    "sign_request",
]