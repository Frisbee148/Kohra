from __future__ import annotations

from dataclasses import dataclass, field
import os
from typing import Mapping

DEV_HOST_TOKEN = "kohra-host-approve"


@dataclass(frozen=True)
class Settings:
    """Environment-driven configuration. Every AWS integration is off until its variable is set."""

    production: bool = False
    host_token: str = DEV_HOST_TOKEN
    api_token: str = ""
    service_token: str = ""
    allowed_origins: list[str] = field(default_factory=list)
    demo_endpoints: bool = True
    static_dir: str = ""

    booking_service_url: str = "http://localhost:8080"
    booking_function_name: str = ""

    llm_provider: str = "local"
    bedrock_model_id: str = "amazon.nova-micro-v1:0"
    aws_region: str = "us-east-1"
    agent_max_turns: int = 8
    agent_max_tool_calls: int = 12

    disruption_queue_url: str = ""
    approval_state_machine_arn: str = ""
    policy_store_id: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        source = os.environ if env is None else env

        def get(name: str, default: str = "") -> str:
            return (source.get(name) or "").strip() or default

        production = get("KOHRA_ENV", "local").lower() == "production"
        settings = cls(
            production=production,
            host_token=get("KOHRA_HOST_TOKEN", DEV_HOST_TOKEN),
            api_token=get("KOHRA_API_TOKEN"),
            service_token=get("KOHRA_SERVICE_TOKEN"),
            allowed_origins=[o.strip() for o in get("KOHRA_ALLOWED_ORIGINS").split(",") if o.strip()],
            demo_endpoints=get("KOHRA_DEMO_ENDPOINTS", "false" if production else "true").lower() == "true",
            static_dir=get("KOHRA_STATIC_DIR"),
            booking_service_url=get("BOOKING_SERVICE_URL", cls.booking_service_url),
            booking_function_name=get("BOOKING_FUNCTION_NAME"),
            llm_provider=get("LLM_PROVIDER", "local").lower(),
            bedrock_model_id=get("BEDROCK_MODEL_ID", cls.bedrock_model_id),
            aws_region=get("AWS_REGION", cls.aws_region),
            agent_max_turns=int(get("AGENT_MAX_TURNS", str(cls.agent_max_turns))),
            agent_max_tool_calls=int(get("AGENT_MAX_TOOL_CALLS", str(cls.agent_max_tool_calls))),
            disruption_queue_url=get("DISRUPTION_QUEUE_URL"),
            approval_state_machine_arn=get("APPROVAL_STATE_MACHINE_ARN"),
            policy_store_id=get("VERIFIED_PERMISSIONS_POLICY_STORE_ID"),
        )
        settings.require_safe_production_values()
        return settings

    def require_safe_production_values(self) -> None:
        """Refuse to start on development defaults rather than silently run unprotected."""
        if not self.production:
            return
        if self.host_token == DEV_HOST_TOKEN:
            raise RuntimeError("KOHRA_HOST_TOKEN must be set to a private value in production")
        if not self.api_token:
            raise RuntimeError("KOHRA_API_TOKEN must be set in production")
        if "*" in self.allowed_origins:
            raise RuntimeError("KOHRA_ALLOWED_ORIGINS must list explicit origins in production")
