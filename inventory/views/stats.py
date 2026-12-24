"""Database statistics: how much is in the collection, and where it sits.

Read-only, and deliberately a handful of grouped queries rather than a report engine —
the question it answers is "how big is this collection, and how full is each container".
"""
from collections import defaultdict

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Sum
from django.shortcuts import render

from ..models import Bin, Category, Container, Drawer, Part, StockItem


def _total(label, value, note=""):
    return {"label": label, "value": value, "display": f"{value:,}", "note": note}


@login_required
def stats(request):
    stock = StockItem.objects.all()
    parts = Part.objects.all()

    stocked_part_count = stock.values("part_id").distinct().count()

    totals = [
        _total("Parts", parts.count(), "distinct part records"),
        _total("Electronic parts", parts.filter(is_electronic=True).count(), "flagged as electronics"),
        _total("Categories", Category.objects.count()),
        _total("Containers", Container.objects.count()),
        _total("Drawers", Drawer.objects.count()),
        _total("Bins", Bin.objects.count()),
        _total("Stock rows", stock.count(), "one part in one bin"),
        _total("Pieces", stock.aggregate(total=Sum("quantity"))["total"] or 0, "sum of every quantity"),
        _total(
            "Cross-reference rows",
            stock.filter(quantity=0).count(),
            "a part that also occupies this bin",
        ),
        _total("Parts with no stock row", parts.count() - stocked_part_count),
    ]

    # Parts, stock rows and quantities each need their own pass: joining both
    # directions inside one annotate() multiplies the rows and inflates the sums.
    parts_by_category = dict(parts.values("category_id").annotate(n=Count("id")).values_list("category_id", "n"))
    rows_by_category = dict(
        stock.values("part__category_id").annotate(n=Count("id")).values_list("part__category_id", "n")
    )
    qty_by_category = dict(
        stock.values("part__category_id").annotate(t=Sum("quantity")).values_list("part__category_id", "t")
    )

    categories = []
    for category in Category.objects.all():
        part_count = parts_by_category.get(category.pk, 0)
        if not part_count:
            continue
        categories.append({
            "name": category.name,
            "parts": part_count,
            "rows": rows_by_category.get(category.pk, 0),
            "quantity": qty_by_category.get(category.pk) or 0,
            "quantity_display": f"{qty_by_category.get(category.pk) or 0:,}",
        })
    categories.sort(key=lambda c: (-c["parts"], c["name"]))

    containers = []
    for container in Container.objects.order_by("number"):
        rows = StockItem.objects.filter(container=container)
        drawers_total = container.drawers.count()
        drawers_filled = rows.values("drawer_id").distinct().count()
        bins_total = Bin.objects.filter(drawer__container=container).count()
        bins_filled = rows.values("drawer_id", "bin_number").distinct().count()
        quantity = rows.aggregate(t=Sum("quantity"))["t"] or 0
        containers.append({
            "number": container.number,
            "name": container.name or container.container_type,
            "parts": rows.values("part_id").distinct().count(),
            "rows": rows.count(),
            "quantity": quantity,
            "quantity_display": f"{quantity:,}",
            "drawers_filled": drawers_filled,
            "drawers_total": drawers_total,
            "drawer_percent": round(100 * drawers_filled / drawers_total) if drawers_total else 0,
            "bins_filled": bins_filled,
            "bins_total": bins_total,
        })

    return render(request, "inventory/stats.html", {
        "totals": totals,
        "categories": categories,
        "containers": containers,
    })


@login_required
def bin_contents(request):
    """Which bins hold mostly one category of part.

    Answers questions like "which bins contain mostly Wood Screws": every bin (drawer +
    bin number) is scored by how many of its stock rows belong to the chosen category, and
    the ones above the threshold are listed with their example parts. Parts are counted as
    rows, not pieces, so a bin holding one part with quantity 500 is not called "mostly"
    that part on that basis alone.
    """
    category_name = (request.GET.get("category") or "").strip()
    mode = request.GET.get("mode") or "mostly"
    threshold = {"only": 1.0, "mostly": 0.5, "some": 0.25}.get(mode, 0.5)

    rows = []
    categories = Category.objects.order_by("name")
    if category_name:
        bins = defaultdict(lambda: {"total": 0, "match": 0, "examples": [], "pieces": 0})
        stock = (
            StockItem.objects.select_related("part__category", "drawer__container")
            .values(
                "drawer__container__name",
                "drawer__label",
                "bin_number",
                "part__category__name",
                "part__name",
                "quantity",
            )
        )
        for row in stock:
            key = (row["drawer__container__name"], row["drawer__label"], row["bin_number"])
            entry = bins[key]
            entry["total"] += 1
            entry["pieces"] += row["quantity"] or 0
            if (row["part__category__name"] or "") == category_name:
                entry["match"] += 1
                if len(entry["examples"]) < 3:
                    entry["examples"].append(row["part__name"])

        for (container, drawer, bin_number), entry in bins.items():
            if not entry["total"]:
                continue
            share = entry["match"] / entry["total"]
            if entry["match"] and share >= threshold:
                rows.append(
                    {
                        "container": container,
                        "drawer": drawer,
                        "bin": bin_number,
                        "total": entry["total"],
                        "match": entry["match"],
                        "pieces": entry["pieces"],
                        "share": round(share * 100),
                        "examples": entry["examples"],
                    }
                )
        rows.sort(key=lambda r: (-r["share"], -r["match"], r["container"], r["drawer"], r["bin"] or 0))

    return render(
        request,
        "inventory/bin_contents.html",
        {
            "categories": categories,
            "selected_category": category_name,
            "mode": mode,
            "rows": rows,
            "threshold_pct": int(threshold * 100),
        },
    )


@login_required
def free_space(request):
    """Which bins have nothing in them, grouped by container and drawer.

    A bin counts as free when no stock row (not even a zero-quantity cross-reference) points
    at it. The bin pages are linked so a part can be added straight from here.
    """
    used = {
        (drawer_id, bin_number)
        for drawer_id, bin_number in StockItem.objects.exclude(bin_number__isnull=True)
        .values_list("drawer_id", "bin_number")
    }

    containers = []
    for container in Container.objects.order_by("number"):
        drawers = []
        total = 0
        for drawer in container.drawers.order_by("label"):
            free = [
                b for b in drawer.bins.order_by("bin_number")
                if (drawer.id, b.bin_number) not in used
            ]
            if free:
                drawers.append({"drawer": drawer, "bins": free})
                total += len(free)
        containers.append({
            "container": container,
            "drawers": drawers,
            "free": total,
            "all": Bin.objects.filter(drawer__container=container).count(),
        })

    return render(
        request,
        "inventory/free_space.html",
        {"containers": containers, "total_free": sum(c["free"] for c in containers)},
    )
