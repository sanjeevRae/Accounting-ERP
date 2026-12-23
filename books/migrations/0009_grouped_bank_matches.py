from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("books", "0008_ledger_index")]
    operations = [
        migrations.AddField(
            model_name=model, name="match_group", field=models.UUIDField(db_index=True, null=True)
        )
        for model in ("entry", "statement")
    ]
