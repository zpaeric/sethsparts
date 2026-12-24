"""Adding stock to a bin, and to a divider inside it."""
from django.test import TestCase
from django.urls import reverse

from inventory.models import Bin, Part, StockItem

from .factories import make_bin, make_container, make_drawer, make_part, make_stock, make_user


class AddStockToBinTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)
        self.container = make_container(number=1, container_type="cabinets")
        self.drawer = make_drawer(self.container, label="drawer 13")
        self.bin = make_bin(self.drawer, bin_number=3)

    def add(self, **data):
        payload = {"part_name": "NE555 TIMER", "quantity": "10"}
        payload.update(data)
        return self.client.post(reverse("inventory:add_stock_to_bin", args=[self.bin.pk]), payload)

    def test_stock_lands_in_the_bin_with_its_number(self):
        self.add()
        si = StockItem.objects.get()
        self.assertEqual(si.bin_number, 3)
        self.assertEqual(si.drawer, self.drawer)
        self.assertEqual(si.quantity, 10)

    def test_an_existing_part_is_reused_by_name(self):
        make_part(name="NE555 TIMER")
        self.add(part_name="ne555 timer")
        self.assertEqual(Part.objects.count(), 1)
        self.assertEqual(StockItem.objects.count(), 1)

    def test_a_divider_can_be_recorded(self):
        from inventory.models import SubBin

        sub = SubBin.objects.create(bin=self.bin, position=1)
        self.add(sub_bin=str(sub.pk))
        self.assertEqual(StockItem.objects.get().sub_bin, sub)
        self.assertEqual(sub.label, "A (front)")

    def test_the_second_divider_reads_as_back(self):
        from inventory.models import SubBin

        sub = SubBin.objects.create(bin=self.bin, position=2)
        self.assertEqual(sub.label, "B (back)")

    def test_adding_again_to_the_same_divider_tops_up_the_quantity(self):
        from inventory.models import SubBin

        sub = SubBin.objects.create(bin=self.bin, position=1)
        self.add(sub_bin=str(sub.pk), quantity="10")
        self.add(sub_bin=str(sub.pk), quantity="5")
        si = StockItem.objects.get()
        self.assertEqual(si.quantity, 15)

    def test_the_bin_page_offers_the_divider_only_when_one_exists(self):
        page = self.client.get(reverse("inventory:bin_detail", args=[self.bin.pk]))
        self.assertNotContains(page, "Where in the bin")

        from inventory.models import SubBin

        SubBin.objects.create(bin=self.bin, position=1)
        page = self.client.get(reverse("inventory:bin_detail", args=[self.bin.pk]))
        self.assertContains(page, "Where in the bin")
        self.assertContains(page, "A (front)")

    def test_the_bin_page_shows_where_a_part_sits(self):
        from inventory.models import SubBin

        sub = SubBin.objects.create(bin=self.bin, position=1)
        part = make_part(name="NE555 TIMER")
        make_stock(part, self.container, self.drawer, quantity=4, bin_number=3, sub_bin=sub)
        page = self.client.get(reverse("inventory:bin_detail", args=[self.bin.pk]))
        self.assertContains(page, "A (front)")
