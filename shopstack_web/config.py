"""Settings for the web tier. Environment variables only; NAME_FILE is also
accepted for any setting (see the API's config.py for why)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from . import SERVICE_NAME, __version__

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
LOG_FORMATS = ("json", "text")


class ConfigError(ValueError):
    """A setting is missing or invalid. The service refuses to start."""


def read_setting(env: Mapping[str, str], name: str, default: str | None = None) -> str | None:
    file_path = env.get(f"{name}_FILE")
    if file_path:
        try:
            with open(file_path, encoding="utf-8") as handle:
                return handle.read().strip()
        except OSError as exc:
            raise ConfigError(f"{name}_FILE is set but {file_path} cannot be read ({exc.strerror})") from exc
    value = env.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def _bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    value = read_setting(env, name)
    if value is None:
        return default
    if value.lower() in ("1", "true", "yes", "on"):
        return True
    if value.lower() in ("0", "false", "no", "off"):
        return False
    raise ConfigError(f"{name} must be true or false, got {value!r}")


def _float(env: Mapping[str, str], name: str, default: float, minimum: float, maximum: float) -> float:
    value = read_setting(env, name)
    if value is None:
        return default
    try:
        number = float(value)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {value!r}") from exc
    if not minimum <= number <= maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}, got {number}")
    return number


def _choice(env: Mapping[str, str], name: str, default: str, choices: tuple[str, ...], upper: bool = False) -> str:
    value = read_setting(env, name, default) or default
    value = value.upper() if upper else value.lower()
    if value not in choices:
        raise ConfigError(f"{name} must be one of {', '.join(choices)}, got {value!r}")
    return value


@dataclass(frozen=True)
class Settings:
    api_base_url: str = "http://localhost:8000"
    api_timeout_seconds: float = 3.0
    store_name: str = "ShopStack"
    environment: str = "local"
    app_version: str = __version__
    git_sha: str = "unknown"
    build_time: str = "unknown"
    feature_promo_banner: bool = False
    promo_banner_text: str = "Free shipping on orders over $50 this week!"
    show_build_info: bool = True
    log_level: str = "INFO"
    log_format: str = "json"
    otel_enabled: bool = False
    otel_service_name: str = SERVICE_NAME


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    api_base_url = read_setting(env, "API_BASE_URL", Settings.api_base_url) or Settings.api_base_url
    if not api_base_url.startswith(("http://", "https://")):
        raise ConfigError(f"API_BASE_URL must start with http:// or https://, got {api_base_url!r}")
    d = Settings
    return Settings(
        api_base_url=api_base_url.rstrip("/"),
        api_timeout_seconds=_float(env, "API_TIMEOUT_SECONDS", d.api_timeout_seconds, 0.1, 60),
        store_name=read_setting(env, "STORE_NAME", d.store_name) or d.store_name,
        environment=read_setting(env, "APP_ENV", d.environment) or d.environment,
        app_version=read_setting(env, "APP_VERSION", __version__) or __version__,
        git_sha=read_setting(env, "GIT_SHA", d.git_sha) or d.git_sha,
        build_time=read_setting(env, "BUILD_TIME", d.build_time) or d.build_time,
        feature_promo_banner=_bool(env, "FEATURE_PROMO_BANNER", d.feature_promo_banner),
        promo_banner_text=read_setting(env, "PROMO_BANNER_TEXT", d.promo_banner_text) or d.promo_banner_text,
        show_build_info=_bool(env, "SHOW_BUILD_INFO", d.show_build_info),
        log_level=_choice(env, "LOG_LEVEL", d.log_level, LOG_LEVELS, upper=True),
        log_format=_choice(env, "LOG_FORMAT", d.log_format, LOG_FORMATS),
        otel_enabled=_bool(env, "OTEL_ENABLED", d.otel_enabled),
        otel_service_name=read_setting(env, "OTEL_SERVICE_NAME", SERVICE_NAME) or SERVICE_NAME,
    )
