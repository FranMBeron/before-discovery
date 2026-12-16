import unittest

from mock_provider import Provider, ScriptedProvider


class ScriptedProviderTests(unittest.TestCase):
    def test_calls_are_sequential_and_allow_invalid_proposals(self):
        provider = ScriptedProvider([{}, {"name": "unregistered"}])
        client: Provider = provider
        self.assertEqual(client.propose("", 2), ({}, 2))
        self.assertEqual(client.propose("second turn", 100), ({"name": "unregistered"}, 2))
        with self.assertRaises(ValueError):
            provider.propose("extra", 2)
        self.assertEqual(provider.calls, ["", "second turn"])

    def test_script_and_call_history_are_defensive_copies(self):
        reply = {"arguments": {"indices": [1]}}
        script = [reply, reply]
        provider = ScriptedProvider(script)
        reply["arguments"]["indices"].append(2)
        script.clear()
        result, _ = provider.propose("first", 2)
        result["arguments"]["indices"].clear()
        provider.calls.clear()
        self.assertEqual(provider.propose("next", 2), ({"arguments": {"indices": [1]}}, 2))
        self.assertEqual(provider.calls, ["first", "next"])

    def test_rejected_requests_do_not_consume_replies(self):
        provider = ScriptedProvider([{"value": 42}])
        for cap in (True, False, None, 1, -1, 2.0, "2"):
            with self.subTest(cap=cap), self.assertRaises(ValueError):
                provider.propose("test", cap)
        for context in (None, {}, 0, b"text", "\ud800", "é" * 32769):
            with self.assertRaises(ValueError):
                provider.propose(context, 2)
        self.assertEqual(provider.calls, [])
        self.assertEqual(provider.propose("é" * 32768, 2), ({"value": 42}, 2))

    def test_rejects_non_json_or_unbounded_scripts(self):
        cycle = {}
        cycle["loop"] = cycle
        for replies in (None, {}, ({},), [None], [[]], [cycle], [{1: 2}], [{"x": (1,)}],
                        [{"x": float("inf")}], [{"x": "\ud800"}], [{"x": 2**5000}],
                        [{"x": "a" * (2**20 + 1)}], [{"x": [None] * 20000}]):
            with self.assertRaises(ValueError):
                ScriptedProvider(replies)
