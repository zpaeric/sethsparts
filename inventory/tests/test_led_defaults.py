"""Brightness and default colour have to survive the round trip.

The controller keeps both in RAM only, so the app stores whatever the board accepted. That
is what makes the Lights page show 50% instead of its own default (the "it goes back to
100%" complaint), and what lets the push button put them back after a board reset.
"""
from unittest import mock

import re
import requests
from django.test import TestCase, override_settings
from django.urls import reverse

from inventory.models import SiteSettings
from inventory.views.setup import _push_led_defaults

from .factories import make_user

LED_ON = override_settings(LED_CONTROLLER_URL="https://led.example.test", LED_CONTROLLER_KEY="secret")


def _ok():
    response = mock.Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {"ok": True}
    return response


@LED_ON
class LedDefaultsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = make_user()

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse("inventory:led_set_defaults")

    @mock.patch("requests.post")
    def test_brightness_is_sent_as_a_fraction_and_remembered_as_a_percentage(self, post):
        post.return_value = _ok()

        self.client.post(self.url, {"brightness": "50"})

        # what the board was told: 0-1, as the firmware requires
        self.assertEqual(post.call_args.kwargs["json"]["brightness"], 0.5)
        # what the app remembers, so the page has something true to show
        self.assertEqual(SiteSettings.load().led_brightness, 50)

    @mock.patch("requests.post")
    def test_the_page_shows_the_remembered_brightness(self, post):
        post.return_value = _ok()
        self.client.post(self.url, {"brightness": "50"})

        page = self.client.get(reverse("inventory:light_controls")).content.decode()

        slider = re.search(r'id="brightness-range"[^>]*value="(\d+)"', page)
        box = re.search(r'id="brightness-number"[^>]*value="(\d+)"', page)
        self.assertIsNotNone(slider, "no slider found")
        self.assertIsNotNone(box, "no number box found")
        self.assertEqual(slider.group(1), "50")
        self.assertEqual(box.group(1), "50")
        self.assertNotIn('value="100"', page)

    @mock.patch("requests.post")
    def test_the_page_offers_a_number_box_for_typing_a_percentage(self, post):
        """The slider is fine for roughly, the box is for exactly -- and it has to show the
        same number the slider does, or the two disagree about what is set."""
        post.return_value = _ok()
        self.client.post(self.url, {"brightness": "30"})

        page = self.client.get(reverse("inventory:light_controls")).content.decode()

        self.assertIn('type="number" name="brightness" min="0" max="100" step="1"', page)
        self.assertIn('value="30"', page)

    @mock.patch("requests.post")
    def test_out_of_range_numbers_are_clamped_to_the_allowed_range(self, post):
        post.return_value = _ok()

        self.client.post(self.url, {"brightness": "150"})
        self.assertEqual(SiteSettings.load().led_brightness, 100)

        self.client.post(self.url, {"brightness": "-5"})
        self.assertEqual(SiteSettings.load().led_brightness, 0)

    @mock.patch("requests.post")
    def test_a_blank_brightness_leaves_the_setting_alone(self, post):
        """Saving the form with the box empty (or only the colour set) must not black the
        lights out by sending zero."""
        post.return_value = _ok()
        site = SiteSettings.load()
        site.led_brightness = 45
        site.save(update_fields=["led_brightness"])

        self.client.post(self.url, {"brightness": ""})

        self.assertNotIn("brightness", post.call_args.kwargs["json"])
        self.assertEqual(SiteSettings.load().led_brightness, 45)

    @mock.patch("requests.post")
    def test_default_colour_is_remembered_as_hex(self, post):
        post.return_value = _ok()

        self.client.post(self.url, {"color": "#3366ff"})

        self.assertEqual(post.call_args.kwargs["json"]["color"], [0x33, 0x66, 0xFF])
        self.assertEqual(SiteSettings.load().led_default_color, "#3366ff")

    @mock.patch("requests.post")
    def test_a_failed_send_does_not_get_remembered(self, post):
        """If the controller never took the value, storing it would be a lie the page then
        displays -- worse than showing the old number."""
        site = SiteSettings.load()
        site.led_brightness = 100
        site.save(update_fields=["led_brightness"])
        post.side_effect = requests.RequestException("no controller")

        self.client.post(self.url, {"brightness": "50"})

        self.assertEqual(SiteSettings.load().led_brightness, 100)

    @mock.patch("requests.post")
    def test_pushing_the_strips_also_sends_the_defaults(self, post):
        site = SiteSettings.load()
        site.led_brightness = 50
        site.led_default_color = "#3366ff"
        site.save()
        post.return_value = _ok()

        ok, detail = _push_led_defaults()

        self.assertTrue(ok, detail)
        self.assertEqual(
            post.call_args.kwargs["json"],
            {"brightness": 0.5, "color": [0x33, 0x66, 0xFF]},
        )
        self.assertEqual(post.call_args.args[0], "https://led.example.test/set_defaults")

    @override_settings(LED_CONTROLLER_URL="")
    def test_the_push_helper_says_so_when_no_controller_is_set(self):
        """Blanking the setting *and* the database field: hardware_config falls back to the
        environment, so clearing only one of them still leaves a URL to post to."""
        site = SiteSettings.load()
        site.led_controller_url = ""
        site.save(update_fields=["led_controller_url"])

        ok, detail = _push_led_defaults()

        self.assertFalse(ok)
        self.assertIn("No LED controller address", detail)
