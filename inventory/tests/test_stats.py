"""The Statistics page: collection totals and the container/category breakdowns."""
from django.test import TestCase
from django.urls import reverse

from inventory.models import Bin

from .factories import make_bin, make_category, make_container, make_drawer, make_part, make_stock, make_user


class StatsPageTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)

    def test_requires_login(self):
        self.client.logout()
        response = self.client.get(reverse("inventory:stats"))
        self.assertEqual(response.status_code, 302)

    def test_totals_count_parts_rows_and_pieces(self):
        container = make_container(number=1)
        drawer = make_drawer(container, label="drawer 1")
        screw = make_part(name="M3 SCREW")
        resistor = make_part(name="10K RESISTOR")
        make_stock(screw, container, drawer, quantity=100)
        make_stock(resistor, container, drawer, quantity=5)
        # a part that also occupies a second bin: no pieces, still a row
        make_stock(screw, container, drawer, quantity=0, bin_number=2)

        response = self.client.get(reverse("inventory:stats"))
        self.assertEqual(response.status_code, 200)
        totals = {row["label"]: row["value"] for row in response.context["totals"]}
        self.assertEqual(totals["Parts"], 2)
        self.assertEqual(totals["Stock rows"], 3)
        self.assertEqual(totals["Pieces"], 105)
        self.assertEqual(totals["Cross-reference rows"], 1)
        self.assertEqual(totals["Containers"], 1)
        self.assertEqual(totals["Drawers"], 1)

    def test_container_row_reports_fill(self):
        container = make_container(number=2, name="Screw Columns")
        used = make_drawer(container, label="col1 row01")
        make_drawer(container, label="col1 row02")
        make_bin(used, bin_number=1)
        make_bin(used, bin_number=2)
        make_bin(used, bin_number=3)
        part = make_part(name="M3 SCREW")
        make_stock(part, container, used, quantity=50, bin_number=1)

        response = self.client.get(reverse("inventory:stats"))
        row = response.context["containers"][0]
        self.assertEqual(row["number"], 2)
        self.assertEqual(row["parts"], 1)
        self.assertEqual(row["drawers_filled"], 1)
        self.assertEqual(row["drawers_total"], 2)
        self.assertEqual(row["bins_filled"], 1)
        self.assertEqual(row["bins_total"], 3)

    def test_categories_are_ordered_by_part_count(self):
        container = make_container(number=1)
        drawer = make_drawer(container, label="d1")
        screws = make_category(name="Machine Screw")
        nuts = make_category(name="Hex Nut")
        make_stock(make_part(name="M3 SCREW", category=screws), container, drawer, quantity=1)
        make_stock(make_part(name="M3 NUT", category=nuts), container, drawer, quantity=1)
        make_stock(make_part(name="M4 SCREW", category=screws), container, drawer, quantity=1)

        response = self.client.get(reverse("inventory:stats"))
        self.assertEqual(response.context["categories"][0]["name"], "Machine Screw")
        self.assertEqual(response.context["categories"][0]["parts"], 2)

    def test_empty_inventory_renders(self):
        response = self.client.get(reverse("inventory:stats"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No parts yet")
