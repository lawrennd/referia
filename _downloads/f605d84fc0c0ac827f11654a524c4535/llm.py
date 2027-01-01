"""
LLM Integration for Referia Compute Framework

This module provides Large Language Model capabilities for the referia compute framework.
It manages connections to various LLM providers (OpenAI, Anthropic) with retry logic,
caching, cost tracking, and error handling.

API Key Management:
    The module supports multiple ways to provide API keys (in order of precedence):
    
    1. Direct configuration: config["api_keys"]["openai"] = "sk-..."
    2. Environment variables: OPENAI_API_KEY, ANTHROPIC_API_KEY
    3. .env file: Automatically loaded from project root
    
    For development, create a .env file in your project root:
        
        OPENAI_API_KEY=sk-your-key-here
        ANTHROPIC_API_KEY=sk-ant-your-key-here
    
    Important: Add .env to your .gitignore to avoid committing API keys!

Usage:
    from referia.util.llm import LLMManager, get_llm_manager
    
    # Get the singleton manager (auto-loads .env)
    manager = get_llm_manager()
    
    # Make an LLM call
    response = manager.call(
        prompt="Summarise this text: ...",
        model="gpt-4o-mini",
        temperature=0.3
    )
"""

import os
import re
import sys
import time
import logging
import threading
import zlib
import contextlib
import contextvars
from collections.abc import Generator
from dataclasses import dataclass
from typing import Optional, Dict, Any, List
from functools import lru_cache

_EMBED_RETRY_WAIT_RE = re.compile(
    r"try again in\s+([0-9]*\.?[0-9]+)\s*(ms|s|seconds?)?",
    re.IGNORECASE,
)

_PLACEHOLDER_API_KEYS = frozenset({
    "",
    "REPLACE_ME",
    "your-openai-api-key-here",
    "your-openai-key-here",
    "your-key-here",
})

# Try to load .env file if python-dotenv is available
try:
    from dotenv import load_dotenv, find_dotenv
    if os.environ.get("OPENAI_API_KEY", "").strip() in _PLACEHOLDER_API_KEYS:
        os.environ.pop("OPENAI_API_KEY", None)
    # find_dotenv() walks the directory tree, which can time out on network-backed
    # filesystems such as OneDrive on macOS, where even locally-cached files pass
    # through the FileProvider daemon and trigger a network round-trip.
    # Strategy:
    #   1. Try find_dotenv() first (respects project-level .env files).
    #   2. Fall back to ~/.env, which is always on a local filesystem.
    #   3. Catch OSError (TimeoutError is a subclass) at every step so the
    #      module loads even when all .env paths are unreachable.
    _loaded = False
    try:
        _dotenv_path = find_dotenv(raise_error_if_not_found=False)
        if _dotenv_path:
            load_dotenv(dotenv_path=_dotenv_path, verbose=False)
            _loaded = True
    except OSError:
        pass

    if not _loaded:
        # Fallback: ~/.env lives on a local (non-network) filesystem.
        _home_env = os.path.join(os.path.expanduser("~"), ".env")
        if os.path.isfile(_home_env):
            try:
                load_dotenv(dotenv_path=_home_env, verbose=False)
            except OSError:
                pass

    DOTENV_AVAILABLE = True
except ImportError:
    DOTENV_AVAILABLE = False

# LLM imports with graceful fallback if not installed
try:
    from langchain_openai import ChatOpenAI
    from langchain_anthropic import ChatAnthropic
    from langchain_core.messages import HumanMessage, SystemMessage, AIMessage
    LANGCHAIN_AVAILABLE = True
except ImportError:
    LANGCHAIN_AVAILABLE = False
    ChatOpenAI: Any = None
    ChatAnthropic: Any = None
    HumanMessage: Any = None
    SystemMessage: Any = None
    AIMessage: Any = None

try:
    from tenacity import (
        retry,
        stop_after_attempt,
        wait_exponential,
        retry_if_exception_type
    )
    TENACITY_AVAILABLE = True
except ImportError:
    TENACITY_AVAILABLE = False
    retry: Any = None
    stop_after_attempt: Any = None
    wait_exponential: Any = None
    retry_if_exception_type: Any = None

try:
    import diskcache
    DISKCACHE_AVAILABLE = True
except ImportError:
    DISKCACHE_AVAILABLE = False
    diskcache = None
    JSONOnlyDisk = None
else:
    from diskcache.core import MODE_BINARY, MODE_RAW

    class JSONOnlyDisk(diskcache.JSONDisk):
        """Store cache entries as JSON and never unpickle one (CVE-2025-69872).

        ``diskcache.JSONDisk`` writes JSON but still unpickles any entry whose
        database row is marked as a pickle, so a tampered cache could run code.

        Entries that cannot be read as JSON raise ``OSError``, which
        ``diskcache.Cache.get`` treats as a cache miss.
        """

        def get(self, key, raw):
            if not raw:
                raise OSError("Refusing to unpickle an LLM cache key")
            return super().get(key, raw)

        def fetch(self, mode, filename, value, read):
            if mode not in (MODE_RAW, MODE_BINARY):
                raise OSError(f"Refusing LLM cache entry with storage mode {mode}")
            try:
                return super().fetch(mode, filename, value, read)
            except (TypeError, ValueError, zlib.error) as exc:
                raise OSError("LLM cache entry is not valid JSON") from exc


logger = logging.getLogger(__name__)

UNKNOWN_MODEL_VERSION = "unknown"


@dataclass(frozen=True)
class LLMReply:
    """One LLM reply with where it came from (CIP-0030).

    :param text: Reply text.
    :param reply_source: ``"new"`` for a provider call, ``"cache"`` for a cache hit.
    :param model: Model name that was requested.
    :param model_version: Model name the provider reported, or ``"unknown"``.
    """

    text: str
    reply_source: str
    model: str
    model_version: str = UNKNOWN_MODEL_VERSION


_reply_sink: contextvars.ContextVar[Optional[List[LLMReply]]] = contextvars.ContextVar(
    "referia_llm_reply_sink", default=None
)


@contextlib.contextmanager
def collect_llm_replies() -> Generator[List[LLMReply], None, None]:
    """Collect every :meth:`LLMManager.call` reply made inside the block.

    The collector is per thread and per context, so open it on the thread that
    makes the calls. An inner collector hides its replies from an outer one.
    """
    replies: List[LLMReply] = []
    token = _reply_sink.set(replies)
    try:
        yield replies
    finally:
        _reply_sink.reset(token)


def _record_reply(reply: LLMReply) -> None:
    sink = _reply_sink.get()
    if sink is not None:
        sink.append(reply)


def _reported_model_version(response: Any) -> str:
    """Model name from a LangChain response's ``response_metadata``.

    OpenAI reports ``model_name`` and Anthropic reports ``model``.
    """
    metadata = getattr(response, "response_metadata", None)
    if not isinstance(metadata, dict):
        return UNKNOWN_MODEL_VERSION
    for key in ("model_name", "model"):
        value = metadata.get(key)
        if isinstance(value, str) and value:
            return value
    return UNKNOWN_MODEL_VERSION


class LLMError(Exception):
    """Base exception for LLM-related errors."""
    pass


class LLMConfigError(LLMError):
    """Exception raised for LLM configuration errors."""
    pass


class LLMProviderError(LLMError):
    """Exception raised when LLM provider encounters an error."""
    pass


class LLMBudgetError(LLMError):
    """Exception raised when budget limits are exceeded."""
    pass


class CostTracker:
    """Track LLM costs and enforce budgets."""
    
    # Approximate token costs per 1M tokens (as of 2025-11-06)
    COSTS = {
        "gpt-4o": {"input": 2.50, "output": 10.00},
        "gpt-4o-mini": {"input": 0.15, "output": 0.60},
        "gpt-4-turbo": {"input": 10.00, "output": 30.00},
        "gpt-3.5-turbo": {"input": 0.50, "output": 1.50},
        "claude-3-5-sonnet-20241022": {"input": 3.00, "output": 15.00},
        "claude-3-opus-20240229": {"input": 15.00, "output": 75.00},
        "claude-3-sonnet-20240229": {"input": 3.00, "output": 15.00},
        "claude-3-haiku-20240307": {"input": 0.25, "output": 1.25},
    }
    
    def __init__(self, budget_per_run: Optional[float] = None):
        """
        Initialize cost tracker.
        
        Args:
            budget_per_run: Maximum budget per run in dollars
        """
        self.total_tokens = 0
        self.total_cost = 0.0
        self.budget_per_run = budget_per_run
        self.calls = []
        # Pooled populate calls (CIP-002B) log from several threads; totals,
        # the call list and the budget check must move together.
        self._lock = threading.Lock()
        
    def log_call(self, model: str, input_tokens: int, output_tokens: int, 
                 response_text: str = "") -> float:
        """
        Log an LLM call and calculate cost.
        
        Args:
            model: Model name
            input_tokens: Number of input tokens
            output_tokens: Number of output tokens
            response_text: Response text (for debugging)
            
        Returns:
            Cost of this call in dollars
            
        Raises:
            LLMBudgetError: If budget is exceeded
        """
        cost = self._calculate_cost(model, input_tokens, output_tokens)
        with self._lock:
            self.total_tokens += input_tokens + output_tokens
            self.total_cost += cost

            self.calls.append({
                "model": model,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cost": cost,
                "response_length": len(response_text)
            })

            logger.info(
                f"LLM call: model={model}, "
                f"tokens={input_tokens + output_tokens}, "
                f"cost=${cost:.4f}, "
                f"total_cost=${self.total_cost:.4f}"
            )

            if self.budget_per_run and self.total_cost > self.budget_per_run:
                raise LLMBudgetError(
                    f"Budget exceeded: ${self.total_cost:.2f} > ${self.budget_per_run:.2f}"
                )

        return cost
    
    def _calculate_cost(self, model: str, input_tokens: int, output_tokens: int) -> float:
        """Calculate cost for a model call."""
        if model not in self.COSTS:
            logger.warning(f"Unknown model {model}, using default pricing")
            # Default to gpt-4o-mini pricing
            model = "gpt-4o-mini"
        
        costs = self.COSTS[model]
        input_cost = (input_tokens / 1_000_000) * costs["input"]
        output_cost = (output_tokens / 1_000_000) * costs["output"]
        return input_cost + output_cost
    
    def get_summary(self) -> Dict[str, Any]:
        """Get summary of costs and usage."""
        with self._lock:
            return {
                "total_calls": len(self.calls),
                "total_tokens": self.total_tokens,
                "total_cost": self.total_cost,
                "budget_remaining": (
                    self.budget_per_run - self.total_cost
                    if self.budget_per_run else None
                ),
            }


class LLMManager:
    """
    Manage LLM connections and calls with retry logic, caching, and cost tracking.
    
    This class provides a unified interface for calling different LLM providers
    with automatic retry, caching, and cost tracking.
    """
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """
        Initialize LLM manager.
        
        Args:
            config: Configuration dictionary with keys:
                - default_provider: Default LLM provider ('openai' or 'anthropic')
                - default_model: Default model name
                - api_keys: Dictionary of provider API keys
                - cache_enabled: Whether to enable caching
                - cache_dir: Directory for cache storage
                - budget_per_run: Budget limit per run
                - retry_attempts: Maximum retry attempts
                - retry_backoff: Backoff factor for retries
        """
        if not LANGCHAIN_AVAILABLE:
            raise LLMConfigError(
                "LangChain is not installed. Install with: uv sync --extra llm --group dev "
                "(or: pip install 'referia[llm]')"
            )
        
        self.config = config or {}
        self.providers = {}
        self._client_lock = threading.Lock()
        self.cost_tracker = CostTracker(
            budget_per_run=self.config.get("budget_per_run")
        )
        
        # Cache setup
        self.cache_enabled = self.config.get("cache_enabled", True)
        if self.cache_enabled and DISKCACHE_AVAILABLE and diskcache is not None:
            # Absolutise once: diskcache keeps the path string and later
            # threads open SQLite against it. Variant populate chdirs, so a
            # relative path would retarget after the first cache open (CIP-0033).
            cache_dir = os.path.abspath(
                os.path.expanduser(
                    os.path.expandvars(self.config.get("cache_dir", ".llm_cache"))
                )
            )
            self.cache = diskcache.Cache(cache_dir, disk=JSONOnlyDisk)
            logger.info(f"LLM cache enabled at {cache_dir}")
        else:
            self.cache = None
            if self.cache_enabled and not DISKCACHE_AVAILABLE:
                logger.warning(
                    "Cache requested but diskcache not available. "
                    "Install with: uv sync --extra llm --group dev "
                    "(or: pip install 'referia[llm]')"
                )
        
        # Retry configuration
        self.retry_attempts = self.config.get("retry_attempts", 3)
        self.retry_backoff = self.config.get("retry_backoff", 2)
        
        logger.info("LLMManager initialized")
    
    def get_client(self, provider: str = "openai", model: str = "gpt-4o-mini"):
        """
        Get or create an LLM client for the specified provider.
        
        Args:
            provider: Provider name ('openai' or 'anthropic')
            model: Model name
            
        Returns:
            LLM client instance
            
        Raises:
            LLMConfigError: If provider is not supported or API key missing
        """
        cache_key = f"{provider}:{model}"
        
        # Fast path without the lock; the dict read is atomic.
        client = self.providers.get(cache_key)
        if client is not None:
            return client

        with self._client_lock:
            # Another thread may have built the client while we waited.
            client = self.providers.get(cache_key)
            if client is None:
                client = self._build_client(provider, model)
                self.providers[cache_key] = client
                logger.info(f"Created {provider} client for model {model}")
        return client

    def _build_client(self, provider: str, model: str):
        """Construct a client for ``provider``; callers hold ``_client_lock``."""
        # Get API key from config or environment
        api_keys = self.config.get("api_keys", {})
        
        if provider == "openai":
            api_key = api_keys.get("openai") or os.getenv("OPENAI_API_KEY")
            if not api_key:
                raise LLMConfigError(
                    "OpenAI API key not found. Set OPENAI_API_KEY environment variable "
                    "or provide in config."
                )
            client = ChatOpenAI(model=model, api_key=api_key)
            
        elif provider == "anthropic":
            api_key = api_keys.get("anthropic") or os.getenv("ANTHROPIC_API_KEY")
            if not api_key:
                raise LLMConfigError(
                    "Anthropic API key not found. Set ANTHROPIC_API_KEY environment "
                    "variable or provide in config."
                )
            client = ChatAnthropic(model=model, api_key=api_key)
            
        else:
            raise LLMConfigError(f"Unsupported provider: {provider}")

        return client
    
    def _make_cache_key(self, messages: List, model: str, **kwargs) -> str:
        """Create a cache key for the request."""
        import hashlib
        import json
        
        # Convert messages to serializable format
        msg_strs = []
        for msg in messages:
            if hasattr(msg, "content"):
                msg_strs.append(f"{msg.__class__.__name__}:{msg.content}")
            else:
                msg_strs.append(str(msg))
        
        key_data = {
            "messages": msg_strs,
            "model": model,
            **kwargs
        }
        key_str = json.dumps(key_data, sort_keys=True)
        return hashlib.sha256(key_str.encode()).hexdigest()
    
    def call(
        self,
        prompt: str,
        model: str = "gpt-4o-mini",
        provider: Optional[str] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        use_cache: bool = True,
        **kwargs
    ) -> str:
        """
        Make an LLM call with automatic retry and caching.

        Returns only the text, so existing callers are unchanged. The full
        :class:`LLMReply` goes to any open :func:`collect_llm_replies` block;
        use :meth:`call_reply` to get it directly.
        """
        reply = self.call_reply(
            prompt=prompt,
            model=model,
            provider=provider,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            use_cache=use_cache,
            **kwargs,
        )
        _record_reply(reply)
        return reply.text

    def call_reply(
        self,
        prompt: str,
        model: str = "gpt-4o-mini",
        provider: Optional[str] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        use_cache: bool = True,
        **kwargs
    ) -> LLMReply:
        """
        Make an LLM call and return the text with its source and model version.

        Cache entries are ``{"text", "model_version"}`` dicts. Entries written
        before CIP-0030 hold the bare text and report ``model_version="unknown"``.
        
        Args:
            prompt: User prompt
            model: Model name
            provider: Provider name (auto-detected from model if not specified)
            system_prompt: System prompt
            temperature: Sampling temperature (0-1)
            max_tokens: Maximum tokens in response
            use_cache: Whether to use caching for this call
            **kwargs: Additional arguments to pass to the LLM
            
        Returns:
            :class:`LLMReply` for the response
            
        Raises:
            LLMProviderError: If the LLM call fails after retries
        """
        # Auto-detect provider from model name
        if provider is None:
            if "gpt" in model.lower():
                provider = "openai"
            elif "claude" in model.lower():
                provider = "anthropic"
            else:
                provider = self.config.get("default_provider", "openai")
        
        # Build messages
        messages = []
        if system_prompt:
            messages.append(SystemMessage(content=system_prompt))
        messages.append(HumanMessage(content=prompt))
        
        # Check cache
        cache_key = None
        if use_cache and self.cache is not None:
            cache_key = self._make_cache_key(messages, model, temperature=temperature)
            cached_response = self.cache.get(cache_key)
            if cached_response is not None:
                logger.info(f"Cache hit for model {model}")
                if isinstance(cached_response, dict) and "text" in cached_response:
                    return LLMReply(
                        text=cached_response["text"],
                        reply_source="cache",
                        model=model,
                        model_version=cached_response.get("model_version")
                        or UNKNOWN_MODEL_VERSION,
                    )
                return LLMReply(text=cached_response, reply_source="cache", model=model)
        
        # Make the call with retry logic
        try:
            response = self._call_with_retry(
                provider, model, messages, temperature, max_tokens, **kwargs
            )
            response_text = response.content
            model_version = _reported_model_version(response)
            
            # Track cost (approximate based on character count)
            # Note: Actual token counting would require tokenizer
            input_tokens = len(prompt) // 4  # Rough approximation
            output_tokens = len(response_text) // 4
            if system_prompt:
                input_tokens += len(system_prompt) // 4
            
            self.cost_tracker.log_call(model, input_tokens, output_tokens, response_text)
            
            # Cache the response
            if use_cache and self.cache is not None and cache_key:
                ttl = self.config.get("cache_ttl", 3600)  # Default 1 hour
                self.cache.set(
                    cache_key,
                    {"text": response_text, "model_version": model_version},
                    expire=ttl,
                )
                logger.debug(f"Cached response for {cache_key}")
            
            return LLMReply(
                text=response_text,
                reply_source="new",
                model=model,
                model_version=model_version,
            )
            
        except Exception as e:
            logger.error(f"LLM call failed: {e}")
            raise LLMProviderError(f"Failed to call {provider} model {model}: {e}")

    def embed(
        self,
        texts: List[str] | str,
        model: str = "text-embedding-3-large",
        use_cache: bool = True,
    ) -> List[List[float]]:
        """Embed one or more texts via the OpenAI embeddings API.

        Diskcache here is API-cost only (CIP-0015); analysis vectors still
        belong in named cache/output columns.
        """
        if isinstance(texts, str):
            texts = [texts]
        if not texts:
            return []

        cache_key = None
        if use_cache and self.cache is not None:
            import hashlib
            import json

            key_str = json.dumps({"model": model, "texts": texts}, sort_keys=True)
            cache_key = "embed:" + hashlib.sha256(key_str.encode()).hexdigest()
            cached = self.cache.get(cache_key)
            if cached is not None:
                logger.info(f"Embedding cache hit for model {model}")
                return cached

        try:
            from openai import OpenAI
        except ImportError as exc:
            raise LLMConfigError(
                "openai is not installed. Install with: uv sync --extra llm --group dev "
                "(or: pip install 'referia[llm]')"
            ) from exc

        api_keys = self.config.get("api_keys", {})
        api_key = api_keys.get("openai") or os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise LLMConfigError(
                "OpenAI API key not found. Set OPENAI_API_KEY or config api_keys."
            )
        client = OpenAI(api_key=api_key)
        response = self._embed_create_with_retry(client, model, texts)
        ordered = sorted(response.data, key=lambda item: item.index)
        vectors = [list(item.embedding) for item in ordered]
        if use_cache and self.cache is not None and cache_key:
            ttl = self.config.get("cache_ttl", 3600)
            self.cache.set(cache_key, vectors, expire=ttl)
        return vectors

    def _embed_retryable_errors(self) -> tuple:
        """OpenAI errors that embed should retry: 429, timeout, connection."""
        openai_mod = sys.modules.get("openai")
        names = ("RateLimitError", "APITimeoutError", "APIConnectionError")
        return tuple(
            cls
            for name in names
            if isinstance(cls := getattr(openai_mod, name, None), type)
        )

    def _embed_retry_wait(self, exc: BaseException, fallback: float) -> float:
        """Seconds to wait after a retryable embed error.

        Honour Retry-After and the provider's "try again in …" hint, but never
        wait less than ``fallback``. TPM 429s often advertise a few
        milliseconds; retrying that fast with concurrent callers just 429s
        again.
        """
        wait = float(fallback)
        response = getattr(exc, "response", None)
        headers = getattr(response, "headers", None) or {}
        raw = headers.get("retry-after") or headers.get("Retry-After")
        if raw is not None:
            try:
                wait = max(wait, float(raw))
            except (TypeError, ValueError):
                pass
        match = _EMBED_RETRY_WAIT_RE.search(str(exc))
        if match:
            value = float(match.group(1))
            unit = (match.group(2) or "s").lower()
            hinted = value / 1000.0 if unit == "ms" else value
            wait = max(wait, hinted)
        return min(max(wait, 0.05), 60.0)

    def _embed_create_with_retry(self, client: Any, model: str, texts: List[str]):
        """Call embeddings.create, retrying TPM 429s with backoff.

        Chat completions already retry through ``_call_with_retry``. Embed
        used a bare ``embeddings.create``, so a tokens-per-minute 429 failed
        the populate row instead of waiting out the window.
        """
        attempts = int(getattr(self, "retry_attempts", 3) or 3)
        # A TPM window is one minute; three chat-style attempts can still
        # land inside the same saturated window.
        attempts = max(attempts, 8)
        backoff = float(getattr(self, "retry_backoff", 2) or 2)
        retryable = self._embed_retryable_errors()
        for attempt in range(attempts - 1):
            try:
                return client.embeddings.create(model=model, input=texts)
            except retryable as exc:
                # An exhausted quota is also a 429, but waiting does not clear it.
                if getattr(exc, "code", None) == "insufficient_quota":
                    raise
                wait = self._embed_retry_wait(exc, fallback=backoff ** attempt)
                logger.warning(
                    "Embedding call failed (attempt %s/%s), retrying in %.2fs: %s",
                    attempt + 1,
                    attempts,
                    wait,
                    exc,
                )
                time.sleep(wait)
        # The last attempt raises its own error.
        return client.embeddings.create(model=model, input=texts)
    
    def _call_with_retry(
        self, 
        provider: str, 
        model: str, 
        messages: List, 
        temperature: float,
        max_tokens: Optional[int],
        **kwargs
    ):
        """Make LLM call with retry logic."""
        client = self.get_client(provider, model)
        
        # Build kwargs for the call
        call_kwargs = {
            "temperature": temperature,
            **kwargs
        }
        if max_tokens:
            call_kwargs["max_tokens"] = max_tokens
        
        # Implement manual retry if tenacity not available
        if not TENACITY_AVAILABLE:
            import time
            last_error: Exception | None = None
            for attempt in range(self.retry_attempts):
                try:
                    return client.invoke(messages, **call_kwargs)
                except Exception as e:
                    last_error = e
                    if attempt < self.retry_attempts - 1:
                        wait_time = self.retry_backoff ** attempt
                        logger.warning(
                            f"LLM call failed (attempt {attempt + 1}/{self.retry_attempts}), "
                            f"retrying in {wait_time}s: {e}"
                        )
                        time.sleep(wait_time)
            if last_error is None:
                raise LLMProviderError("LLM call not made: retry_attempts is less than 1")
            raise last_error
        else:
            # Use tenacity for retry with exponential backoff
            @retry(
                stop=stop_after_attempt(self.retry_attempts),
                wait=wait_exponential(multiplier=self.retry_backoff, min=1, max=60),
                reraise=True
            )
            def _call():
                return client.invoke(messages, **call_kwargs)
            
            return _call()
    
    def get_cost_summary(self) -> Dict[str, Any]:
        """Get summary of costs and usage."""
        return self.cost_tracker.get_summary()
    
    def reset_cost_tracker(self):
        """Reset the cost tracker."""
        self.cost_tracker = CostTracker(
            budget_per_run=self.config.get("budget_per_run")
        )


# Singleton instance
_llm_manager = None
_llm_manager_lock = threading.Lock()


def get_llm_manager(config: Optional[Dict[str, Any]] = None) -> LLMManager:
    """
    Get the singleton LLM manager instance.
    
    Args:
        config: Configuration dictionary (only used on first call)
        
    Returns:
        LLM manager instance
    """
    global _llm_manager
    if _llm_manager is None:
        with _llm_manager_lock:
            if _llm_manager is None:
                _llm_manager = LLMManager(config)
    return _llm_manager


def reset_llm_manager():
    """Reset the singleton LLM manager (useful for testing)."""
    global _llm_manager
    _llm_manager = None

