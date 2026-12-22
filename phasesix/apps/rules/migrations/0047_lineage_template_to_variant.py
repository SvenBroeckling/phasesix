"""A lineage's template becomes its variant (``Template.variant_of``)."""

from django.db import migrations
from django.db.models import Count, OuterRef, Subquery


def to_variants(apps, schema_editor):
    Lineage = apps.get_model("rules", "Lineage")
    Template = apps.get_model("rules", "Template")
    linked = Lineage.objects.filter(template__isnull=False)
    shared = (
        linked.order_by()
        .values("template_id")
        .annotate(total=Count("pk"))
        .filter(total__gt=1)
        .values("template_id")
    )
    clashes = linked.filter(template__in=shared).order_by("template_id", "pk")
    if clashes:
        raise RuntimeError(
            "A template can be the variant of one lineage only, but these lineages "
            "share theirs: "
            + ", ".join(
                f"lineage {lineage.pk} ({lineage.name_de}) with template "
                f"{lineage.template_id}"
                for lineage in clashes
            )
            + ". Give each lineage a template of its own, then migrate again."
        )
    Template.objects.filter(lineage__isnull=False).update(
        variant_of=Subquery(
            Lineage.objects.filter(template=OuterRef("pk")).values("pk")[:1]
        )
    )


def to_templates(apps, schema_editor):
    """The first variant by id becomes the lineage's template again."""
    Lineage = apps.get_model("rules", "Lineage")
    Template = apps.get_model("rules", "Template")
    Lineage.objects.update(
        template=Subquery(
            Template.objects.filter(variant_of=OuterRef("pk"))
            .order_by("pk")
            .values("pk")[:1]
        )
    )


class Migration(migrations.Migration):
    dependencies = [("rules", "0046_template_variant_of")]

    operations = [migrations.RunPython(to_variants, to_templates)]
