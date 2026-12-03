import hmac
import ipaddress

BEARER_PREFIX = "Bearer "
AGENT_USER = "agent"
AGENT_ROUTES = (
    ("GET", "/api/v1/unread"),
    ("GET", "/api/v1/search"),
    ("POST", "/api/v1/items"),
)


def _same_text(expected: str, presented) -> bool:
    if not isinstance(presented, str) or not presented or not presented.isascii():
        return False
    return hmac.compare_digest(expected, presented)


class AgentAccess:
    def __init__(self, key: str, allowed_from, routes):
        self.key = key
        self.networks = tuple(ipaddress.ip_network(entry, strict=False) for entry in allowed_from)
        self.routes = frozenset(routes)

    @classmethod
    def off(cls):
        return cls("", (), ())

    @property
    def is_on(self) -> bool:
        return bool(self.key and self.networks)

    def _is_from_allowed_address(self, remote_address: str) -> bool:
        try:
            address = ipaddress.ip_address(remote_address)
        except ValueError:
            return False
        address = getattr(address, "ipv4_mapped", None) or address
        return any(address in network for network in self.networks)

    def claims(self, remote_address: str, headers) -> bool:
        if not self.is_on or not self._is_from_allowed_address(remote_address or ""):
            return False
        return (headers.get("Authorization") or "").startswith(BEARER_PREFIX)

    def accepts_key(self, headers) -> bool:
        return _same_text(self.key, (headers.get("Authorization") or "")[len(BEARER_PREFIX):])

    def allows(self, method: str, rule: str) -> bool:
        return (method, rule) in self.routes
