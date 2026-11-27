"""Bounded managed AgentCore Web Answer through the Strands MCP client.

An existing IAM-authenticated Gateway target is required; this module provisions
nothing. ``agentcore_web_answer`` defaults to 20 queries (local ceiling 100).
Queries are limited to AWS's 30,000 characters, without truncation. Availability
is currently us-east-1; processing uses geography-based cross-Region inference,
not strictly same-Region processing. Explicit cost consent belongs to the CLI;
``preflight`` is an offline pricing/config gate.
"""

import hashlib
import ipaddress
import json
import logging
import math
import re
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

import boto3
import yaml
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from mcp.client.streamable_http import httpx2, streamable_http_client
from strands.tools.mcp import MCPClient

from .pricing import RunPricingVerifier
from .telemetry import get_active_tracker


@dataclass(frozen=True)
class WebAnswerOptions:
    gateway_url: str
    region: str
    tool_name: str
    max_queries: int = 20


def validate_answer_config(config_path, *, query_count=1):
    """Validate local configuration only; never create a session or artifacts."""
    with Path(config_path).open(encoding="utf-8") as file:
        config = yaml.safe_load(file)
    if not isinstance(config, dict) or not isinstance(config.get("agentcore_web_answer"), dict):
        raise ValueError("Configure agentcore_web_answer for an existing managed WebAnswer Gateway")
    values = config["agentcore_web_answer"]
    if set(values) - {"gateway_url", "region", "tool_name", "max_queries"}:
        raise ValueError("Unsupported agentcore_web_answer options")
    try:
        options = WebAnswerOptions(**values)
    except TypeError:
        raise ValueError("agentcore_web_answer requires gateway_url, region and tool_name") from None
    region = options.region
    if region != "us-east-1":
        raise ValueError("Managed AgentCore Web Answer is currently available only in us-east-1")
    if not isinstance(config.get("amazon_bedrock"), dict) or config["amazon_bedrock"].get("region") != region:
        raise ValueError("agentcore_web_answer.region must match amazon_bedrock.region")
    pattern = rf"https://[a-z0-9](?:[a-z0-9-]{{0,61}}[a-z0-9])?\.gateway\.bedrock-agentcore\.{re.escape(region)}\.amazonaws\.com/mcp"
    if not isinstance(options.gateway_url, str) or not re.fullmatch(pattern, options.gateway_url):
        raise ValueError("Use a canonical regional AWS Gateway HTTPS /mcp URL")
    if not isinstance(options.tool_name, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}___WebAnswer", options.tool_name):
        raise ValueError("tool_name must identify an exact target-prefixed WebAnswer tool")
    if type(options.max_queries) is not int or not 1 <= options.max_queries <= 100:
        raise ValueError("max_queries must be an integer between 1 and 100")
    if type(query_count) is not int or not 1 <= query_count <= options.max_queries:
        raise ValueError("Rubric question count exceeds agentcore_web_answer.max_queries")
    return options


def valid_source_url(url):
    if (not isinstance(url, str) or len(url) > 2048
            or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url)
            or "\\" in url):
        return False
    try:
        parsed = urlsplit(url)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.port not in (None, 80, 443)):
            return False
        hostname = parsed.hostname
        if hostname.lower() == "localhost" or "." not in hostname:
            return False
        try:
            if not ipaddress.ip_address(hostname).is_global:
                return False
        except ValueError:
            if not re.fullmatch(r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+"
                                r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", hostname):
                return False
    except ValueError:
        return False
    return True


def validate_answer_query(query):
    if (not isinstance(query, str) or not query.strip() or len(query) > 30000
            or any((ord(char) < 32 and char not in "\n\r\t") or ord(char) == 127 for char in query)):
        raise ValueError("WebAnswer query must contain 1-30000 characters without unsafe control characters")


def parse_answer_result(result):
    """Validate all answer blocks and block-local citation indices; never truncate."""
    if not isinstance(result, dict) or result.get("status") != "success" or result.get("isError"):
        raise ValueError("Managed WebAnswer failed; no automatic retry was made")
    try:
        if len(json.dumps(result, ensure_ascii=False)) > 200_000:
            raise ValueError("Managed WebAnswer response exceeds local size limit")
    except (TypeError, RecursionError):
        raise ValueError("Malformed managed WebAnswer response") from None
    payload = result.get("structuredContent")
    if payload is None:
        content = result.get("content")
        if not isinstance(content, list) or not 1 <= len(content) <= 100:
            raise ValueError("Malformed managed WebAnswer response")
        # MCP content is markdown, not a JSON-encoded search result.
        blocks = [{"text": block.get("text"), "citations": []}
                  for block in content if isinstance(block, dict) and "text" in block]
    elif isinstance(payload, dict):
        blocks = payload.get("answer")
    else:
        blocks = None
    if not isinstance(blocks, list) or not 1 <= len(blocks) <= 100:
        raise ValueError("Malformed managed WebAnswer answer blocks")
    sources = []
    seen = set()
    texts = []
    citation_count = 0
    cited_blocks = []
    for block in blocks:
        if not isinstance(block, dict):
            raise ValueError("Malformed managed WebAnswer answer block")
        text = block.get("text")
        if (not isinstance(text, str) or not text.strip()
                or any((ord(char) < 32 and char not in "\n\r\t") or ord(char) == 127 for char in text)):
            raise ValueError("Managed WebAnswer returned missing or unsafe text")
        texts.append(text)
        citations = block.get("citations", [])
        if not isinstance(citations, list):
            raise ValueError("Malformed managed WebAnswer citations")
        citation_count += len(citations)
        if citation_count > 100:
            raise ValueError("Managed WebAnswer citations exceed local limit")
        for citation in citations:
            if not isinstance(citation, dict) or not valid_source_url(citation.get("url")):
                raise ValueError("Managed WebAnswer returned an invalid source URL")
            domain = citation.get("domain")
            if domain is not None and (not isinstance(domain, str) or len(domain) > 253
                                       or any(ord(char) < 33 or ord(char) == 127 for char in domain)):
                raise ValueError("Managed WebAnswer returned an invalid source domain")
            if citation["url"] not in seen:
                seen.add(citation["url"])
                sources.append({key: citation[key] for key in ("url", "domain") if key in citation})
        markers = re.findall(r"\[\[(\d+)\]\((.*?)\)\]", text)
        for number, url in markers:
            if (len(number) > 3 or not 1 <= int(number) <= len(citations)
                    or citations[int(number) - 1]["url"] != url):
                raise ValueError("WebAnswer citation marker does not match its returned block-local source")
        local_urls = {citation["url"] for citation in citations}
        for url in re.findall(r"https?://[^\s<>\"']+", text, flags=re.IGNORECASE):
            while url not in local_urls and url and url[-1] in ".,;:!?)\\]}":
                url = url[:-1]
            if url not in local_urls:
                raise ValueError("WebAnswer contains a citation not returned in its source set")
        if text.count("[[") != len(markers):
            raise ValueError("Managed WebAnswer returned a malformed citation marker")
        cited_blocks.append(bool(markers))
    text = "\n\n".join(texts)
    if len(text) > 24000:
        raise ValueError("Managed WebAnswer text exceeds the verification report limit")
    return {"text": text, "sources": sources, "blocks": blocks,
            "citations_present": any(cited_blocks), "evidence_complete": all(cited_blocks)}


class _SigningAuth(httpx2.Auth):
    requires_request_body = True

    def __init__(self, session, options):
        self._session = session
        self._options = options

    def auth_flow(self, request):
        if str(request.url) != self._options.gateway_url:
            raise ValueError("Refusing to sign a nonconfigured Gateway URL")
        try:
            credentials = self._session.get_credentials()
            if credentials is None:
                raise ValueError("No AWS credentials")
            signed = AWSRequest(method=request.method, url=str(request.url),
                                data=request.content, headers=dict(request.headers))
            SigV4Auth(credentials.get_frozen_credentials(), "bedrock-agentcore",
                      self._options.region).add_auth(signed)
            request.headers.update(dict(signed.headers))
        except Exception:
            raise ValueError("Unable to sign AgentCore Gateway request") from None
        yield request


class _PrivateTransportLogs(logging.Filter):
    def filter(self, record):
        record.msg = "AgentCore MCP transport event (private details omitted)"
        record.args = ()
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        return True


class AgentCoreWebAnswer:
    def __init__(self, config_path, *, pricing_verifier=None):
        self.config_path = Path(config_path).expanduser().resolve()
        self.options = validate_answer_config(self.config_path)
        self._digest = hashlib.sha256(self.config_path.read_bytes()).digest()
        tracker = get_active_tracker()
        self._verifier = pricing_verifier or (
            tracker.pricing_verifier if tracker is not None else RunPricingVerifier(self.config_path))
        if self._verifier.config_path != self.config_path:
            raise ValueError("Web Answer and run use different private configurations")
        self._client = None
        self._used = 0
        self._filters = []
        self._call_lock = threading.Lock()

    def _prices(self):
        if hashlib.sha256(self.config_path.read_bytes()).digest() != self._digest:
            raise ValueError("Private model configuration changed; start a new run")
        rates = self._verifier.verify_web_answer(self.options.gateway_url, self.options.tool_name)
        rate = rates.get("request") if isinstance(rates, dict) else None
        if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not math.isfinite(rate) or rate < 0:
            raise ValueError("Managed WebAnswer requires a verified USD per request price")
        return float(rate)

    def preflight(self, *, query_count=1):
        validate_answer_config(self.config_path, query_count=query_count)
        self._prices()

    def __enter__(self):
        if self._client is not None:
            raise ValueError("Web Answer session is already open")
        self.preflight()
        prefixes = ("mcp", "strands.tools.mcp", "httpx2", "httpcore", "botocore", "boto3")
        for name in set(logging.Logger.manager.loggerDict) | set(prefixes):
            if name.startswith(prefixes):
                logger = logging.getLogger(name)
                guard = _PrivateTransportLogs()
                logger.addFilter(guard)
                self._filters.append((logger, guard))
        try:
            session = boto3.Session(**self._verifier.aws_options)
            auth = _SigningAuth(session, self.options)

            @asynccontextmanager
            async def transport():
                async with httpx2.AsyncClient(
                    auth=auth, timeout=httpx2.Timeout(180, connect=15),
                    follow_redirects=False, trust_env=False,
                ) as http:
                    async with streamable_http_client(
                            self.options.gateway_url, http_client=http, max_sse_event_size=262144) as streams:
                        yield streams

            self._client = MCPClient(transport, startup_timeout=30, auto_reconnect=False)
            self._client.__enter__()
            matches = []
            token = None
            for _ in range(10):
                tools = self._client.list_tools_sync(pagination_token=token)
                if len(tools) > 100:
                    raise ValueError("Gateway tool listing exceeds local limit")
                matches.extend(tool for tool in tools if tool.tool_name == self.options.tool_name)
                token = getattr(tools, "pagination_token", None)
                if not token:
                    break
            else:
                raise ValueError("Gateway tool listing exceeds local page limit")
            if len(matches) != 1:
                raise ValueError("Configured managed WebAnswer tool is absent or ambiguous")
            schema = matches[0].tool_spec.get("inputSchema", {}).get("json", {})
            props = schema.get("properties", {})
            if (schema.get("type") != "object" or not isinstance(props, dict)
                    or props.get("query", {}).get("type") != "string"
                    or set(schema.get("required", [])) != {"query"}):
                raise ValueError("Configured managed WebAnswer tool has an incompatible schema")
            return self
        except Exception:
            self.__exit__(None, None, None)
            raise ValueError("Cannot initialize the configured managed WebAnswer tool; private details omitted") from None

    def __exit__(self, *exc):
        try:
            if self._client is not None:
                self._client.__exit__(None, None, None)
        except Exception:
            pass
        finally:
            self._client = None
            for logger, guard in self._filters:
                logger.removeFilter(guard)
            self._filters.clear()

    def answer(self, query):
        validate_answer_query(query)
        with self._call_lock:
            return self._answer(query)

    def _answer(self, query):
        if self._client is None:
            raise ValueError("Open the managed WebAnswer session before querying")
        if self._used >= self.options.max_queries:
            raise ValueError("Managed WebAnswer max_queries exhausted")
        rate = self._prices()
        self._used += 1
        started = time.monotonic()
        try:
            result = self._client.call_tool_sync(
                tool_use_id=f"rubric-answer-{self._used}", name=self.options.tool_name,
                arguments={"query": query},
                read_timeout_seconds=timedelta(seconds=180),
            )
        except Exception:
            tracker = get_active_tracker()
            if tracker is not None:
                tracker.record_answer_call(tool=self.options.tool_name,
                                           duration_sec=time.monotonic() - started, cost_usd=None)
            raise ValueError("Managed WebAnswer failed; no automatic retry was made") from None
        tracker = get_active_tracker()
        if tracker is not None:
            tracker.record_answer_call(
                tool=self.options.tool_name, duration_sec=time.monotonic() - started,
                cost_usd=rate if isinstance(result, dict) and result.get("status") == "success"
                and not result.get("isError") else None)
        return parse_answer_result(result)
