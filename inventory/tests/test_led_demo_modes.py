"""Demo mode can be asked for by name, not merely switched on.

The firmware knows four patterns — comet, wave, theater, twinkle — but the app used to send a
bare {"on": true}, so only the first was ever reachable from the Lights page. The names are
whitelisted here so a form can't send the board something it has never heard of.
"""
from unittest import mock

from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse

from .factories import make_user

LED_ON = override_settings(LED_CONTROLLER_URL="https://led.example.test", LED_CONTROLLER_KEY="secret")


def _ok():
    response = mock.Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {"ok": True}
    return response


@LED_ON
class DemoModeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = make_user()

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse("inventory:led_demo")

    @mock.patch("requests.post")
    def test_each_pattern_is_sent_by_name(self, post):
        post.return_value = _ok()

        for mode in ("comet", "wave", "theater", "twinkle"):
            with self.subTest(mode=mode):
                self.client.post(self.url, {"on": "1", "mode": mode})
                self.assertEqual(post.call_args.kwargs["json"], {"on": True, "mode": mode})

    @mock.patch("requests.post")
    def test_an_unknown_pattern_is_refused_without_touching_the_board(self, post):
        post.return_value = _ok()

        resp = self.client.post(self.url, {"on": "1", "mode": "disco"}, follow=True)

        post.assert_not_called()
        said = " ".join(str(m) for m in get_messages(resp.wsgi_request))
        self.assertIn("Unknown demo pattern", said)

    @mock.patch("requests.post")
    def test_no_named_pattern_falls_back_to_the_comet(self, post):
        post.return_value = _ok()

        self.client.post(self.url, {"on": "1"})

        self.assertEqual(post.call_args.kwargs["json"], {"on": True, "mode": "comet"})

    @mock.patch("requests.post")
    def test_naming_the_pattern_is_case_insensitive(self, post):
        post.return_value = _ok()

        self.client.post(self.url, {"on": "1", "mode": "Wave"})

        self.assertEqual(post.call_args.kwargs["json"]["mode"], "wave")

    def test_the_page_offers_every_pattern_by_name(self):
        page = self.client.get(reverse("inventory:light_controls")).content.decode()

        for label in ("Comet chase", "Rainbow wave", "Theater chase", "Twinkle"):
            with self.subTest(label=label):
                self.assertIn(label, page)
