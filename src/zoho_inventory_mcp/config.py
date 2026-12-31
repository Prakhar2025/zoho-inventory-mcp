"""Connector configuration, loaded from environment variables, .env, or SSM."""

import json
import logging
import os
from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# Data-center-aware base URLs. Zoho documentation examples often show the US
# domains, but organizations live on region-specific hosts, so both halves are
# derived from ZOHO_DC. The IN and EU hosts were verified live in phase 1
# (docs/03-HANDOVER.md "Verified facts").
_ACCOUNTS_HOSTS = {
    "in": "https://accounts.zoho.in",
    "us": "https://accounts.zoho.com",
    "eu": "https://accounts.zoho.eu",
}

_API_HOSTS = {
    "in": "https://www.zohoapis.in/inventory/v1",
    "us": "https://inventory.zoho.com/api/v1",
    "eu": "https://www.zohoapis.eu/inventory/v1",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    zoho_client_id: str = ""
    zoho_client_secret: str = ""
    zoho_refresh_token: str = ""
    zoho_org_id: str = ""
    zoho_dc: Literal["in", "us", "eu"] = "in"

    # Minimum spacing between API calls: the free plan allows 5 concurrent
    # calls and 1,000 per day, so we pace calls conservatively.
    call_spacing_seconds: float = 0.5

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    audit_log_path: str = "logs/audit.jsonl"
    audit_redact_pii: bool = True
    audit_to_stdout: bool = False

    # Demo agent (agent/demo.py, console): Bedrock model id and hard output cap.
    bedrock_model_id: str = ""
    bedrock_max_tokens: int = 450

    # Hosted runtime controls (no secrets in Lambda env vars: SSM SecureString).
    aws_region: str = "ap-south-1"
    ssm_param_name: str = ""
    zoho_tool_mode: Literal["stdio", "inprocess"] = "stdio"

    @property
    def accounts_base(self) -> str:
        return _ACCOUNTS_HOSTS[self.zoho_dc]

    @property
    def api_base(self) -> str:
        return _API_HOSTS[self.zoho_dc]

    @property
    def is_configured(self) -> bool:
        return all(
            [
                self.zoho_client_id,
                self.zoho_client_secret,
                self.zoho_refresh_token,
                self.zoho_org_id,
            ]
        )


def _apply_ssm_secrets(settings: Settings) -> Settings:
    """Populate missing Zoho credentials from an SSM SecureString JSON parameter."""
    if not settings.ssm_param_name or settings.is_configured:
        return settings
    import boto3

    region = (
        os.environ.get("AWS_REGION")
        or os.environ.get("AWS_DEFAULT_REGION")
        or settings.aws_region
        or "ap-south-1"
    )
    ssm = boto3.client("ssm", region_name=region)
    resp = ssm.get_parameter(Name=settings.ssm_param_name, WithDecryption=True)
    raw = json.loads(resp["Parameter"]["Value"])
    if not isinstance(raw, dict):
        raise TypeError("SSM parameter value must be a JSON object")
    updates = {}
    for key in ("zoho_client_id", "zoho_client_secret", "zoho_refresh_token", "zoho_org_id", "zoho_dc"):
        env_key = key.upper()
        if not getattr(settings, key) and raw.get(env_key):
            updates[key] = str(raw[env_key])
        elif not getattr(settings, key) and raw.get(key):
            updates[key] = str(raw[key])
    # Never log secret values.
    logger.info("loaded %d configuration field(s) from SSM parameter", len(updates))
    return settings.model_copy(update=updates)


@lru_cache
def get_settings() -> Settings:
    return _apply_ssm_secrets(Settings())
