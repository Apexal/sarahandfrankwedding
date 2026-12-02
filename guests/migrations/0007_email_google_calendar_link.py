"""Add the Google Calendar link beside the .ics link in the stored email bodies.

Rows still carrying the seeded "Add to calendar" line (from 0002) get the new line from
`guests/templates/guests/email/<key>.html`; a row edited so that line no longer matches is
left alone, and needs the link added by hand in /manage/ if wanted.
"""

from django.db import migrations

TEMPLATE_KEYS = ("save_the_date", "address_nudge", "rsvp_confirmation")
OLD_LINE = (
    '<p style="margin: 0 0 32px; text-align: center; font-size: 14px;"><a href="{{ ics_url }}" style'
    '="color: #7a6f63;">Add to calendar</a></p>'
)
NEW_LINE = (
    '<p style="margin: 0 0 32px; text-align: center; font-size: 14px; color: #7a6f63;">Add to calend'
    'ar: <a href="{{ ics_url }}" style="color: #7a6f63;">Apple or Outlook</a> &middot; <a href="{{ g'
    'oogle_calendar_url }}" style="color: #7a6f63;">Google</a></p>'
)


def _swap(apps, old: str, new: str) -> None:
    EmailTemplateVersion = apps.get_model("messaging", "EmailTemplateVersion")
    for row in EmailTemplateVersion.objects.filter(template_key__in=TEMPLATE_KEYS):
        if row.html_body_template.count(old) == 1:
            row.html_body_template = row.html_body_template.replace(old, new)
            row.save(update_fields=["html_body_template", "updated_at"])


def forwards(apps, schema_editor) -> None:
    _swap(apps, OLD_LINE, NEW_LINE)


def backwards(apps, schema_editor) -> None:
    _swap(apps, NEW_LINE, OLD_LINE)


class Migration(migrations.Migration):
    dependencies = [
        ("guests", "0006_household_likelihood"),
        ("messaging", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
