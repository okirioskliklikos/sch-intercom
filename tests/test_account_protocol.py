import unittest
from shared.account import encode_request,decode_request,encode_message,decode_message,MAX_PAYLOAD
from client.account import AccountState

class AccountProtocolTests(unittest.TestCase):
    def test_roundtrip(self):
        data=decode_request(encode_request("login","12345678",user="demo",**{"pass":"fake"}))
        self.assertEqual(data["user"],"demo")
        self.assertEqual(decode_message(encode_message("state",enabled=True,available=False)),
                         {"op":"state","enabled":True,"available":False})
        self.assertNotIn("other",decode_request(b'{"op":"logout","req":"12345678","token":"'+b'0'*64+b'","other":1}'))
        for invalid in (b"x"* (MAX_PAYLOAD+1), b'{}',b'{"op":[]}',b'{"op":"login"}'):
            with self.assertRaises(ValueError):decode_request(invalid)

    def test_old_manager(self):
        state=AccountState()
        self.assertFalse(state.enabled)
        self.assertFalse(state.request("login",user="demo",**{"pass":"fake"}))
        state.message({"op":"state","enabled":True,"available":True})
        self.assertTrue(state.enabled)
        state.disconnect()
        self.assertTrue(state.enabled)
        self.assertFalse(state.connected)
