import unittest
from client.account import AccountState
from shared import chat
from shared.audio import encode_chat, HEADER_BYTES


class Protocol(unittest.TestCase):
    def test_request(self):
        frame = chat.encode_request("send", "12345678", "a" * 64, conv="direct", text="α", extra=True)
        self.assertEqual(frame[:4], b"SICC")
        self.assertNotIn("extra", chat.decode_request(frame[6:]))
        self.assertEqual(chat.decode_request(frame[6:])["text"], "α")
        for value in ("", " " * 20, "x" * 501):
            with self.assertRaises(ValueError):
                chat.encode_request("send", "12345678", "a" * 64, conv="direct", text=value)

    def test_limits(self):
        frame = encode_chat("list", convs=[], other=True)
        self.assertEqual(chat.decode_message(frame[HEADER_BYTES:])["convs"], [])
        for payload in (b"{}", b" " * 65537, b'{"op":"list","convs":[{}]}'):
            with self.assertRaises(ValueError):
                chat.decode_message(payload)

    def test_legacy_and_exit(self):
        account = AccountState()
        sent = []
        account.begin_connection(lambda f: sent.append(f) or True)
        account.available = account.connected = True
        account.token = "a" * 64
        self.assertFalse(account.chat.request("open", "direct"))
        self.assertFalse(sent)
        account.chat.receive(dict(op="list", convs=[]))
        self.assertTrue(account.chat.request("open", "direct"))
        account.chat.drafts["direct"] = "α"
        account._clear()
        self.assertFalse(account.chat.drafts)
        self.assertFalse(account.chat.ready)
