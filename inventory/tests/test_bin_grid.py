"""Printing the bin-barcode grid sheet and customizing a drawer's bin count."""
from django.test import TestCase
from django.urls import reverse

from ..models import Bin, Container, Drawer
from .factories import make_container, make_drawer, make_user


class BinGridPrintTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)
        self.container = make_container(number=38)
        self.drawer = make_drawer(self.container, label="drawer b2")

    def test_grid_seeds_bins_and_assigns_barcodes(self):
        self.client.get(reverse("inventory:print_bin_grid", kwargs={"pk": self.drawer.pk}))
        bins = Bin.objects.filter(drawer=self.drawer)
        self.assertEqual(bins.count(), 16)
        for b in bins:
            self.assertTrue(b.barcode_id, f"bin {b.bin_number} has no barcode")
            self.assertTrue(b.barcode_id.endswith(f"-{b.bin_number:02d}"))

    def test_grid_page_renders(self):
        resp = self.client.get(reverse("inventory:print_bin_grid", kwargs={"pk": self.drawer.pk}))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'class="num">1<')
        self.assertContains(resp, 'class="num">16<')
        # the number is the big element; the barcode sits under it
        self.assertLess(resp.content.decode().index('class="num">1<'),
                        resp.content.decode().index("barcode"))

    def test_non_bin_drawer_is_redirected(self):
        drawer = make_drawer(make_container(number=119), label="drawer a", bin_count=0)
        resp = self.client.get(reverse("inventory:print_bin_grid", kwargs={"pk": drawer.pk}))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Bin.objects.filter(drawer=drawer).count(), 0)

    def test_large_drawer_prints_its_full_grid(self):
        drawer = make_drawer(self.container, label="drawer big", bin_count=50, bin_columns=10)
        self.client.get(reverse("inventory:print_bin_grid", kwargs={"pk": drawer.pk}))
        self.assertEqual(Bin.objects.filter(drawer=drawer).count(), 50)

    def test_update_drawer_bins_changes_the_count(self):
        self.client.post(
            reverse("inventory:update_drawer_bins", kwargs={"pk": self.drawer.pk}),
            {"bin_count": "50", "bin_columns": "10"},
        )
        self.drawer.refresh_from_db()
        self.assertEqual(self.drawer.bin_count, 50)
        self.assertEqual(self.drawer.bin_columns, 10)
        self.assertEqual(Bin.objects.filter(drawer=self.drawer).count(), 50)

    def test_update_clamps_to_one_hundred(self):
        self.client.post(
            reverse("inventory:update_drawer_bins", kwargs={"pk": self.drawer.pk}),
            {"bin_count": "500", "bin_columns": "4"},
        )
        self.drawer.refresh_from_db()
        self.assertEqual(self.drawer.bin_count, 100)


class BinGridWidthTests(TestCase):
    """The bin grid is as wide as the drawer says. A rolling-rack 6 qt box is 2 across by
    4 deep, so bin 3 starts a new row; a cabinet is 4 across. This was silently hardcoded
    to 4, which put every bin of a 2-wide box in the wrong row."""

    def test_two_across_four_deep(self):
        c = Container.objects.create(number=3, name="Rolling Rack 1", container_type="cabinets")
        d = Drawer.objects.create(container=c, label="row01 box01", bin_count=8, bin_columns=2)
        bins = [Bin.objects.create(drawer=d, bin_number=n) for n in range(1, 9)]
        self.assertEqual((bins[0].bin_row, bins[0].bin_column), (1, 1))
        self.assertEqual((bins[1].bin_row, bins[1].bin_column), (1, 2))
        self.assertEqual((bins[4].bin_row, bins[4].bin_column), (3, 1))
        self.assertEqual((bins[7].bin_row, bins[7].bin_column), (4, 2))

    def test_four_across_is_unchanged(self):
        c = Container.objects.create(number=1, name="Parts Cabinets", container_type="cabinets")
        d = Drawer.objects.create(container=c, label="drawer 01", bin_count=16, bin_columns=4)
        bins = [Bin.objects.create(drawer=d, bin_number=n) for n in range(1, 17)]
        self.assertEqual((bins[5].bin_row, bins[5].bin_column), (2, 2))
        self.assertEqual((bins[15].bin_row, bins[15].bin_column), (4, 4))
