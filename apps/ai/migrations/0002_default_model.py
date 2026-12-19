from django.db import migrations


def add(apps, schema_editor):
    apps.get_model("ai", "LlmModelConfiguration").objects.create(
        purpose="default", model_name="qwen3:4b-instruct-2507-q4_K_M"
    )


class Migration(migrations.Migration):
    dependencies = [("ai", "0001_initial")]

    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
