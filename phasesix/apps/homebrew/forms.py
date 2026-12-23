from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator
from django.db import transaction
from django.utils.translation import gettext_lazy as _

from apps.armory.models import (
    AttackMode,
    Item,
    RiotGear,
    RiotGearProtection,
    Weapon,
    WeaponKeyword,
)
from apps.body_modifications.models import (
    BodyModification,
    BodyModificationSocketLocation,
)
from apps.characters.energy import starts_switched_on
from apps.horror.models import Quirk, QuirkModifier
from apps.magic.models import BaseSpell
from apps.potions.models import Recipe
from apps.rules.models import (
    Foe,
    FoeAction,
    FoeFeature,
    FoeProtection,
    Template,
    TemplateModifier,
)
from apps.worlds.models import Language

#: ``?place=plot`` on the creation modal's URL: opened from the campaign
#: plot (the register, a scene's foe picker), so new homebrew starts hidden.
PLACE_PLOT = "plot"

#: What belongs in the description and what in the rules of a weapon, riot gear
#: or an item. By form field, the English ones for the forms built from these
#: (``get_homebrew_review_form_class``).
GEAR_DESCRIPTION_HELP_TEXT = _(
    "What it looks like, where it comes from and what story it has."
)
GEAR_RULES_HELP_TEXT = _(
    "What it does in play that its values don't already say, such as tests, "
    "bonus dice, conditions or how long an effect lasts. May stay empty."
)
GEAR_HELP_TEXTS = {
    "description_de": GEAR_DESCRIPTION_HELP_TEXT,
    "description_en": GEAR_DESCRIPTION_HELP_TEXT,
    "rules_de": GEAR_RULES_HELP_TEXT,
    "rules_en": GEAR_RULES_HELP_TEXT,
}
GEAR_WIDGETS = {name: forms.Textarea(attrs={"rows": 4}) for name in GEAR_HELP_TEXTS}


class CreateHomebrewForm(forms.ModelForm):
    """Create homebrew for a character, or for a campaign without one.

    Whether the campaign's players see the new object
    (``visible_to_players``): the game master chooses it in the field
    ``visible_to_players`` when creating for the campaign or for one of its
    plot's characters (an NPC, a predefined character). Its initial value is
    the default by place: shown when made on the campaign's Homebrew tab,
    hidden when made from the campaign plot (``?place=plot``) or for a plot
    character, whose homebrew is plot-side material. What a player makes for
    their own character, and what anyone makes for a player character, is
    brewed for a player character and always shown to the group: no field.

    ``formset_classes`` are the child rows made with the object (a weapon's
    keywords; a foe's actions, features and protection), one inline formset
    class each. The form binds them to its own data under their default
    prefixes (the related names, ``foeaction_set`` and so on) and lists them
    in ``formsets``; it is valid only when every formset is, so a mistyped
    row keeps the object from being saved and shows its errors, and saving
    the object saves them.
    """

    formset_classes = ()

    add_to_character = forms.BooleanField(
        label=_("Add to character"), initial=True, required=False
    )

    def __init__(self, *args, **kwargs):
        self.character = kwargs.pop("character")
        self.campaign = kwargs.pop("campaign")
        self.request = kwargs.pop("request")
        super().__init__(*args, **kwargs)
        if self.offers_visibility:
            self.fields["visible_to_players"] = forms.BooleanField(
                label=_("Visible to players"),
                help_text=self.visibility_help_text,
                initial=self.visible_by_default,
                required=False,
            )
        bound = (self.data, self.files) if self.is_bound else ()
        self.formsets = [
            formset_class(*bound, instance=self.instance)
            for formset_class in self.formset_classes
        ]

    def is_valid(self):
        # Every formset is validated, so each shows its own errors.
        formsets_valid = all([formset.is_valid() for formset in self.formsets])
        return super().is_valid() and formsets_valid

    @property
    def visibility_help_text(self):
        if self._meta.model is Foe:
            return _(
                "Players see it on the campaign's Homebrew tab and may add it to "
                "their characters. Hidden, only you see it until you show it, a "
                "scene shows it or a player character holds it."
            )
        return _(
            "Players see it on the campaign's Homebrew tab and may add it to "
            "their characters. Hidden, only you see it until you show it or a "
            "player character holds it."
        )

    @property
    def for_plot_character(self):
        return self.character is not None and self.character.is_plot_character

    @property
    def offers_visibility(self):
        """Whether the creator chooses who sees it: the campaign's game master
        creating for the campaign or for a character of its plot."""
        if self.campaign is None or not self.campaign.may_edit(self.request.user):
            return False
        return self.character is None or self.for_plot_character

    @property
    def visible_by_default(self):
        if self.for_plot_character:
            return False
        return getattr(self.request, "GET", {}).get("place") != PLACE_PLOT

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.created_by = self.request.user
        obj.is_homebrew = True
        obj.homebrew_character = self.character
        obj.homebrew_campaign = self.campaign
        if self.offers_visibility:
            obj.visible_to_players = self.cleaned_data["visible_to_players"]
        else:
            # A plot character's homebrew without a campaign (an NPC of a
            # master) starts hidden like any other plot-side material.
            obj.visible_to_players = not self.for_plot_character
        if commit:
            obj.save()
            if hasattr(obj, "extensions"):
                if self.character is not None:
                    obj.extensions.set(self.character.extensions.all())
                elif self.campaign is not None:
                    obj.extensions.set(self.campaign.extensions.all())
            self.save_m2m()
            for formset in self.formsets:
                formset.instance = obj
                formset.save()
        return obj


class CreateItemForm(CreateHomebrewForm):
    class Meta:
        model = Item
        fields = [
            "name_de",
            "description_de",
            "rules_de",
            "rarity",
            "type",
            "weight",
            "price",
            "concealment",
            "charges",
            "is_container",
            "image",
        ]
        help_texts = {
            **GEAR_HELP_TEXTS,
            "charges": _("Leave blank for non-chargeable items"),
            "is_container": _("Check if this item can hold other items"),
        }
        widgets = GEAR_WIDGETS

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["weight"].initial = 1
        self.fields["price"].initial = 10
        self.fields["concealment"].initial = 0

    def save(self, commit=True):
        item = super().save(commit=commit)
        if self.character is not None and self.cleaned_data["add_to_character"]:
            self.character.characteritem_set.create(item=item)
        return item


CreateRiotGearProtectionFormSet = forms.inlineformset_factory(
    parent_model=RiotGear,
    model=RiotGearProtection,
    fields=["protection_type", "value"],
    extra=3,
    can_delete=False,
    labels={"protection_type": _("Protection Type")},
)


class CreateRiotGearForm(CreateHomebrewForm):
    formset_classes = (CreateRiotGearProtectionFormSet,)

    class Meta:
        model = RiotGear
        fields = [
            "name_de",
            "type",
            "description_de",
            "rules_de",
            "encumbrance",
            "weight",
            "price",
            "concealment",
            "image",
        ]
        help_texts = GEAR_HELP_TEXTS
        widgets = GEAR_WIDGETS

    def save(self, commit=True):
        riot_gear = super().save(commit=commit)
        if self.character is not None and self.cleaned_data["add_to_character"]:
            self.character.characterriotgear_set.create(riot_gear=riot_gear)
            self.character.clear_aspect_modifiers_cache()
        return riot_gear


CreateWeaponKeywordFormSet = forms.inlineformset_factory(
    parent_model=Weapon,
    model=WeaponKeyword,
    fields=["keyword", "value"],
    extra=3,
    can_delete=False,
    labels={"keyword": _("Keyword")},
)


class CreateWeaponForm(CreateHomebrewForm):
    formset_classes = (CreateWeaponKeywordFormSet,)

    class Meta:
        model = Weapon
        fields = [
            "name_de",
            "description_de",
            "rules_de",
            "type",
            "is_hand_to_hand_weapon",
            "is_throwing_weapon",
            "weight",
            "price",
            "image",
        ]
        help_texts = GEAR_HELP_TEXTS
        widgets = GEAR_WIDGETS

    def save(self, commit=True):
        weapon = super().save(commit=commit)
        if weapon.is_hand_to_hand_weapon:
            weapon.attack_modes.add(AttackMode.objects.get(name_en="Hand to Hand"))
        elif weapon.is_throwing_weapon:
            weapon.attack_modes.add(AttackMode.objects.get(name_en="Throwing"))
        else:
            weapon.attack_modes.add(AttackMode.objects.get(name_en="Burst mode"))
            weapon.attack_modes.add(AttackMode.objects.get(name_en="Single shot"))

        if self.character is not None and self.cleaned_data["add_to_character"]:
            self.character.characterweapon_set.create(weapon=weapon)

        return weapon


class CreateBaseSpellForm(CreateHomebrewForm):
    class Meta:
        model = BaseSpell
        fields = [
            "name_de",
            "rules_de",
            "spell_point_cost",
            "arcana_cost",
            "range",
            "actions",
            "origin",
            "type",
            "variant",
            "shape",
            "is_ritual",
        ]

    def save(self, commit=True):
        base_spell = super().save(commit=commit)
        if self.character is not None and self.cleaned_data["add_to_character"]:
            self.character.characterspell_set.create(spell=base_spell)
        return base_spell


CreateBodyModificationLocationFormSet = forms.inlineformset_factory(
    parent_model=BodyModification,
    model=BodyModificationSocketLocation,
    fields=["socket_location", "socket_amount"],
    extra=2,
    can_delete=False,
)


class CreateBodyModificationForm(CreateHomebrewForm):
    formset_classes = (CreateBodyModificationLocationFormSet,)

    class Meta:
        model = BodyModification
        fields = [
            "name_de",
            "type",
            "description_de",
            "rules_de",
            "price",
            "rarity",
            "bio_strain",
            "energy_consumption_ma",
            "charges",
            "image",
        ]

    def save(self, commit=True):
        body_modification = super().save(commit=commit)
        if self.character is not None and self.cleaned_data["add_to_character"]:
            bl = body_modification.bodymodificationsocketlocation_set.first()
            self.character.characterbodymodification_set.create(
                body_modification=body_modification,
                socket_location=bl.socket_location,
                socket_amount=bl.socket_amount,
                is_active=starts_switched_on(body_modification),
            )
            self.character.clear_aspect_modifiers_cache()
        return body_modification


CreateTemplateModifierFormSet = forms.inlineformset_factory(
    parent_model=Template,
    model=TemplateModifier,
    fields=[
        "aspect",
        "aspect_modifier",
        "attribute",
        "attribute_modifier",
        "skill",
        "skill_modifier",
        "knowledge",
        "knowledge_modifier",
        "unlocks_spell_origin",
        "allows_priest_actions",
    ],
    extra=2,
    can_delete=False,
)


class CreateTemplateForm(CreateHomebrewForm):
    formset_classes = (CreateTemplateModifierFormSet,)

    class Meta:
        model = Template
        fields = [
            "name_de",
            "category",
            "rules_de",
            "cost",
            "show_rules_in_combat",
            "show_in_attack_dice_rolls",
            "quote",
            "quote_author",
        ]

    def save(self, commit=True):
        template = super().save(commit=commit)
        if self.character is not None and self.cleaned_data["add_to_character"]:
            self.character.add_template(template)
        return template


CreateQuirkModifierFormSet = forms.inlineformset_factory(
    parent_model=Quirk,
    model=QuirkModifier,
    fields=[
        "aspect",
        "aspect_modifier",
        "attribute",
        "attribute_modifier",
        "skill",
        "skill_modifier",
        "knowledge",
        "knowledge_modifier",
        "unlocks_spell_origin",
        "allows_priest_actions",
    ],
    extra=2,
    can_delete=False,
)


class CreateQuirkForm(CreateHomebrewForm):
    formset_classes = (CreateQuirkModifierFormSet,)

    class Meta:
        model = Quirk
        fields = [
            "name_de",
            "category",
            "description_de",
            "positive_effects_de",
            "negative_effects_de",
        ]

    def save(self, commit=True):
        quirk = super().save(commit=commit)
        if self.character is not None and self.cleaned_data["add_to_character"]:
            self.character.add_quirk(quirk)
        return quirk


class CreateLanguageForm(CreateHomebrewForm):
    class Meta:
        model = Language
        fields = [
            "name_de",
            "country_name_de",
            "amount_of_people_speaking",
            "group",
        ]

    def save(self, commit=True):
        language = super().save(commit=commit)
        if self.character is not None and self.cleaned_data["add_to_character"]:
            self.character.characterlanguage_set.create(language=language)
        return language


CreateFoeActionFormSet = forms.inlineformset_factory(
    parent_model=Foe,
    model=FoeAction,
    fields=[
        "name_de",
        "skill",
        "effect_de",
    ],
    extra=2,
    can_delete=False,
)
CreateFoeActionFormSet.legend = _("Actions")

CreateFoeFeatureFormSet = forms.inlineformset_factory(
    parent_model=Foe,
    model=FoeFeature,
    fields=["name_de", "kind", "description_de", "ordering"],
    extra=2,
    can_delete=False,
)
CreateFoeFeatureFormSet.legend = _("Features")

#: Said once above a foe's protection rows (``legend``, ``hint``), not under each value.
FOE_PROTECTION_HINT = FoeProtection._meta.get_field("value").help_text


def listed_twice(protection_type):
    return _("%(kind)s is listed twice.") % {"kind": protection_type}


class FoeProtectionRowForm(forms.ModelForm):
    """A row of a foe's protection. Whether its kind is taken is not checked
    against the database row by row, where a row deleted or changed in the
    same submit would still count: the formset checks the rows as they will
    be (``FoeProtectionRowsMixin``). The other constraints (the value's
    range) still are."""

    def validate_constraints(self):
        exclude = {*self._get_validation_exclusions(), "protection_type"}
        try:
            self.instance.validate_constraints(exclude=exclude)
        except ValidationError as error:
            self._update_errors(error)


class FoeProtectionRowsMixin:
    """For a formset of ``FoeProtectionRowForm`` rows, the uniqueness of a
    kind, the only one a foe's protection rows have, on the rows as the
    submit leaves them.

    A kind in two rows that stay (new or saved) is refused on each of them
    and above the rows with the kind's name, instead of Django's message
    that names the field; so is a kind that a row the form did not show
    (added meanwhile) already has. A row deleted in the same submit no
    longer counts, and two saved rows may swap their kinds: ``save``
    removes the deleted rows and the rows whose kind changes first, and
    saves those again under their own ids.
    """

    def validate_unique(self):
        rows = {}
        for form in self.forms:
            kind = getattr(form, "cleaned_data", {}).get("protection_type")
            if kind is not None and not self._should_delete_form(form):
                rows.setdefault(kind, []).append(form)
        if self.instance.pk is not None and rows:
            shown = [form.instance.pk for form in self.initial_forms]
            unseen = set(
                FoeProtection.objects.filter(
                    foe=self.instance, protection_type__in=rows
                )
                .exclude(pk__in=[pk for pk in shown if pk is not None])
                .values_list("protection_type", flat=True)
            )
            for kind in rows:
                if kind.pk in unseen:
                    rows[kind].append(None)
        messages = []
        for kind, forms_of_kind in rows.items():
            if len(forms_of_kind) < 2:
                continue
            message = listed_twice(kind)
            messages.append(message)
            for form in forms_of_kind:
                if form is not None:
                    form.add_error("protection_type", message)
        if messages:
            raise ValidationError(messages)

    def save(self, commit=True):
        with transaction.atomic():
            return super().save(commit)

    def save_existing_objects(self, commit=True):
        if commit:
            # Out of the way of the unique kind first: the rows to delete,
            # and the rows that change their kind, which ``save`` then
            # writes again (an update of no row inserts it, with its id).
            moving = [
                form.instance.pk
                for form in self.initial_forms
                if form.instance.pk is not None
                and (
                    form in self.deleted_forms
                    or (form.has_changed() and "protection_type" in form.changed_data)
                )
            ]
            FoeProtection.objects.filter(pk__in=moving).delete()
        return super().save_existing_objects(commit)


class CreateFoeProtectionBaseFormSet(FoeProtectionRowsMixin, forms.BaseInlineFormSet):
    pass


CreateFoeProtectionFormSet = forms.inlineformset_factory(
    parent_model=Foe,
    model=FoeProtection,
    form=FoeProtectionRowForm,
    formset=CreateFoeProtectionBaseFormSet,
    fields=["protection_type", "value"],
    extra=2,
    can_delete=False,
    help_texts={"value": ""},
)
CreateFoeProtectionFormSet.legend = _("Protection")
CreateFoeProtectionFormSet.hint = FOE_PROTECTION_HINT


def limit_group_size(form):
    """Give ``form``'s ``group_size`` field the upper bound
    ``Foe.GROUP_SIZE_MAX`` (the model field has only its minimum)."""
    field = form.fields.get("group_size")
    if field is not None:
        field.max_value = Foe.GROUP_SIZE_MAX
        field.validators.append(MaxValueValidator(Foe.GROUP_SIZE_MAX))
        field.widget.attrs["max"] = Foe.GROUP_SIZE_MAX


class FoeGroupSizeForm(forms.ModelForm):
    """Base of the foe forms (create, review, lore and the campaign's
    homebrew editor): a foe whose role is not in ``Foe.GROUP_SIZE_ROLES`` is
    saved without a group size, whatever was posted, and a size is at most
    ``Foe.GROUP_SIZE_MAX``. The browser hides the field for those roles;
    this keeps a stale or hand-made post out too.

    The number ``actions`` is labelled "Actions per round", as on the cards,
    so it is not mistaken for the list of actions right below it."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        limit_group_size(self)
        if "actions" in self.fields:
            self.fields["actions"].label = _("Actions per round")

    def clean(self):
        cleaned_data = super().clean()
        role = cleaned_data.get("role", self.instance.role)
        if "group_size" in self.fields and role not in Foe.GROUP_SIZE_ROLES:
            cleaned_data["group_size"] = None
        return cleaned_data


class CreateFoeForm(FoeGroupSizeForm, CreateHomebrewForm):
    #: The base of the German/English forms built from this one
    #: (``curators_desk.forms.get_homebrew_review_form_class``).
    review_base_form = FoeGroupSizeForm

    formset_classes = (
        CreateFoeActionFormSet,
        CreateFoeFeatureFormSet,
        CreateFoeProtectionFormSet,
    )

    class Meta:
        model = Foe
        fields = [
            "name_de",
            "type",
            "role",
            "tier",
            "group_size",
            "short_description_de",
            "motives_and_tactics_de",
            "health",
            "movement",
            "strength",
            "dexterity",
            "mind",
            "actions",
            "stress_test_succeeded_stress",
            "stress_test_failed_stress",
            "image",
        ]

    def save(self, commit=True):
        foe = super().save(commit=commit)
        if self.character is not None and self.cleaned_data["add_to_character"]:
            self.character.characterfoe_set.create(
                foe=foe, health=foe.health, max_health=foe.health, name=foe.name_de
            )
        if self.campaign is not None:
            # On the campaign's plot, in no scene yet.
            self.campaign.get_or_create_plot().foes.add(foe)
        return foe


class CreateRecipeForm(CreateHomebrewForm):
    class Meta:
        model = Recipe
        fields = [
            "name_de",
            "category",
            "description_de",
            "difficulty",
            "expected_amount",
        ]

    def save(self, commit=True):
        recipe = super().save(commit=commit)
        if self.character is not None and self.cleaned_data["add_to_character"]:
            self.character.characterrecipe_set.create(recipe=recipe)
        if self.campaign is not None:
            self.campaign.campaignrecipe_set.create(recipe=recipe)
        return recipe
