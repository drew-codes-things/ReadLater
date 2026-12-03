import ipaddress
import os
from dataclasses import dataclass
from pathlib import Path

AUTH_MODES = ("builtin", "proxy", "local")
SECURE_COOKIE_CHOICES = ("auto", "true", "false")
ENV_FILE = Path(".env")
LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")
MIN_AGENT_KEY_LENGTH = 40
MIN_AGENT_KEY_DISTINCT_CHARACTERS = 12
MOST_AGENT_ADDRESSES = 256
IPV4_MAPPED_NETWORK = ipaddress.ip_network("::ffff:0:0/96")
DEFAULT_PORT = 8099
DEFAULT_USER_HEADER = "X-Forwarded-User"


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    bind_host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    auth_mode: str = "builtin"
    trusted_proxies: tuple[str, ...] = ()
    user_header: str = DEFAULT_USER_HEADER
    allowed_users: tuple[str, ...] = ()
    local_user: str = "local"
    secret_key: str = ""
    secure_cookies: str = "auto"
    agent_key: str = ""
    agent_allowed_from: tuple[str, ...] = ()
    allowed_hosts: tuple[str, ...] = ()

    @property
    def database_path(self) -> Path:
        return self.data_dir / "read-later.db"


def _text(name: str, default: str) -> str:
    value = os.getenv(name)
    return (default if value is None else value).strip()


def _number(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = _text(name, str(default))
    try:
        value = int(raw)
    except ValueError as error:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}") from error
    if not minimum <= value <= maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}, got {value}")
    return value


def _list(name: str, default: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in _text(name, default).split(",") if part.strip())


def _check_networks(name: str, entries: tuple[str, ...]) -> None:
    if not entries:
        raise ConfigError(f"{name} needs at least one address: AUTH_MODE=proxy trusts the user header only from the proxy named there")
    for entry in entries:
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError as error:
            raise ConfigError(f"{name} has {entry!r}, which is not an address or network") from error
        if _has_host_bits(entry):
            raise ConfigError(f"{name} has {entry!r}, which has host bits set; write {network} for the network "
                              f"or {entry.split('/')[0]} for one address")
        if network.num_addresses > 1 and not network.is_private:
            raise ConfigError(f"{name} has {entry!r}, which reaches public addresses; list the proxy's own address "
                              "or a private network")


def _has_host_bits(entry: str) -> bool:
    try:
        ipaddress.ip_network(entry, strict=True)
    except ValueError:
        return True
    return False


def _agent_key() -> str:
    value = _text("AGENT_KEY", "")
    if not value:
        return ""
    if len(value) < MIN_AGENT_KEY_LENGTH or not value.isascii() or not value.isprintable() or " " in value:
        raise ConfigError(f"AGENT_KEY must be at least {MIN_AGENT_KEY_LENGTH} plain ASCII characters without spaces")
    if len(set(value)) < MIN_AGENT_KEY_DISTINCT_CHARACTERS:
        raise ConfigError(f"AGENT_KEY must use at least {MIN_AGENT_KEY_DISTINCT_CHARACTERS} different characters; "
                          "make one with python3 -c 'import secrets; print(secrets.token_urlsafe(32))'")
    return value


def _agent_network(entry: str):
    try:
        network = ipaddress.ip_network(entry, strict=True)
    except ValueError as error:
        raise ConfigError(f"AGENT_ALLOWED_FROM has {entry!r}, which is not an address or a network without host bits") from error
    if network.version == 6 and network.overlaps(IPV4_MAPPED_NETWORK):
        raise ConfigError(f"AGENT_ALLOWED_FROM has {entry!r}, which covers IPv4-mapped addresses; write the IPv4 address instead")
    if network.network_address.is_unspecified or not (network.is_private or network.is_loopback):
        raise ConfigError(f"AGENT_ALLOWED_FROM has {entry!r}, which is not a private or loopback address")
    if network.num_addresses > MOST_AGENT_ADDRESSES:
        raise ConfigError(f"AGENT_ALLOWED_FROM has {entry!r}, which is wider than {MOST_AGENT_ADDRESSES} addresses; "
                          "name the one machine that may use the key")
    return network


def _check_proxies_cannot_borrow_the_key(trusted_proxies: tuple[str, ...], agent_networks) -> None:
    for entry in trusted_proxies:
        proxy = ipaddress.ip_network(entry, strict=False)
        if not proxy.is_loopback:
            raise ConfigError(f"TRUSTED_PROXIES has {entry!r} while AGENT_KEY is set: only loopback may be trusted for the user header, "
                              "because anything else on the network could then act as the signed-in user")
        if any(proxy.version == network.version and proxy.overlaps(network) for network in agent_networks):
            raise ConfigError(f"TRUSTED_PROXIES {entry!r} covers an AGENT_ALLOWED_FROM address")


def _agent_allowed_from(agent_key: str, trusted_proxies: tuple[str, ...]) -> tuple[str, ...]:
    entries = _list("AGENT_ALLOWED_FROM", "")
    if not agent_key and not entries:
        return ()
    if not agent_key:
        raise ConfigError("AGENT_ALLOWED_FROM does nothing without AGENT_KEY")
    if not entries:
        raise ConfigError("AGENT_KEY needs AGENT_ALLOWED_FROM: the address of the one machine that may use it")
    networks = [_agent_network(entry) for entry in entries]
    _check_proxies_cannot_borrow_the_key(trusted_proxies, networks)
    return entries


def read_env_file(path: Path = ENV_FILE) -> None:
    if not path.is_file():
        return
    for number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        name, separator, value = line.partition("=")
        if not separator or not name.strip():
            raise ConfigError(f"{path}:{number} should look like NAME=value")
        os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


def load_settings() -> Settings:
    read_env_file()
    auth_mode = _text("AUTH_MODE", "builtin").lower()
    if auth_mode not in AUTH_MODES:
        raise ConfigError(f"AUTH_MODE must be one of {', '.join(AUTH_MODES)}, got {auth_mode!r}")
    bind_host = _text("BIND_HOST", "127.0.0.1")
    if auth_mode == "local" and bind_host not in LOOPBACK_HOSTS:
        raise ConfigError("AUTH_MODE=local has no sign-in, so BIND_HOST must be 127.0.0.1, ::1 or localhost")
    trusted_proxies = _list("TRUSTED_PROXIES", "")
    if auth_mode == "proxy" or trusted_proxies:
        _check_networks("TRUSTED_PROXIES", trusted_proxies)
    secure_cookies = _text("SECURE_COOKIES", "auto").lower()
    if secure_cookies not in SECURE_COOKIE_CHOICES:
        raise ConfigError(f"SECURE_COOKIES must be one of {', '.join(SECURE_COOKIE_CHOICES)}, got {secure_cookies!r}")
    user_header = _text("USER_HEADER", DEFAULT_USER_HEADER)
    if not user_header:
        raise ConfigError("USER_HEADER cannot be empty")
    agent_key = _agent_key()
    return Settings(
        data_dir=Path(_text("DATA_DIR", "./data")).resolve(),
        bind_host=bind_host,
        port=_number("PORT", DEFAULT_PORT, 1, 65535),
        auth_mode=auth_mode,
        trusted_proxies=trusted_proxies,
        agent_key=agent_key,
        agent_allowed_from=_agent_allowed_from(agent_key, trusted_proxies),
        user_header=user_header,
        allowed_users=_list("ALLOWED_USERS", ""),
        local_user=_text("LOCAL_USER", "local") or "local",
        secret_key=_text("SECRET_KEY", ""),
        secure_cookies=secure_cookies,
        allowed_hosts=tuple(host.lower() for host in _list("ALLOWED_HOSTS", "")),
    )
