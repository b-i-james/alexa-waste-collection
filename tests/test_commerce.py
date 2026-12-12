import unittest

from backend import commerce


PRODUCT = "amzn1.adg.product.aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


class CommerceTests(unittest.TestCase):
    def test_directives_are_action_specific_and_use_configured_id(self):
        buy = commerce.directive("Buy", PRODUCT)
        cancel = commerce.directive("Cancel", PRODUCT)
        self.assertEqual(buy["type"], "Connections.SendRequest")
        self.assertEqual(buy["payload"]["InSkillProduct"]["productId"], PRODUCT)
        self.assertNotEqual(buy["token"], cancel["token"])
        self.assertEqual(cancel["name"], "Cancel")
        self.assertEqual(buy, commerce.directive("Buy", PRODUCT))
        for action, product in [("Upsell", PRODUCT), ("Buy", ""), ("Buy", "untrusted"), ("Buy", None)]:
            with self.subTest(action=action, product=product), self.assertRaises(ValueError):
                commerce.directive(action, product)

    def test_all_results_produce_safe_continuation_not_entitlement(self):
        for action in ("Buy", "Cancel"):
            for result in ("ACCEPTED", "PENDING_PURCHASE", "DECLINED", "ALREADY_PURCHASED", "ERROR"):
                request = {"type": "Connections.Response", "name": action,
                           "token": commerce.directive(action, PRODUCT)["token"],
                           "status": {"code": "200"},
                           "payload": {"productId": PRODUCT, "purchaseResult": result}}
                with self.subTest(action=action, result=result):
                    self.assertTrue(commerce.valid_response(request, PRODUCT))
                    self.assertEqual(commerce.response_outcome(request, PRODUCT), "You can continue in your settings.")

    def test_malformed_or_mismatched_callbacks_do_not_leak_details(self):
        examples = [None, {}, {"type": "Connections.Response", "name": []},
                    {"type": "Connections.Response", "name": "Buy", "token": "secret"},
                    {"type": "Connections.Response", "name": "Buy",
                     "token": commerce.directive("Buy", PRODUCT)["token"],
                     "status": {"code": "200"},
                     "payload": {"productId": "wrong", "purchaseResult": "ACCEPTED", "message": "secret"}}]
        for request in examples:
            self.assertFalse(commerce.valid_response(request, PRODUCT))
            self.assertEqual(commerce.response_outcome(request, PRODUCT), "You can continue in your settings.")
        self.assertEqual(commerce.response_outcome({}, None), "You can continue in your settings.")


if __name__ == "__main__":
    unittest.main()
