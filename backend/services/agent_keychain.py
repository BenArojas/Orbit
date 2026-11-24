"""The Keychain is the only persistent credential store."""
import asyncio
import sys

from models.agent_runtime import ProviderId

class KeychainUnavailable(RuntimeError):
    pass


class KeyStore:
    service = "com.orbit.desktop.agent.openai"
    account = "api-key"

    def __init__(self, provider: ProviderId = "openai"):
        self.service = f"com.orbit.desktop.agent.{provider}"

    def _query(self):
        if sys.platform != "darwin":
            raise KeychainUnavailable
        try:
            import Security as sec
        except ImportError:
            raise KeychainUnavailable from None
        return sec, {
            sec.kSecClass: sec.kSecClassGenericPassword,
            sec.kSecAttrService: self.service,
            sec.kSecAttrAccount: self.account,
            sec.kSecAttrSynchronizable: False,
        }

    def _load(self, *, data=True):
        sec, query = self._query()
        result, value = sec.SecItemCopyMatching(
            {**query, sec.kSecReturnData if data else sec.kSecReturnAttributes: True}, None,
        )
        if result == sec.errSecItemNotFound:
            return None
        if result != sec.errSecSuccess:
            raise KeychainUnavailable
        return bytes(value).decode() if data else True

    async def status(self):
        try:
            return "configured" if await asyncio.to_thread(self._load, data=False) else "missing"
        except KeychainUnavailable:
            return "unavailable"

    async def load(self):
        return await asyncio.to_thread(self._load)

    def _save(self, key):
        sec, query = self._query()
        attributes = {sec.kSecValueData: key.encode()}
        result = sec.SecItemUpdate(query, attributes)
        if result == sec.errSecItemNotFound:
            result, _ = sec.SecItemAdd({**query, **attributes}, None)
        if result != sec.errSecSuccess:
            raise KeychainUnavailable

    async def save(self, key):
        await asyncio.to_thread(self._save, key)

    def _delete(self):
        sec, query = self._query()
        if sec.SecItemDelete(query) not in (sec.errSecSuccess, sec.errSecItemNotFound):
            raise KeychainUnavailable

    async def delete(self):
        await asyncio.to_thread(self._delete)
