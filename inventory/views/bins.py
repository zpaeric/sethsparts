"""The 16-bin subdivision of cabinets 1-3: seeding, the bulk barcode scan
flow, and per-bin detail."""
import json
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from ..models import (
    Bin,
    Category,
    Drawer,
    Part,
    StockItem,
    SubBin,
)

from ._shared import _drawer_number, _slugify_drawer_code



# --- Bin barcodes (bulk scan-to-link) ----------------------------------------
# A drawer's bin_count decides whether it has bins and how many: 0 means none,
# 16 is the default 4x4 cabinet, and larger cabinets (up to 100) are a per-drawer
# choice. The old hardcoded "cabinets 38/39/40 only" rule is gone.
BINS_PER_DRAWER = 16
MAX_BINS = 100


def _bin_eligible_drawers():
    drawers = list(Drawer.objects.filter(bin_count__gt=0).select_related("container"))
    drawers.sort(key=_drawer_number)
    return drawers


def _ensure_bins_seeded():
    """Create any missing Bin rows for every drawer that has bins. Idempotent — safe
    to call on every page load."""
    drawers = _bin_eligible_drawers()
    existing = set(Bin.objects.values_list("drawer_id", "bin_number"))
    to_create = [
        Bin(drawer=drawer, bin_number=n)
        for drawer in drawers
        for n in range(1, drawer.bin_count + 1)
        if (drawer.id, n) not in existing
    ]
    if to_create:
        Bin.objects.bulk_create(to_create)
    return drawers


def _ensure_bins_for_drawer(drawer):
    """Same idea as _ensure_bins_seeded but scoped to one drawer — cheap enough to call
    from drawer_detail on every visit, instead of re-checking every drawer."""
    if drawer.bin_count <= 0:
        return False
    existing_numbers = set(drawer.bins.values_list("bin_number", flat=True))
    to_create = [Bin(drawer=drawer, bin_number=n) for n in range(1, drawer.bin_count + 1) if n not in existing_numbers]
    if to_create:
        Bin.objects.bulk_create(to_create)
    return True


@login_required
def bin_setup(request):
    drawers = _ensure_bins_seeded()
    bins_by_drawer = {}
    for b in Bin.objects.filter(drawer__in=drawers):
        bins_by_drawer.setdefault(b.drawer_id, []).append(b)

    rows = []
    total_done = 0
    for drawer in drawers:
        drawer_bins = sorted(bins_by_drawer.get(drawer.id, []), key=lambda b: b.bin_number)
        done = sum(1 for b in drawer_bins if b.barcode_id)
        total_done += done
        first_unscanned = next((b for b in drawer_bins if not b.barcode_id), None)
        rows.append({
            "drawer": drawer,
            "done": done,
            "total": len(drawer_bins),
            "start_bin": (first_unscanned or drawer_bins[0]) if drawer_bins else None,
        })

    return render(
        request,
        "inventory/bin_setup.html",
        {"rows": rows, "total_done": total_done, "total_bins": sum(d.bin_count for d in drawers)},
    )


@login_required
def bin_scan(request):
    drawers = _ensure_bins_seeded()
    all_bins = Bin.objects.filter(drawer__in=drawers).select_related("drawer", "drawer__container")

    positions = [
        {
            "pk": b.pk,
            "label": f"#{b.drawer.container.number} / {b.drawer.label} — Bin {b.bin_number} (row {b.bin_row})",
            "has_code": bool(b.barcode_id),
            "code": b.barcode_id or "",
        }
        for b in all_bins
    ]

    start_pk = request.GET.get("start")
    start_index = 0
    if start_pk:
        for i, p in enumerate(positions):
            if str(p["pk"]) == str(start_pk):
                start_index = i
                break

    return render(
        request,
        "inventory/bin_scan.html",
        {"positions_json": positions, "start_index": start_index},
    )


@login_required
@require_POST
def api_scan_bin(request, pk):
    b = get_object_or_404(Bin, pk=pk)
    try:
        payload = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"ok": False, "error": "invalid json"}, status=400)

    code = (payload.get("code") or "").strip()
    if not code:
        return JsonResponse({"ok": False, "error": "no code given"}, status=400)

    conflict = Bin.objects.filter(barcode_id=code).exclude(pk=b.pk).select_related("drawer").first()
    if conflict:
        return JsonResponse({"ok": False, "error": f"That barcode is already linked to {conflict}."}, status=409)

    b.barcode_id = code
    b.save(update_fields=["barcode_id"])
    return JsonResponse({"ok": True})


def _dominant_category(b):
    """What most of this bin already is, so the add form can default to it.

    Falls back to the whole drawer when the bin is empty, because a new part in a drawer of
    wood screws is usually another wood screw.
    """
    from collections import Counter

    def votes(filters):
        return Counter(
            name
            for name in StockItem.objects.filter(**filters)
            .exclude(part__category__isnull=True)
            .values_list("part__category__name", flat=True)
        )

    pool = votes({"drawer": b.drawer, "bin_number": b.bin_number}) or votes({"drawer": b.drawer})
    return pool.most_common(1)[0][0] if pool else ""


@login_required
def bin_detail(request, pk):
    b = get_object_or_404(Bin.objects.select_related("drawer", "drawer__container"), pk=pk)
    stock_items = StockItem.objects.filter(drawer=b.drawer, bin_number=b.bin_number).select_related("part")
    return render(
        request,
        "inventory/bin_detail.html",
        {
            "bin": b,
            "stock_items": stock_items,
            "sub_bins": b.sub_bins.all(),
        "categories": Category.objects.order_by("name"),
        "suggested_category": _dominant_category(b),
            "can_add_sub_bin": b.sub_bins.count() < 4,
            "part_names": Part.objects.order_by("name").values_list("name", flat=True)[:2000],
            "part_names": Part.objects.order_by("name").values_list("name", flat=True)[:2000],
            "size_choices": SubBin.SIZE_CHOICES,
        },
    )


@login_required
def set_stock_quantity(request, pk):
    """Correct the quantity on one stock row, from the bin's contents table."""
    item = get_object_or_404(StockItem, pk=pk)
    if request.method == "POST":
        raw = (request.POST.get("quantity") or "").strip()
        if raw == "":
            item.quantity = None
            item.quantity_raw = ""
            messages.success(request, f"Cleared the quantity on {item.part.name}.")
        else:
            try:
                item.quantity = max(0, int(raw))
                item.quantity_raw = raw
                messages.success(request, f"{item.part.name}: quantity now {item.quantity}.")
            except ValueError:
                messages.error(request, "Quantity must be a whole number.")
                return redirect("inventory:bin_detail", pk=_bin_pk(item))
        item.save(update_fields=["quantity", "quantity_raw"])
    return redirect("inventory:bin_detail", pk=_bin_pk(item))


def _bin_pk(item):
    bin_ = Bin.objects.filter(drawer=item.drawer, bin_number=item.bin_number).first()
    return bin_.pk if bin_ else 0


@login_required
def set_stock_sub_bin(request, pk):
    """Move one stock row between the front and back of a divided bin.

    The add form lets you pick a divider when creating a row; this is the same choice for a
    row that already exists, so an old part can be said to be in the front or the back.
    """
    item = get_object_or_404(StockItem, pk=pk)
    if request.method == "POST":
        raw = (request.POST.get("sub_bin") or "").strip()
        target = None
        if raw:
            target = SubBin.objects.filter(pk=raw, bin__drawer=item.drawer,
                                           bin__bin_number=item.bin_number).first()
            if target is None:
                messages.error(request, "That divider isn't in this bin.")
                return redirect("inventory:bin_detail", pk=_bin_pk(item))
        item.sub_bin = target
        item.save(update_fields=["sub_bin"])
        where = target.label if target else "the bin as a whole"
        messages.success(request, f"{item.part.name} is now in {where}.")
    return redirect("inventory:bin_detail", pk=_bin_pk(item))


@login_required
def copy_stock_to_bin(request, pk):
    """Copy one stock row into another bin of the same drawer.

    Same part, same quantity, same divider — the case where a screw fills two bins side by
    side, so the second one does not have to be typed again.
    """
    item = get_object_or_404(StockItem.objects.select_related("drawer", "part"), pk=pk)
    if request.method == "POST":
        raw = (request.POST.get("target_bin") or "").strip()
        try:
            target = int(raw)
        except ValueError:
            messages.error(request, "Which bin? Type a bin number.")
            return redirect("inventory:bin_detail", pk=_bin_pk(item))

        if not item.bin_number:
            messages.error(request, "This stock sits on the drawer, not in a bin — nothing to copy.")
            return redirect("inventory:bin_detail", pk=_bin_pk(item))

        bin_count = item.drawer.bins.count()
        target_bin = Bin.objects.filter(drawer=item.drawer, bin_number=target).first()
        if target_bin is None:
            messages.error(request, f"Bin {target} does not exist in {item.drawer} (it has {bin_count}).")
            return redirect("inventory:bin_detail", pk=_bin_pk(item))

        existing = StockItem.objects.filter(
            part=item.part, drawer=item.drawer, bin_number=target, sub_bin=item.sub_bin
        ).first()
        if existing:
            messages.info(
                request,
                f"{item.part.name} is already in bin {target} — its quantity is {existing.quantity_label}.",
            )
        else:
            # zero, not the source quantity: this is the "also occupies" case -- the same
            # physical parts reach into the neighbouring bin, they are not counted twice
            StockItem.objects.create(
                part=item.part,
                drawer=item.drawer,
                container=item.container,
                bin_number=target,
                sub_bin=item.sub_bin,
                quantity=0,
                quantity_raw="0",
                source_notes=item.source_notes or "also occupies this bin",
            )
            messages.success(
                request,
                f"{item.part.name} now also occupies bin {target} (quantity 0 — it is not counted twice).",
            )
        return redirect("inventory:bin_detail", pk=target_bin.pk)
    return redirect("inventory:bin_detail", pk=_bin_pk(item))


@login_required
def register_bin_barcode(request, pk):
    b = get_object_or_404(Bin, pk=pk)
    if request.method == "POST":
        code = (request.POST.get("code") or "").strip()
        if code:
            conflict = Bin.objects.filter(barcode_id=code).exclude(pk=b.pk).first()
            if conflict:
                messages.error(request, f"That barcode is already linked to {conflict}.")
            else:
                b.barcode_id = code
                b.save(update_fields=["barcode_id"])
                messages.success(request, f"Registered barcode {code} for {b}.")
    return redirect("inventory:bin_detail", pk=b.pk)


@login_required
def add_sub_bin(request, pk):
    b = get_object_or_404(Bin, pk=pk)
    if request.method == "POST":
        existing_positions = set(b.sub_bins.values_list("position", flat=True))
        if len(existing_positions) >= 4:
            messages.error(request, "This bin already has 4 sub-bins — that's the max.")
        else:
            size = request.POST.get("size") or SubBin.SMALL
            if size not in dict(SubBin.SIZE_CHOICES):
                size = SubBin.SMALL
            next_position = next(p for p in range(1, 5) if p not in existing_positions)
            SubBin.objects.create(bin=b, position=next_position, size=size)
            messages.success(request, f"Added sub-bin {next_position} to {b}.")
    return redirect("inventory:bin_detail", pk=b.pk)


@login_required
def register_sub_bin_barcode(request, pk):
    sub_bin = get_object_or_404(SubBin, pk=pk)
    if request.method == "POST":
        code = (request.POST.get("code") or "").strip()
        if code:
            conflict = SubBin.objects.filter(barcode_id=code).exclude(pk=sub_bin.pk).first()
            if conflict:
                messages.error(request, f"That barcode is already linked to {conflict}.")
            else:
                sub_bin.barcode_id = code
                sub_bin.save(update_fields=["barcode_id"])
                messages.success(request, f"Registered barcode {code} for {sub_bin}.")
    return redirect("inventory:bin_detail", pk=sub_bin.bin_id)


@login_required
def delete_sub_bin(request, pk):
    sub_bin = get_object_or_404(SubBin, pk=pk)
    bin_pk = sub_bin.bin_id
    if request.method == "POST":
        sub_bin.delete()
        messages.success(request, "Sub-bin removed.")
    return redirect("inventory:bin_detail", pk=bin_pk)


@login_required
def print_bin_grid(request, pk):
    """Print every bin barcode for a drawer, laid out in the drawer's own grid
    (bin_count bins across bin_columns columns) to match the physical layout. Any bin
    without a barcode gets a deterministic one assigned first, so the sheet links
    straight back to the bins."""
    drawer = get_object_or_404(Drawer, pk=pk)
    if not _ensure_bins_for_drawer(drawer):
        messages.error(request, "This drawer has no bins to label.")
        return redirect("inventory:drawer_detail", pk=drawer.pk)

    drawer_code = _slugify_drawer_code(drawer.container.number, drawer.label)
    bins = list(drawer.bins.filter(bin_number__lte=drawer.bin_count).order_by("bin_number"))
    for b in bins:
        if not b.barcode_id:
            b.barcode_id = f"{drawer_code}-{b.bin_number:02d}"
            b.save(update_fields=["barcode_id"])

    cols = max(1, drawer.bin_columns)
    rows = [bins[i : i + cols] for i in range(0, len(bins), cols)]

    # The screws case (container #2) holds 48 small containers on a 2 x 1.5in grid: four
    # back rows of ten, then 2 + 2 either side of the handle. Its bins print portrait on
    # the back rows and landscape on the front two, so it gets its own page size.
    is_screw_case = drawer.container.number == 2 and drawer.bin_count == 48
    if is_screw_case:
        page_w, page_h, num_size = "2", "1.5", ".55in"
        # four rows of ten, then two rows of 2 + 2 either side of the handle
        rows = [bins[i : i + 10] for i in range(0, 40, 10)] + [bins[40:44], bins[44:48]]
    else:
        page_w, page_h, num_size = "2.25", "1.25", ".42in"
    return render(request, "inventory/bin_grid_print.html", {
        "drawer": drawer, "rows": rows,
        "is_screw_case": is_screw_case,
        "page_w": page_w, "page_h": page_h, "num_size": num_size,
    })


@login_required
def update_drawer_bins(request, pk):
    """Change how many bins a drawer has (and how the printed sheet is laid out)."""
    drawer = get_object_or_404(Drawer, pk=pk)
    if request.method == "POST":
        try:
            count = max(0, min(MAX_BINS, int(request.POST.get("bin_count") or "0")))
            cols = max(1, min(MAX_BINS, int(request.POST.get("bin_columns") or "4")))
        except ValueError:
            messages.error(request, "Bin count and columns must be whole numbers.")
            return redirect("inventory:drawer_detail", pk=drawer.pk)
        drawer.bin_count = count
        drawer.bin_columns = cols
        drawer.save(update_fields=["bin_count", "bin_columns"])
        _ensure_bins_for_drawer(drawer)
        messages.success(request, f"Drawer {drawer.label} now has {count} bins across {cols} columns.")
    return redirect("inventory:drawer_detail", pk=drawer.pk)



@login_required
def drawer_label_print(request, pk):
    """A box label: the two-digit position large enough to read across a row, the location
    small, and the drawer's barcode underneath. The number is the same one the bin display
    puts in its left pair, so label and readout agree."""
    from .lights import drawer_position

    drawer = get_object_or_404(Drawer.objects.select_related("container"), pk=pk)
    return render(
        request,
        "inventory/drawer_label_print.html",
        {"drawer": drawer, "position": drawer_position(drawer)},
    )


@login_required
def add_stock_to_bin(request, pk):
    """Put a part into this exact bin, optionally into one of its dividers.

    Typing the name of a part that already exists reuses it rather than making a duplicate;
    adding the same part to the same divider again adds to the quantity instead of stacking
    two rows that say the same thing.
    """
    b = get_object_or_404(Bin.objects.select_related("drawer", "drawer__container"), pk=pk)
    if request.method != "POST":
        return redirect("inventory:bin_detail", pk=b.pk)

    name = (request.POST.get("part_name") or "").strip()
    quantity_raw = (request.POST.get("quantity") or "").strip()
    sub_bin_id = request.POST.get("sub_bin") or ""

    if not name:
        messages.error(request, "Type the part's name first.")
        return redirect("inventory:bin_detail", pk=b.pk)
    if not quantity_raw:
        # quantity used to be optional, so pressing Enter in the name field saved a row with
        # no count at all and the bin page then showed a blank quantity
        messages.error(request, "Enter how many — the quantity field is not optional.")
        return redirect("inventory:bin_detail", pk=b.pk)

    category_id = request.POST.get("category") or ""
    category = Category.objects.filter(pk=category_id).first() if category_id else None

    part = Part.objects.filter(normalized_name=name.lower()).first()
    created_part = False
    if part is None:
        part = Part.objects.create(name=name, category=category)
        created_part = True
    elif category and part.category is None:
        # a part added before this form had a category field: classify it now
        part.category = category
        part.save(update_fields=["category"])

    quantity = None
    if quantity_raw:
        try:
            quantity = max(0, int(quantity_raw))
        except ValueError:
            quantity = None

    sub_bin = b.sub_bins.filter(pk=sub_bin_id).first() if sub_bin_id else None

    existing = StockItem.objects.filter(
        part=part, drawer=b.drawer, bin_number=b.bin_number, sub_bin=sub_bin
    ).first()
    if existing:
        if quantity is not None:
            existing.quantity = (existing.quantity or 0) + quantity
            existing.save(update_fields=["quantity"])
        messages.success(request, f"Added to {part.name} in bin {b.bin_number}.")
    else:
        StockItem.objects.create(
            part=part,
            container=b.drawer.container,
            drawer=b.drawer,
            bin_number=b.bin_number,
            sub_bin=sub_bin,
            quantity=quantity,
            quantity_raw=quantity_raw,
        )
        where = f" {sub_bin.label}" if sub_bin else ""
        verb = "Created" if created_part else "Added"
        messages.success(request, f"{verb} {part.name} in bin {b.bin_number}{where}.")

    return redirect("inventory:bin_detail", pk=b.pk)
