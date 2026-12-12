import unittest

from backend import setup_address


class SetupAddressTests(unittest.TestCase):
    def test_manual_capture_fields_trim_and_normalize_state_and_zip(self):
        self.assertEqual(setup_address.manual_address({
            "setupStreet": {"text": "  12 Main St "}, "setupCity": "New York",
            "setupState": {"text": "new york"}, "setupZip": "10001-1234",
        }), {"street": "12 Main St", "city": "New York", "region": "NY", "zip": "10001-1234"})

    def test_alexa_device_address_normalizes_and_requires_us(self):
        self.assertEqual(setup_address.alexa_address({
            "addressLine1": "12 Main St", "city": "New York", "stateOrRegion": "NY",
            "postalCode": "10001 1234", "countryCode": "us",
        }), {"street": "12 Main St", "city": "New York", "region": "NY", "zip": "10001-1234"})
        for country in ("CA", "GB"):
            with self.subTest(country=country), self.assertRaisesRegex(ValueError, "United States"):
                setup_address.alexa_address({"addressLine1": "12 Main St", "city": "Toronto",
                    "stateOrRegion": "Ontario", "postalCode": "M5V", "countryCode": country})

    def test_errors_never_echo_address_data(self):
        with self.assertRaises(ValueError) as raised:
            setup_address.manual_address({"setupStreet": "Sensitive Road", "setupCity": "X",
                                          "setupState": "bad", "setupZip": "bad"})
        self.assertNotIn("Sensitive Road", str(raised.exception))

    def test_local_match_requires_exact_city_and_state(self):
        available = lambda provider: provider["id"] in {
            "city-of-pittsburgh", "city-of-san-antonio", "seattle-public-utilities",
            "city-of-austin-tx", "new-york-city"
        }
        self.assertEqual(setup_address.local_providers(
            {"city": " Pittsburgh ", "region": "pennsylvania", "street": "private"}, available),
            ["city-of-pittsburgh"])
        self.assertEqual(setup_address.local_providers(
            {"city": "Seattle", "region": "WA"}, available), ["seattle-public-utilities"])
        self.assertEqual(setup_address.local_providers(
            {"city": "Austin", "region": "TX"}, available), ["city-of-austin-tx"])
        self.assertEqual(setup_address.local_providers(
            {"city": "Somewhere", "region": "TX"}, available), [])
        self.assertEqual(setup_address.local_providers(
            {"city": "Pittsburgh", "region": "OH"}, available), [])

    def test_provider_values_match_existing_provider_parser_shapes(self):
        address = {"street": "123 Main St", "city": "Pittsburgh", "region": "PA", "zip": "15222"}
        self.assertEqual(setup_address.provider_values("city-of-pittsburgh", address),
                         {"house_number": "123", "street_name": "Main St", "zipcode": "15222"})
        self.assertEqual(setup_address.provider_values("new-york-city", address),
                         {"address": "123 Main St, Pittsburgh, PA, 15222"})
        for provider in ("seattle-public-utilities", "city-of-san-antonio", "city-of-tallahassee"):
            self.assertEqual(setup_address.provider_values(provider, address), {"address": "123 Main St"})
        self.assertEqual(setup_address.provider_values("city-of-pittsburgh", address | {"zip": "15222-1234"}),
                         {"house_number": "123", "street_name": "Main St", "zipcode": "15222"})

    def test_nyc_matches_borough_names_and_manual_address_needs_zip(self):
        self.assertEqual(setup_address.local_providers({"city": "Brooklyn", "region": "NY"}, lambda p: True),
                         ["new-york-city"])
        with self.assertRaisesRegex(ValueError, "ZIP code"):
            setup_address.manual_address({"setupStreet": "12 Main St", "setupCity": "New York", "setupState": "NY"})


if __name__ == "__main__":
    unittest.main()
