"""LLM client factory supporting Standard OpenAI, Azure AI Foundry endpoints, and classic Azure OpenAI."""

import logging
from functools import lru_cache
from typing import Union
from openai import OpenAI, AsyncOpenAI, AzureOpenAI, AsyncAzureOpenAI
from config import settings

# A slow provider should fail the turn rather than hang the call
CLIENT_OPTIONS = dict(timeout=settings.LLM_TIMEOUT_SECONDS, max_retries=2)

logger = logging.getLogger(__name__)


def is_azure_configured() -> bool:
    """Checks if Azure OpenAI / Azure AI Foundry credentials are provided."""
    return bool(settings.AZURE_OPENAI_API_KEY and settings.AZURE_OPENAI_ENDPOINT)


def is_azure_ai_foundry_base_url() -> bool:
    """Checks if the endpoint is an Azure AI Foundry services.ai.azure.com or custom base_url endpoint."""
    if not settings.AZURE_OPENAI_ENDPOINT:
        return False
    ep = settings.AZURE_OPENAI_ENDPOINT.lower()
    return "services.ai.azure.com" in ep or "/v1" in ep or "/models" in ep


def get_model_name() -> str:
    """Returns the model or deployment name to use."""
    if is_azure_configured():
        return settings.AZURE_OPENAI_DEPLOYMENT_NAME or "gpt-4o"
    return settings.OPENAI_MODEL_NAME


def get_sync_llm_client() -> Union[OpenAI, AzureOpenAI]:
    """Returns a synchronous client (for REPL and tests)."""
    if is_azure_configured():
        if is_azure_ai_foundry_base_url():
            logger.info("Using Azure AI Foundry OpenAI-Compatible V1 Endpoint (Sync)")
            return OpenAI(
                base_url=settings.AZURE_OPENAI_ENDPOINT,
                api_key=settings.AZURE_OPENAI_API_KEY,
                **CLIENT_OPTIONS,
            )
        else:
            logger.info("Using Classic Azure OpenAI Service client (Sync)")
            return AzureOpenAI(
                api_key=settings.AZURE_OPENAI_API_KEY,
                azure_endpoint=settings.AZURE_OPENAI_ENDPOINT,
                api_version=settings.AZURE_OPENAI_API_VERSION,
                **CLIENT_OPTIONS,
            )
    else:
        logger.info("Using standard OpenAI client (Sync)")
        return OpenAI(api_key=settings.OPENAI_API_KEY or "dummy_key", **CLIENT_OPTIONS)


@lru_cache(maxsize=1)  # one client, so turns reuse the open connection
def get_async_llm_client() -> Union[AsyncOpenAI, AsyncAzureOpenAI]:
    """Returns an asynchronous client (for FastAPI backend)."""
    if is_azure_configured():
        if is_azure_ai_foundry_base_url():
            logger.info("Using Azure AI Foundry OpenAI-Compatible V1 Endpoint (Async)")
            return AsyncOpenAI(
                base_url=settings.AZURE_OPENAI_ENDPOINT,
                api_key=settings.AZURE_OPENAI_API_KEY,
                **CLIENT_OPTIONS,
            )
        else:
            logger.info("Using Classic Azure OpenAI Service client (Async)")
            return AsyncAzureOpenAI(
                api_key=settings.AZURE_OPENAI_API_KEY,
                azure_endpoint=settings.AZURE_OPENAI_ENDPOINT,
                api_version=settings.AZURE_OPENAI_API_VERSION,
                **CLIENT_OPTIONS,
            )
    else:
        logger.info("Using standard OpenAI client (Async)")
        return AsyncOpenAI(api_key=settings.OPENAI_API_KEY or "dummy_key", **CLIENT_OPTIONS)
