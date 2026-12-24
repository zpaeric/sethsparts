"""Handle labels: one 1 x 4in label per drawer, numbered by position."""
from django.test import TestCase
from django.urls import reverse

from .factories import make_container, make_drawer, make_user


class HandleLabelTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)
        self.container = make_container(number=2, name="Screw Columns")
        for row in (1, 2, 3):
            for col in (1, 2):
                drawer = make_drawer(self.container, label=f"col{col} row{row:02d}")
                drawer.barcode_id = f"B2D{drawer.pk}"
                drawer.save(update_fields=["barcode_id"])

    def get(self, number=2):
        return self.client.get(reverse("inventory:print_handle_labels", args=[number]))

    def test_one_label_per_drawer(self):
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["labels"]), 6)

    def test_ordinal_is_zero_padded_and_follows_the_container_order(self):
        labels = self.get().context["labels"]
        self.assertEqual(labels[0]["ordinal"], "01")
        self.assertEqual(labels[0]["drawer"].label, "col1 row01")
        self.assertEqual(labels[-1]["ordinal"], "06")
        self.assertEqual(labels[-1]["drawer"].label, "col2 row03")

    def test_the_label_carries_the_drawer_barcode(self):
        label = self.get().context["labels"][0]
        self.assertTrue(label["barcode"].startswith("B2D"))

    def test_the_page_renders_the_print_size(self):
        html = self.get().content.decode()
        self.assertIn("@page", html)
        self.assertIn("4in 1in", html)
        self.assertIn('alt="B2D1"', html)   # inline SVG barcode, not a /barcode/ URL

    def test_an_unknown_container_is_a_404(self):
        self.assertEqual(self.get(number=99).status_code, 404)
