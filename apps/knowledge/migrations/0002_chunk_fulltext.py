from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("knowledge", "0001_initial")]

    operations = [
        migrations.RunSQL(
            "ALTER TABLE document_chunks ADD FULLTEXT INDEX document_chunk_text (content)",
            "ALTER TABLE document_chunks DROP INDEX document_chunk_text",
        )
    ]
