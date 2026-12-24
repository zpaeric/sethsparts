"""The 7-segment bin display (the ESP32 gateway in esp32-bin-display/).

The app POSTs the located location to an ESP32, which re-broadcasts it over ESP-NOW to the
display nodes. A display belongs to one cabinet and shows the drawer in its left pair and
the bin inside that drawer in its right pair — so the packet says which cabinet, where in
it, and which bin. Contracts worth pinning, because all of them are quiet when they break:

1. **A display that is off, unplugged, or on the wrong WiFi channel must never turn a
   working locate into an error page.** Same best-effort rule `_locate_drawer` already
   follows for the Pi: the LEDs that did work stay reported as working.
2. **"No display configured" is not a failure.** An install that has never set the address
   must behave exactly as it did before this feature existed — no request, no warning.
3. **The drawer number is its position in its own cabinet, not the digits in its label.**
   The label is free text written to be read by a person; scraping digits out of it turns
   "col1 row07" into 1, from the "1" in "col1".
"""
from unittest import mock

import requests
from django.test import TestCase, override_settings
from django.urls import reverse

from inventory.models import SiteSettings
from inventory.site_config import get_site_settings
from inventory.views.lights import drawer_number, push_bin_display

from .factories import (
    make_bin,
    make_container,
    make_drawer,
    make_part,
    make_stock,
    make_user,
)

DISPLAY_ON = override_settings(
    BIN_DISPLAY_URL="http://192.168.1.60", BIN_DISPLAY_KEY="secret"
)


class PushBinDisplayTests(TestCase):
    @DISPLAY_ON
    @mock.patch("requests.post")
    def test_posts_the_bin_to_the_bin_endpoint(self, post):
        post.return_value.raise_for_status.return_value = None

        sent, error = push_bin_display(7)

        self.assertTrue(sent)
        self.assertIsNone(error)
        post.assert_called_once()
        self.assertTrue(post.call_args.args[0].endswith("/bin"))
        self.assertEqual(post.call_args.kwargs["json"], {"group": 0, "bin": 7, "drawer": 0})
        self.assertEqual(post.call_args.kwargs["headers"]["X-Api-Key"], "secret")

    @DISPLAY_ON
    @mock.patch("requests.post")
    def test_the_drawer_rides_along_with_the_bin(self, post):
        """Both numbers go in one request: the display needs the pair, and a second round
        trip would leave the two pairs briefly disagreeing."""
        post.return_value.raise_for_status.return_value = None
        container = make_container(number=3)
        for n in range(1, 13):
            make_drawer(container, label=f"drawer {n:02d}")
        drawer = next(d for d in container.drawers.all() if d.label == "drawer 12")

        push_bin_display(7, drawer)

        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["group"], 3, "the cabinet the drawer is in")
        self.assertEqual(payload["drawer"], 12, "its position in that cabinet")
        self.assertEqual(payload["bin"], 7)

    @DISPLAY_ON
    @mock.patch("requests.post")
    def test_a_bin_number_over_sixteen_reaches_the_wire(self, post):
        """Screw rows hold up to 50 bins, so the bin is not a 1-16 grid coordinate."""
        post.return_value.raise_for_status.return_value = None
        container = make_container(number=2, container_type="screws")
        row = make_drawer(container, label="col1 row01")

        push_bin_display(50, row)

        self.assertEqual(post.call_args.kwargs["json"], {"group": 2, "bin": 50, "drawer": 1})

    @DISPLAY_ON
    @mock.patch("requests.post")
    def test_zero_means_blank_and_is_still_sent(self, post):
        """A drawer-level locate knows no bin, and 0 is how the display is told to blank
        rather than guess. It must reach the wire, not be swallowed as falsy."""
        post.return_value.raise_for_status.return_value = None

        sent, _ = push_bin_display(0)

        self.assertTrue(sent)
        self.assertEqual(post.call_args.kwargs["json"], {"group": 0, "bin": 0, "drawer": 0})

    @DISPLAY_ON
    @mock.patch("requests.post")
    def test_a_trailing_slash_on_the_url_does_not_double_up(self, post):
        post.return_value.raise_for_status.return_value = None

        with override_settings(BIN_DISPLAY_URL="http://192.168.1.60/"):
            push_bin_display(3)

        self.assertEqual(post.call_args.args[0], "http://192.168.1.60/bin")

    @override_settings(BIN_DISPLAY_URL="", BIN_DISPLAY_KEY="")
    @mock.patch("requests.post")
    def test_no_display_configured_makes_no_request_and_no_noise(self, post):
        sent, error = push_bin_display(5)

        self.assertFalse(sent)
        self.assertIsNone(error, "not configured is not an error the user should see")
        post.assert_not_called()

    @DISPLAY_ON
    @mock.patch("requests.post", side_effect=requests.ConnectionError("refused"))
    def test_an_unreachable_display_is_reported_not_raised(self, post):
        sent, error = push_bin_display(4)

        self.assertFalse(sent)
        self.assertIn("refused", error)

    @DISPLAY_ON
    @mock.patch("requests.post")
    def test_a_nonsense_bin_becomes_a_blank_not_a_crash(self, post):
        post.return_value.raise_for_status.return_value = None

        sent, _ = push_bin_display("not a number")

        self.assertTrue(sent)
        self.assertEqual(post.call_args.kwargs["json"]["bin"], 0)

    @DISPLAY_ON
    @mock.patch("requests.post")
    def test_a_screw_row_shows_its_own_number_not_the_one_in_its_column_name(self, post):
        """The regression this version exists for: "col1 row07" must not read as 1."""
        post.return_value.raise_for_status.return_value = None
        container = make_container(number=2, container_type="screws")
        for n in range(1, 4):
            make_drawer(container, label=f"col1 row{n:02d}")
        row = make_drawer(container, label="col2 row01")

        push_bin_display(5, row)

        self.assertEqual(post.call_args.kwargs["json"]["drawer"], 4)


class DrawerNumberTests(TestCase):
    """The display's left pair wants a number. A Drawer has no numeric field, and its label
    is free text, so the number is the drawer's place in its own cabinet."""

    def test_the_position_in_the_cabinet_is_used(self):
        container = make_container(number=11)
        for n in range(1, 13):
            make_drawer(container, label=f"drawer {n:02d}")
        last = next(d for d in container.drawers.all() if d.label == "drawer 12")

        self.assertEqual(drawer_number(last), 12)

    def test_a_lone_drawer_is_number_one(self):
        container = make_container(number=12)
        self.assertEqual(drawer_number(make_drawer(container, label="drawer 42")), 1)

    def test_a_label_with_no_digits_still_gets_its_position(self):
        """The old approach scraped digits from the label and gave up on prose; a receiver
        for this cabinet can still point at the right drawer."""
        container = make_container(number=13)
        tall = make_drawer(container, label="the tall one")
        short = make_drawer(container, label="the short one")

        # Ordered by label, so the two take positions 1 and 2 in that order; the point is
        # that both prose labels get a position at all, which scraping digits could not do.
        self.assertEqual({drawer_number(tall), drawer_number(short)}, {1, 2})

    def test_two_columns_of_rows_number_right_through(self):
        """col1 row01-03 then col2 row01 is the fourth drawer, so the two columns never
        both claim to be "row 1" on the display."""
        container = make_container(number=14, container_type="screws")
        for n in range(1, 4):
            make_drawer(container, label=f"col1 row{n:02d}")
        second_column = make_drawer(container, label="col2 row01")

        self.assertEqual(drawer_number(second_column), 4)

    def test_none_is_zero(self):
        self.assertEqual(drawer_number(None), 0)


class LocatePushesTheBinTests(TestCase):
    """The three Locate buttons are the only things that push, so each is checked for the
    numbers it should send."""

    @classmethod
    def setUpTestData(cls):
        cls.user = make_user()
        cls.container = make_container(number=7, container_type="cabinets")
        for n in range(1, 4):
            make_drawer(cls.container, label=f"drawer {n:02d}")
        cls.drawer = next(
            d for d in cls.container.drawers.all() if d.label == "drawer 03"
        )
        cls.part = make_part(name="1.8 inch SPI TFT module")
        cls.stock = make_stock(cls.part, cls.container, drawer=cls.drawer, quantity=2, bin_number=9)
        cls.bin = make_bin(cls.drawer, bin_number=12)

    def setUp(self):
        self.client.force_login(self.user)

    def _payloads(self, post):
        return [c.kwargs["json"] for c in post.call_args_list if "json" in c.kwargs]

    @DISPLAY_ON
    @mock.patch("requests.post")
    def test_locating_a_stock_item_pushes_its_bin_and_drawer(self, post):
        post.return_value.raise_for_status.return_value = None

        self.client.post(reverse("inventory:locate_stock_item", args=[self.stock.pk]))

        self.assertIn({"group": 7, "bin": 9, "drawer": 3}, self._payloads(post))

    @DISPLAY_ON
    @mock.patch("requests.post")
    def test_locating_a_bin_pushes_that_bin_and_drawer(self, post):
        post.return_value.raise_for_status.return_value = None

        self.client.post(reverse("inventory:locate_bin", args=[self.bin.pk]))

        self.assertIn({"group": 7, "bin": 12, "drawer": 3}, self._payloads(post))

    @DISPLAY_ON
    @mock.patch("requests.post")
    def test_locating_a_drawer_blanks_the_bin_pair_but_keeps_the_drawer(self, post):
        """No bin is known at drawer level, so the bin pair must blank rather than keep
        showing whatever was there from the last part looked up — but the drawer pair is
        exactly what is known, so it still shows."""
        post.return_value.raise_for_status.return_value = None

        self.client.post(reverse("inventory:locate_drawer_led", args=[self.drawer.pk]))

        self.assertEqual(self._payloads(post), [{"group": 7, "bin": 0, "drawer": 3}])

    @DISPLAY_ON
    @mock.patch("requests.post", side_effect=requests.ConnectionError("no route"))
    def test_a_dead_display_does_not_break_the_locate(self, post):
        """The whole point of best-effort: the response is still a redirect to the part
        page, not a 500."""
        response = self.client.post(reverse("inventory:locate_stock_item", args=[self.stock.pk]))

        self.assertEqual(response.status_code, 302)
        self.assertTrue(post.called)


class LightsStepKeepsItsAddressesTests(TestCase):
    """The Lights page carries several forms, and the view used to write the controller
    address on *every* POST — so pressing Remove on an LED mapping, or Save channels,
    silently blanked the address you had just typed in.

    Pinned here for both addresses, because the bin display is added to the same view and
    would otherwise inherit exactly the same bug.
    """

    def setUp(self):
        self.user = make_user(username="wizard")
        self.client.force_login(self.user)
        self.site = get_site_settings() or SiteSettings.objects.create()

    def test_the_lights_page_renders_the_bin_display_field(self):
        """The address is only settable if the page actually renders it."""
        response = self.client.get(reverse("inventory:setup_lights"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "bin_display_url")
        self.assertContains(response, "bin_display_key")

    def test_clearing_mappings_does_not_wipe_the_led_address(self):
        self.site.led_controller_url = "http://192.168.1.50:8080"
        self.site.led_controller_key = "led-secret"
        self.site.bin_display_url = "http://192.168.1.60"
        self.site.bin_display_key = "display-secret"
        self.site.save()

        self.client.post(reverse("inventory:setup_lights"), {"action": "clear_mappings"})

        self.site.refresh_from_db()
        self.assertEqual(self.site.led_controller_url, "http://192.168.1.50:8080")
        self.assertEqual(self.site.led_controller_key, "led-secret")
        self.assertEqual(self.site.bin_display_url, "http://192.168.1.60")
        self.assertEqual(self.site.bin_display_key, "display-secret")

    def test_saving_the_controller_form_still_updates_it(self):
        self.site.led_controller_url = "http://old.example"
        self.site.save()

        self.client.post(
            reverse("inventory:setup_lights"),
            {
                "action": "save",
                "led_controller_url": "http://192.168.1.50:8080",
                "led_controller_key": "led-secret",
                "bin_display_url": "192.168.1.60",
                "bin_display_key": "display-secret",
            },
        )

        self.site.refresh_from_db()
        self.assertEqual(self.site.led_controller_url, "http://192.168.1.50:8080")
        self.assertEqual(self.site.bin_display_url, "http://192.168.1.60")
        self.assertEqual(self.site.bin_display_key, "display-secret")
