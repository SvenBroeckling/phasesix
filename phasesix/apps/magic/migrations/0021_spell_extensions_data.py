"""Give the existing spells and spell templates their extensions (0020).

Until now every spell was offered in every world with magic. Canon spells become
Tirakan spells; the generic ones are tagged ``magic`` later by the curators. Spell
templates are generic mechanics and become ``magic`` content.

Homebrew spells follow their owner, as a new one does (``homebrew.forms``): a
character's spell its character's extensions, a campaign's spell the campaign's
world, epoch and extensions, plot lore the master plot's (``curators_desk.lore``).
``HOMEBREW_FOLLOWS_OWNER = False`` tags them like canon spells instead.

An extension that does not exist (an empty database) is skipped. Going back drops
the field in 0020; this step has nothing to undo.
"""

from django.db import migrations

CANON_SPELL_EXTENSION = "tirakan"
SPELL_TEMPLATE_EXTENSION = "magic"
HOMEBREW_FOLLOWS_OWNER = True


def _owner_extensions(spell):
    """The extension ids of a homebrew spell's owner, empty without one."""
    for owner in (spell.homebrew_character, spell.homebrew_campaign):
        if owner is None:
            continue
        ids = set(owner.extensions.values_list("pk", flat=True))
        if owner is spell.homebrew_campaign:
            ids |= {owner.world_extension_id, owner.epoch_extension_id}
        return ids - {None}
    plot = spell.homebrew_plot
    if plot is not None:
        ids = set(plot.extensions.values_list("pk", flat=True))
        return (ids | {plot.world_extension_id, plot.epoch_extension_id}) - {None}
    return set()


def tag(apps, schema_editor):
    Extension = apps.get_model("rules", "Extension")
    BaseSpell = apps.get_model("magic", "BaseSpell")
    SpellTemplate = apps.get_model("magic", "SpellTemplate")
    extensions = dict(Extension.objects.values_list("identifier", "pk"))

    canon = extensions.get(CANON_SPELL_EXTENSION)
    rows = []
    spells = BaseSpell.objects.select_related(
        "homebrew_character", "homebrew_campaign", "homebrew_plot"
    )
    for spell in spells:
        ids = set()
        if spell.is_homebrew and HOMEBREW_FOLLOWS_OWNER:
            ids = _owner_extensions(spell)
        if not ids and canon is not None:
            ids = {canon}
        rows += [
            BaseSpell.extensions.through(basespell_id=spell.pk, extension_id=pk)
            for pk in ids
        ]
    BaseSpell.extensions.through.objects.bulk_create(rows, ignore_conflicts=True)

    magic = extensions.get(SPELL_TEMPLATE_EXTENSION)
    if magic is not None:
        SpellTemplate.extensions.through.objects.bulk_create(
            [
                SpellTemplate.extensions.through(
                    spelltemplate_id=pk, extension_id=magic
                )
                for pk in SpellTemplate.objects.values_list("pk", flat=True)
            ],
            ignore_conflicts=True,
        )


class Migration(migrations.Migration):
    dependencies = [
        ("magic", "0020_extensions"),
        ("rules", "0038_foeprotection"),
        ("characters", "0044_characterfoe_protection_used"),
        ("campaigns", "0046_campaign_session_zero_done"),
        ("plots", "0042_plot_epoch_extensions"),
    ]

    operations = [migrations.RunPython(tag, migrations.RunPython.noop)]
