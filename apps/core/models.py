from django.db import models


class AppendOnlyError(RuntimeError):
    pass


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("These records cannot be changed.")

    def bulk_update(self, *args, **kwargs):
        raise AppendOnlyError("These records cannot be changed.")

    def delete(self):
        raise AppendOnlyError("These records cannot be deleted.")


class AppendOnlyModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)

    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise AppendOnlyError("These records cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("These records cannot be deleted.")
