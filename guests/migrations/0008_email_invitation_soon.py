"""Say the invitation follows "soon" in the stored save-the-date email, now that it is 2027.

A row still carrying the seeded "in the new year" wording (from 0002) gets the new wording
from `guests/templates/guests/email/save_the_date.html`; a row edited so that wording no
longer matches is left alone. Reversing is a no-op: the old wording is out of date.
"""

from django.db import migrations

OLD_TEXT = "a formal invitation will follow in the new year."
NEW_TEXT = "a formal invitation will follow soon."


def forwards(apps, schema_editor) -> None:
    EmailTemplateVersion = apps.get_model("messaging", "EmailTemplateVersion")
    for row in EmailTemplateVersion.objects.filter(template_key="save_the_date"):
        if OLD_TEXT in row.html_body_template:
            row.html_body_template = row.html_body_template.replace(OLD_TEXT, NEW_TEXT)
            row.save(update_fields=["html_body_template", "updated_at"])


class Migration(migrations.Migration):
    dependencies = [
        ("guests", "0007_email_google_calendar_link"),
        ("messaging", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
