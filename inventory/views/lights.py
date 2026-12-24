"""Everything that talks to the Pi's LED controller -- "find the part"
locate animations, room light, and demo mode."""
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from ..models import (
    Bin,
    Drawer,
    DrawerLedSegment,
    SiteSettings,
    StockItem,
)



# --- Light controls -----------------------------------------------------------

def _led_post(endpoint, payload):
    """POST one command to the Pi's LED controller. Returns (ok, error_message)."""
    from ..hardware_config import led_key, led_url

    url = led_url()
    if not url:
        return False, "No LED controller configured yet — set one up under Settings."
    import requests

    key = led_key()
    headers = {"X-Api-Key": key} if key else {}
    try:
        resp = requests.post(f"{url}/{endpoint}", json=payload, headers=headers, timeout=5)
        resp.raise_for_status()
        return True, None
    except requests.RequestException as exc:
        return False, str(exc)


def _locate_drawer(drawer, row=None, col=None):
    """POSTs /locate to the Pi controller once per configured LED segment for this drawer
    (a drawer can have more than one, e.g. a cabinet's left- and right-side strips both
    covering the same drawer range). row/col (1-4, optional) convey which bin within the
    drawer -- each strip shows only its own value (the "-left" strip lights `row` LEDs,
    the "-right" strip lights `col` LEDs), not both, per Seth's request: the two physical
    strips split the readout between them rather than each showing a combined row+column
    display on its own. Returns (lit_count, errors, error_reason) where error_reason is a
    short string set only when nothing was attempted at all (no segments configured, or no
    controller configured)."""
    segments = list(drawer.led_segments.all())
    if not segments:
        return 0, [], "This drawer has no LED mapping configured yet (set it in /admin/)."
    from ..hardware_config import led_key, led_url

    url = led_url()
    if not url:
        return 0, [], "No LED controller configured yet — set one up under Settings."

    import requests

    key = led_key()
    headers = {"X-Api-Key": key} if key else {}

    lit, errors = 0, []
    for index, segment in enumerate(segments):
        payload = {
            "strip": segment.led_strip,
            "start_index": segment.led_start_index,
            "count": segment.led_count,
            # The controller blanks every board before lighting a strip, so that a locate
            # on one rack clears the last one. Only the first segment may ask for that --
            # otherwise the second strip of the same drawer wipes the first.
            "clear_first": index == 0,
        }
        if row and segment.led_strip.endswith("-left"):
            payload["row"] = row
        if col and segment.led_strip.endswith("-right"):
            payload["col"] = col
        try:
            resp = requests.post(f"{url}/locate", json=payload, headers=headers, timeout=3)
            resp.raise_for_status()
            lit += 1
        except requests.RequestException as exc:
            errors.append(f"{segment.led_strip}: {exc}")
    return lit, errors, None


def drawer_number(drawer):
    """The number the display shows for this drawer: its place in its own cabinet.

    A receiver belongs to one cabinet, so the useful number is where the drawer sits
    in *that* cabinet — 1 for the first, 36 for the last of Eric's 4x9 rack, and 1 to
    46 across the two screw columns. Drawers are counted in label order, which is why
    the labels are padded: "drawer 07" and "col1 row07" sort the way you say them.

    Reading the digits out of the label instead would turn "col1 row07" into 1, from
    the "1" in "col1". 0 when there is no drawer, which the firmware renders as blank.
    """
    if drawer is None:
        return 0
    if not getattr(drawer, "container_id", None):
        return 0
    order = (
        Drawer.objects.filter(container_id=drawer.container_id)
        .order_by("label", "pk")
        .values_list("pk", flat=True)
    )
    try:
        return list(order).index(drawer.pk) + 1
    except ValueError:
        return 0


_BOX_IN_LABEL = re.compile(r"\bbox\s*0*(\d+)", re.IGNORECASE)


def drawer_position(drawer):
    """The number the display shows for this drawer: its place in its own container.

    Cabinets count 1-36, the screw columns 1-46, rolling racks 1-72 and the bench rack
    1-35 -- "1 is upper left, 72 is lower right", which is how Eric reads them at the
    cabinet. It is deliberately NOT the box number from a rack label: "box07" on row 5
    is drawer 35, and 07 would point at the wrong box.
    """
    return drawer_number(drawer)


def notify_activity():
    """Tell the bin-display master that someone is using the app.

    The master owns the LED outlet and switches it off after three hours with no activity.
    Locates already count, because every Locate pushes /bin to it; a search touches nothing
    else, so it calls this. Best-effort and silent: a master that is unplugged, powered off
    or on the wrong address must never delay or break a search.
    """
    from ..hardware_config import bin_display_key, bin_display_url

    url = bin_display_url()
    if not url:
        return False
    import requests

    key = bin_display_key()
    headers = {"X-Api-Key": key} if key else {}
    try:
        requests.get(f"{url.rstrip('/')}/activity", headers=headers, timeout=3)
        return True
    except requests.RequestException:
        return False


def push_bin_display(bin_number, drawer=None):
    """POST the location to the ESP32 gateway, which re-broadcasts it to the displays.

    The packet is (group, drawer, bin): which cabinet, where in it, and which bin in
    that drawer. Each receiver shows the message only for its own cabinet, so one
    gateway feeds the 36-drawer rack, the screw racks, and whatever comes next.

    Best-effort by design, exactly like _locate_drawer: a display that is unplugged,
    powered off, or parked on the wrong WiFi channel must never break a locate the
    LEDs handled fine. 0 means "blank that pair" — a drawer-level locate sends bin 0
    because it genuinely does not know a bin.

    Returns (sent, error). error is None both when it worked and when no display is
    configured at all — "nothing to do" is not a failure the user needs told about.
    """
    from ..hardware_config import bin_display_key, bin_display_url

    url = bin_display_url()
    if not url:
        return False, None

    import requests

    def _int(value):
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    container = getattr(drawer, "container", None) if drawer is not None else None
    payload = {
        "group": _int(getattr(container, "number", 0)),
        "bin": _int(bin_number),
        "drawer": drawer_position(drawer),
    }

    key = bin_display_key()
    headers = {"X-Api-Key": key} if key else {}
    try:
        resp = requests.post(
            # # 8 s, not 3: on a cold start the gateway switches the outlets on (800 ms), then
            # sends to every receiver before it answers, which can pass 3 s and used to surface
            # as "Couldn't reach the bin display" while the locate had in fact worked.
            f"{url.rstrip('/')}/bin", json=payload, headers=headers, timeout=8
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        return False, str(exc)
    return True, None


def fetch_bin_display_status():
    """Ask the gateway what it knows: its own build, and each display's build and counters.

    Returns (data, error). error is None both when it worked and when no display is
    configured at all, matching push_bin_display — "nothing to do" is not a failure the
    user needs told about.
    """
    from ..hardware_config import bin_display_key, bin_display_url

    url = bin_display_url()
    if not url:
        return None, None

    import requests

    key = bin_display_key()
    headers = {"X-Api-Key": key} if key else {}
    try:
        resp = requests.get(f"{url.rstrip('/')}/status", headers=headers, timeout=3)
        resp.raise_for_status()
    except requests.RequestException as exc:
        return None, str(exc)
    try:
        return resp.json(), None
    except ValueError:
        # Something else is answering on that address: a web page, a captive portal.
        return None, "that address answered, but not like the gateway (it did not send JSON)"


@login_required
def locate_drawer_led(request, pk):
    drawer = get_object_or_404(Drawer, pk=pk)
    if request.method == "POST":
        # Display first: the number lands in milliseconds, while the LED requests can take a
        # second or two each. A number that appears afterwards reads as a fault.
        _, display_error = push_bin_display(0, drawer)
        lit, errors, error_reason = _locate_drawer(drawer)
        if error_reason:
            messages.error(request, error_reason)
        if lit:
            messages.success(request, f"Lit up {lit} indicator{'s' if lit != 1 else ''} for {drawer}.")
        if errors:
            messages.error(request, "Couldn't reach the LED controller for: " + "; ".join(errors))
        # A drawer-level locate says nothing about which bin, so the bin pair blanks
        # rather than showing a number that would be a guess.
        if display_error:
            messages.warning(request, f"Couldn't reach the bin display: {display_error}")
    return redirect("inventory:drawer_detail", pk=drawer.pk)


@login_required
def locate_stock_item(request, pk):
    """Like locate_drawer_led, but for one specific StockItem — if it has a bin_number
    set, includes which row/column (1-4 each) so the animation conveys bin-level detail,
    not just "somewhere in this drawer"."""
    stock_item = get_object_or_404(StockItem, pk=pk)
    if request.method == "POST":
        drawer = stock_item.drawer
        if not drawer:
            messages.error(request, "This item isn't in a drawer (container-level only) — nothing to light up.")
            return redirect("inventory:part_detail", pk=stock_item.part_id)

        # Display first, LEDs second (see locate_drawer_led).
        _, display_error = push_bin_display(stock_item.bin_number or 0, drawer)

        # Only a divided drawer needs the row/column readout; with a single bin it would
        # light one LED (row 1, column 1) after the breathe, which reads as a stray dot.
        divided = drawer.bins.count() > 1
        lit, errors, error_reason = _locate_drawer(
            drawer,
            row=stock_item.bin_row if divided else None,
            col=stock_item.bin_column if divided else None,
        )
        if error_reason:
            messages.error(request, error_reason)
        if lit:
            bin_note = ""
            if stock_item.bin_number:
                bin_note = f", bin {stock_item.bin_number}"
                if divided:
                    bin_note += f" (row {stock_item.bin_row}, column {stock_item.bin_column})"
            messages.success(request, f"Lit up {lit} indicator{'s' if lit != 1 else ''} for {drawer}{bin_note}.")
        if errors:
            messages.error(request, "Couldn't reach the LED controller for: " + "; ".join(errors))
        # The bin pair already carries the number; nothing more to send here.
        if display_error:
            messages.warning(request, f"Couldn't reach the bin display: {display_error}")
    return redirect("inventory:part_detail", pk=stock_item.part_id)


@login_required
def locate_bin(request, pk):
    b = get_object_or_404(Bin.objects.select_related("drawer"), pk=pk)
    if request.method == "POST":
        # Display first, LEDs second (see locate_drawer_led).
        _, display_error = push_bin_display(b.bin_number, b.drawer)
        divided = b.drawer.bins.count() > 1
        lit, errors, error_reason = _locate_drawer(
            b.drawer,
            row=b.bin_row if divided else None,
            col=b.bin_column if divided else None,
        )
        if error_reason:
            messages.error(request, error_reason)
        if lit:
            where = f" (row {b.bin_row}, column {b.bin_column})" if divided else ""
            messages.success(request, f"Lit up {lit} indicator{'s' if lit != 1 else ''} for {b}{where}.")
        if errors:
            messages.error(request, "Couldn't reach the LED controller for: " + "; ".join(errors))
        # Locating a bin is exactly the case the display exists for: drawer on the
        # left pair, bin on the right.
        if display_error:
            messages.warning(request, f"Couldn't reach the bin display: {display_error}")
    return redirect("inventory:bin_detail", pk=b.pk)


@login_required
def light_controls(request):
    site = SiteSettings.load()
    # Ask the controller whether a demo is actually running. Best-effort: the page must
    # render even when the controller or the board is unreachable.
    demo_running = False
    try:
        from ..hardware_config import led_url

        _url = led_url()
        if _url:
            import requests

            _resp = requests.get(f"{_url.rstrip('/')}/health", timeout=1)
            if _resp.ok:
                demo_running = bool(_resp.json().get("demo_running"))
    except Exception:
        demo_running = False

    return render(
        request,
        "inventory/light_controls.html",
        {
            "demo_running": demo_running,
            "led_brightness": site.led_brightness,
            "led_default_color": site.led_default_color,
            "demo_modes": DEMO_MODES.items(),
            "power_state": bin_display_power_state(),
        },
    )


@login_required
def led_set_defaults(request):
    if request.method == "POST":
        payload = {}
        brightness = request.POST.get("brightness")
        if brightness:
            try:
                payload["brightness"] = max(0.0, min(1.0, float(brightness) / 100))
            except ValueError:
                pass
        color = request.POST.get("color")  # "#rrggbb" from an <input type=color>
        if color and color.startswith("#") and len(color) == 7:
            payload["color"] = [int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)]
        ok, error = _led_post("set_defaults", payload)
        if ok:
            # Remember what the board just accepted. Without this the page had nothing to
            # render but its own default, so a brightness set to 50% looked like it had
            # reverted; and after a board reset there was no record to send back.
            site = SiteSettings.load()
            changed = []
            if "brightness" in payload:
                site.led_brightness = round(payload["brightness"] * 100)
                changed.append("led_brightness")
            if "color" in payload:
                site.led_default_color = "#{:02x}{:02x}{:02x}".format(*payload["color"])
                changed.append("led_default_color")
            if changed:
                site.save(update_fields=changed)
            messages.success(request, "Updated light defaults.")
        else:
            messages.error(request, f"Couldn't reach the LED controller: {error}")
    return redirect("inventory:light_controls")


@login_required
def led_room_light(request):
    if request.method == "POST":
        on = request.POST.get("on") == "1"
        payload = {"on": on}
        color = request.POST.get("color")
        if on and color and color.startswith("#") and len(color) == 7:
            payload["color"] = [int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)]
        ok, error = _led_post("room_light", payload)
        if ok:
            messages.success(request, "Room light on." if on else "Room light off.")
        else:
            messages.error(request, f"Couldn't reach the LED controller: {error}")
    return redirect("inventory:light_controls")


# The patterns the controller's firmware knows by name. Listed here rather than passed
# straight through, so a typo can't send the board something it has never heard of.
DEMO_MODES = {
    "comet": "Comet chase",
    "wave": "Rainbow wave",
    "theater": "Theater chase",
    "twinkle": "Twinkle",
}


@login_required
def led_demo(request):
    if request.method == "POST":
        on = request.POST.get("on") == "1"
        mode = (request.POST.get("mode") or "comet").strip().lower()
        if mode not in DEMO_MODES:
            messages.error(request, f"Unknown demo pattern “{mode}”.")
            return redirect("inventory:light_controls")
        payload = {"on": on, "mode": mode}
        if on and mode == "theater":
            # Theatre marches one LED per drawer segment. Send the segment starts so it
            # steps drawer to drawer instead of pixel to pixel -- on the cabinets the
            # pixels are unevenly spaced and a pixel chase looks like a colour change.
            segments = {}
            for segment in DrawerLedSegment.objects.all():
                marks = segments.setdefault(segment.led_strip, [])
                mark = [segment.led_start_index, segment.led_count]
                if mark not in marks:
                    marks.append(mark)
            marks_by_strip = {strip: sorted(marks) for strip, marks in segments.items() if marks}
            if marks_by_strip:
                payload["segments"] = marks_by_strip
        ok, error = _led_post("demo", payload)
        if ok:
            if on:
                messages.success(request, f"{DEMO_MODES[mode]} running — enjoy the show!")
            else:
                messages.success(request, "Lights returned to normal.")
        else:
            messages.error(request, f"Couldn't reach the LED controller: {error}")
    return redirect("inventory:light_controls")


def bin_display_power_state():
    """Read the gateway's outlet state, or None when it cannot be reached."""
    from ..hardware_config import bin_display_key, bin_display_url

    url = bin_display_url()
    if not url:
        return None
    import requests

    key = bin_display_key()
    headers = {"X-Api-Key": key} if key else {}
    try:
        resp = requests.get(f"{url.rstrip('/')}/power", headers=headers, timeout=2)
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError):
        return None
    data["idle_minutes"] = int(data.get("idle_ms_left") or 0) // 60000
    return data


def set_bin_display_power(on):
    """Switch the LED outlet. Returns (ok, error)."""
    from ..hardware_config import bin_display_key, bin_display_url

    url = bin_display_url()
    if not url:
        return False, "No bin display configured yet - set its address under Settings."
    import requests

    key = bin_display_key()
    headers = {"X-Api-Key": key} if key else {}
    try:
        resp = requests.get(
            f"{url.rstrip('/')}/power",
            params={"on": "1" if on else "0"},
            headers=headers,
            timeout=8,
        )
        resp.raise_for_status()
    except requests.RequestException as exc:
        return False, str(exc)
    return True, None


@login_required
def led_power(request):
    """Turn the LED supply on or off. The gateway owns the outlet; this just asks it."""
    if request.method == "POST":
        on = request.POST.get("on") == "1"
        ok, error = set_bin_display_power(on)
        if ok:
            messages.success(request, "LED supply on." if on else "LED supply off.")
        else:
            messages.error(request, f"Couldn't switch the LED supply: {error}")
    return redirect("inventory:light_controls")
