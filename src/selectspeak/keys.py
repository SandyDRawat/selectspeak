"""API keys for cloud providers.

Keys are kept in the operating system's credential store (macOS Keychain, Windows Credential
Manager, Secret Service on Linux) through `keyring`. An environment variable works too, which is
handy on servers or Linux systems without a keyring. Keys are never written to the config file.
"""

from __future__ import annotations

import logging
import os

SERVICE = "selectspeak"
log = logging.getLogger(__name__)


def _keyring():
    try:
        import keyring

        return keyring
    except ImportError:  # pragma: no cover - keyring is a dependency, but stay usable without it
        return None


def get(provider: str, env_var: str | None = None) -> str | None:
    """The key for `provider`: the environment variable first, then the OS credential store."""
    if env_var and os.environ.get(env_var):
        return os.environ[env_var]
    kr = _keyring()
    if kr is None:
        return None
    try:
        return kr.get_password(SERVICE, provider)
    except Exception as e:  # no usable backend, locked keychain, ...
        log.debug("keyring unavailable: %s", e)
        return None


def set(provider: str, key: str) -> None:  # noqa: A001 - mirrors keyring's API
    kr = _keyring()
    if kr is None:
        raise RuntimeError("keyring is not installed; set the provider's environment variable instead")
    kr.set_password(SERVICE, provider, key.strip())


def delete(provider: str) -> bool:
    kr = _keyring()
    if kr is None:
        return False
    try:
        kr.delete_password(SERVICE, provider)
        return True
    except Exception:
        return False
