"""The two fields the bin display needs: where the ESP32 gateway is, and its shared secret."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventory", "0038_sitesettings_led_brightness_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="sitesettings",
            name="bin_display_key",
            field=models.CharField(
                blank=True,
                max_length=200,
                help_text="Shared secret for the bin display, if it needs one.",
            ),
        ),
        migrations.AddField(
            model_name="sitesettings",
            name="bin_display_url",
            field=models.CharField(
                blank=True,
                max_length=300,
                help_text=(
                    "Address of the ESP32 that puts the located location on a 7-segment "
                    "display, e.g. http://192.168.1.60 — blank means no display is configured."
                ),
            ),
        ),
    ]
