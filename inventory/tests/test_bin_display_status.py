"""The "Check the displays" control on the Lights page.

It reads the gateway's `/status`, which reports each display's build, its cabinet, whether it
is answering, and its sent/missed counts, plus the master's own build. The page then answers
"which build is on which board" without opening a cabinet.

Same best-effort rule as pushing: an unreachable or misconfigured gateway is a sentence on
the page, never an error page, and "nothing configured" is not a failure at all.
"""
from unittest import mock

import requests
from django.test import TestCase, override_settings
from django.urls import reverse

from inventory.models import SiteSettings
from inventory.site_config import get_site_settings
from inventory.views.lights import fetch_bin_display_status

from .factories import make_user

DISPLAY_ON = override_settings(
    BIN_DISPLAY_URL="http://192.168.1.60", BIN_DISPLAY_KEY="secret"
)

STATUS = {
    "group": 0,
    "channel": 6,
    "espnow": True,
    "ip": "192.168.1.60",
    "gateway_build": "2026-10-15 13:20 PDT",
    "receivers": [
        {
            "mac": "24:6F:28:AA:BB:CC",
            "group": 1,
            "build": "2026-10-15 13:20 PDT",
            "acked": True,
            "sent": 3,
            "missed": 0,
        },
        {
            "mac": "24:6F:28:AA:BB:CD",
            "group": 2,
            "build": "",
            "acked": False,
            "sent": 0,
            "missed": 2,
        },
    ],
}


class FetchBinDisplayStatusTests(TestCase):
    @DISPLAY_ON
    @mock.patch("requests.get")
    def test_asks_the_gateway_for_its_status(self, get):
        get.return_value.json.return_value = STATUS
        get.return_value.raise_for_status.return_value = None

        data, error = fetch_bin_display_status()

        self.assertIsNone(error)
        self.assertEqual(data["gateway_build"], "2026-10-15 13:20 PDT")
        self.assertTrue(get.call_args.args[0].endswith("/status"))
        self.assertEqual(get.call_args.kwargs["headers"]["X-Api-Key"], "secret")
        self.assertEqual(get.call_args.kwargs["timeout"], 3)

    @override_settings(BIN_DISPLAY_URL="", BIN_DISPLAY_KEY="")
    @mock.patch("requests.get")
    def test_no_display_configured_makes_no_request_and_no_noise(self, get):
        data, error = fetch_bin_display_status()

        self.assertIsNone(data)
        self.assertIsNone(error, "not configured is not something the user should see")
        get.assert_not_called()

    @DISPLAY_ON
    @mock.patch("requests.get", side_effect=requests.ConnectionError("refused"))
    def test_an_unreachable_gateway_is_reported_not_raised(self, get):
        data, error = fetch_bin_display_status()

        self.assertIsNone(data)
        self.assertIn("refused", error)

    @DISPLAY_ON
    @mock.patch("requests.get")
    def test_an_address_that_is_not_the_gateway_says_so_plainly(self, get):
        """A web page or a captive portal on that address sends HTML, not JSON."""
        get.return_value.raise_for_status.return_value = None
        get.return_value.json.side_effect = ValueError("no json")

        data, error = fetch_bin_display_status()

        self.assertIsNone(data)
        self.assertIn("not like the gateway", error)


class ThePageShowsTheDisplaysTests(TestCase):
    def setUp(self):
        self.user = make_user(username="wizard")
        self.client.force_login(self.user)
        self.site = get_site_settings() or SiteSettings.objects.create()

    def test_the_page_offers_the_check(self):
        response = self.client.get(reverse("inventory:setup_lights"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Check the displays")

    @DISPLAY_ON
    @mock.patch("requests.get")
    def test_each_display_is_listed_with_its_build_and_state(self, get):
        get.return_value.json.return_value = STATUS
        get.return_value.raise_for_status.return_value = None

        response = self.client.get(reverse("inventory:setup_lights") + "?check=1")

        self.assertContains(response, "24:6F:28:AA:BB:CC")
        self.assertContains(response, "24:6F:28:AA:BB:CD")
        self.assertContains(response, "2026-10-15 13:20 PDT")
        self.assertContains(response, "no answer", msg_prefix="the silent display is flagged")
        self.assertContains(response, "not announced since the update")

    @override_settings(BIN_DISPLAY_URL="", BIN_DISPLAY_KEY="")
    def test_asking_with_no_address_says_so_and_still_renders(self):
        response = self.client.get(reverse("inventory:setup_lights") + "?check=1")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No display address set yet.")

    @DISPLAY_ON
    @mock.patch("requests.get", side_effect=requests.ConnectionError("no route"))
    def test_an_unreachable_gateway_is_a_sentence_not_an_error_page(self, get):
        response = self.client.get(reverse("inventory:setup_lights") + "?check=1")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ask the display")
        self.assertContains(response, "no route")

    @DISPLAY_ON
    @mock.patch("requests.get")
    def test_a_gateway_with_no_displays_configured_says_what_to_do(self, get):
        get.return_value.json.return_value = dict(STATUS, receivers=[])
        get.return_value.raise_for_status.return_value = None

        response = self.client.get(reverse("inventory:setup_lights") + "?check=1")

        self.assertContains(response, "no displays configured yet")
