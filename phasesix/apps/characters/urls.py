from django.urls import path

from apps.characters import views

app_name = "characters"

urlpatterns = [
    path("character/<slug:slug>", views.CharacterDetailView.as_view(), name="detail"),
    path(
        "character/<slug:slug>/add-to-start-page",
        views.AddCharacterToStartPageView.as_view(),
        name="add_to_start_page",
    ),
    path(
        "character/<slug:slug>/remove-from-start-page",
        views.RemoveCharacterFromStartPageView.as_view(),
        name="remove_from_start_page",
    ),
    path(
        "character/<slug:slug>/clone",
        views.CloneCharacterView.as_view(),
        name="clone",
    ),
    path(
        "character/<int:pk>/fill_randomly",
        views.CharacterFillRandomView.as_view(),
        name="fill_randomly",
    ),
    path("character/<slug:slug>/pdf", views.CharacterPDFView.as_view(), name="pdf"),
    path(
        "xhr_delete/<int:pk>", views.XhrDeleteCharacterView.as_view(), name="xhr_delete"
    ),
    path("dice_log/<int:pk>", views.XhrDiceLogView.as_view(), name="xhr_dice_log"),
    path(
        "toggle_favorite/<int:pk>",
        views.XhrToggleFavoriteView.as_view(),
        name="xhr_toggle_favorite",
    ),
    path(
        "archive/<int:pk>", views.XhrArchiveCharacterView.as_view(), name="xhr_archive"
    ),
    path(
        "edit_description/<int:pk>",
        views.XhrEditCharacterDescriptionView.as_view(),
        name="xhr_edit_description",
    ),
    # Sidebars and Fragments
    path(
        r"sidebar/<int:pk>/<str:sidebar_template>/",
        views.XhrSidebarView.as_view(),
        name="xhr_sidebar",
    ),
    path(
        r"sidebar/<int:pk>/<str:sidebar_template>/knowledge/<int:knowledge_pk>/",
        views.XhrSidebarView.as_view(),
        name="xhr_sidebar_knowledge",
    ),
    path(
        r"sidebar/<int:pk>/<str:sidebar_template>/action/<int:priest_action_pk>/",
        views.XhrSidebarView.as_view(),
        name="xhr_sidebar_priest_action",
    ),
    path(
        "xhr_detail_fragment/<int:pk>/<fragment_template>",
        views.XhrDetailFragmentView.as_view(),
        name="xhr_detail_fragment",
    ),
    # attributes
    path(
        "attribute/<int:character_attribute_pk>/<mode>/",
        views.CharacterModifyAttributeView.as_view(),
        name="modify_attribute",
    ),
    # health and protection
    path(
        "health/<int:pk>/<mode>/",
        views.CharacterModifyHealthView.as_view(),
        name="modify_health",
    ),
    path(
        "protection/<int:pk>/<protection_type_pk>/<riot_gear_pk>/spend",
        views.CharacterSpendProtectionView.as_view(),
        name="spend_protection",
    ),
    path(
        "protection/<int:pk>/<protection_type_pk>/<riot_gear_pk>/unspend",
        views.CharacterUnspendProtectionView.as_view(),
        name="unspend_protection",
    ),
    path(
        "protection/<int:pk>/restore",
        views.CharacterRestoreAllProtectionView.as_view(),
        name="restore_protection",
    ),
    path("rest/<int:pk>/", views.XhrCharacterRestView.as_view(), name="xhr_rest"),
    # magic
    path(
        "arcana/<int:pk>/<mode>/",
        views.CharacterModifyArcanaView.as_view(),
        name="modify_arcana",
    ),
    path(
        "spell/cast/<int:pk>/",
        views.CharacterCastSpellView.as_view(),
        name="cast_spell",
    ),
    path(
        "xhr_add_spell_template/<int:pk>",
        views.XhrAddSpellTemplateView.as_view(),
        name="xhr_add_spell_template",
    ),
    # pantheon
    path(
        "grace/<int:pk>/<mode>/",
        views.CharacterModifyGraceView.as_view(),
        name="modify_grace",
    ),
    path(
        "attitude/<int:pk>/<mode>/",
        views.CharacterModifyAttitudeView.as_view(),
        name="modify_attitude",
    ),
    # dice
    path(
        "dice/<int:pk>/<mode>/",
        views.CharacterModifyDiceView.as_view(),
        name="modify_dice",
    ),
    # Weapons
    path(
        "attack/<int:characterweapon_pk>/<int:attack_mode_pk>/",
        views.CharacterAttackView.as_view(),
        name="attack",
    ),
    path(
        "reload/<int:characterweapon_pk>/",
        views.CharacterReloadView.as_view(),
        name="reload",
    ),
    # horror
    path(
        "stress/<int:pk>/<str:kind>/<str:mode>/",
        views.CharacterModifyStressView.as_view(),
        name="modify_stress",
    ),
    # civic score (Sternlos)
    path(
        "civic_score/<int:pk>/<str:step>/",
        views.CharacterModifyCivicScoreView.as_view(),
        name="modify_civic_score",
    ),
    # recipes
    path(
        "recipe/<int:pk>/<str:mode>/",
        views.CharacterRecipeActionView.as_view(),
        name="recipe_action",
    ),
    path(
        "recipe/<int:pk>/<str:mode>/<int:ingredient_pk>/",
        views.CharacterRecipeActionView.as_view(),
        name="recipe_ingredient_action",
    ),
    # new character
    path("new/", views.CreateCharacterView.as_view(), name="create_character"),
    path(
        "new/<int:world_pk>/",
        views.CreateCharacterEpochView.as_view(),
        name="create_character_epoch",
    ),
    path(
        "new/<int:world_pk>/<int:epoch_pk>/",
        views.CreateCharacterExtensionsView.as_view(),
        name="create_character_extensions",
    ),
    path(
        "new/data/<int:world_pk>/<int:epoch_pk>/",
        views.CreateCharacterDataView.as_view(),
        name="create_character_data",
    ),
    path(
        "new/info/<int:world_pk>/<int:epoch_pk>/",
        views.CreateCharacterInfoView.as_view(),
        name="create_character_info",
    ),
    path(
        "new/data/<int:epoch_pk>/<int:world_pk>/<int:campaign_pk>/<hash>/<type>/",
        views.CreateCharacterDataView.as_view(),
        name="create_character_data",
    ),
    path(
        "new/variant/<int:pk>/",
        views.CreateCharacterVariantView.as_view(),
        name="create_character_variant",
    ),
    # constructed
    path(
        "new/constructed/<int:pk>",
        views.CreateCharacterConstructedView.as_view(),
        name="create_character_constructed",
    ),
    path(
        "new/constructed/add_template/<int:pk>",
        views.XhrConstructedAddTemplateView.as_view(),
        name="xhr_constructed_add_template",
    ),
    path(
        "new/constructed/preview/<int:pk>",
        views.XhrCreateCharacterPreviewView.as_view(),
        name="xhr_create_character_preview",
    ),
    path(
        "new/constructed/remove_template/<int:pk>",
        views.XhrConstructedRemoveTemplateView.as_view(),
        name="xhr_constructed_remove_template",
    ),
    # Images etc
    path("change_image/<int:pk>", views.ChangeImageView.as_view(), name="change_image"),
    # reputation and status
    path(
        "xhr_reputation/<int:pk>",
        views.XhrCharacterModifyReputationView.as_view(),
        name="xhr_modify_reputation",
    ),
    path(
        "xhr_status_effects/change/<int:pk>/<int:status_effect_pk>/<mode>/",
        views.XhrCharacterStatusEffectsChangeView.as_view(),
        name="xhr_status_effects_change",
    ),
    # pets
    path(
        "xhr_edit_foe/<int:pk>",
        views.XhrEditFoeView.as_view(),
        name="xhr_edit_foe",
    ),
    path(
        "foe/health/<int:pk>/<mode>/",
        views.CharacterFoeModifyHealthView.as_view(),
        name="foe_modify_health",
    ),
    path(
        "foe/protection/<int:pk>/<int:protection_type_pk>/spend/",
        views.CharacterFoeProtectionView.as_view(),
        {"action": "spend"},
        name="foe_spend_protection",
    ),
    path(
        "foe/protection/<int:pk>/<int:protection_type_pk>/restore/",
        views.CharacterFoeProtectionView.as_view(),
        {"action": "restore"},
        name="foe_restore_protection",
    ),
    path(
        "foe/protection/<int:pk>/restore-all/",
        views.CharacterFoeProtectionView.as_view(),
        {"action": "restore-all"},
        name="foe_restore_all_protection",
    ),
    # contacts
    path(
        "xhr_contact/<int:pk>",
        views.XhrContactView.as_view(),
        name="xhr_contact",
    ),
    path(
        "remove_template/<int:pk>/<int:character_template_pk>/",
        views.XhrRemoveTemplateView.as_view(),
        name="xhr_remove_template",
    ),
    # generic add and remove
    path(
        "xhr_character_objects/<str:object_type>",
        views.XhrCharacterObjectsView.as_view(),
        name="xhr_character_objects",
    ),
    path(
        "xhr_character_objects/<int:pk>/<str:object_type>",
        views.XhrCharacterObjectsView.as_view(),
        name="xhr_character_objects",
    ),
    # weapons
    path(
        "xhr_remove_weapon_modification/<int:pk>/<int:weapon_pk>/<int:weapon_modification_pk>",
        views.XhrRemoveWeaponModificationView.as_view(),
        name="xhr_remove_weapon_modification",
    ),
    path(
        "xhr_weapon_condition/<int:pk>/<int:weapon_pk>/<mode>/",
        views.XhrWeaponConditionView.as_view(),
        name="xhr_weapon_condition",
    ),
    # riot gear
    path(
        "xhr_riot_gear_condition/<int:pk>/<int:riot_gear_pk>/<mode>/",
        views.XhrRiotGearConditionView.as_view(),
        name="xhr_riot_gear_condition",
    ),
    path(
        "xhr_toggle_riot_gear_equipped/<int:pk>/<int:riot_gear_pk>",
        views.XhrToggleRiotGearEquippedView.as_view(),
        name="xhr_toggle_riot_gear_equipped",
    ),
    # body modifications
    path(
        "xhr_modify_body_modification/<int:pk>/<int:body_modification_pk>/<mode>",
        views.XhrModifyBodyModificationView.as_view(),
        name="xhr_modify_body_modification",
    ),
    # vehicles
    path(
        "xhr_character_vehicle/<int:pk>/<int:vehicle_pk>/<str:mode>",
        views.XhrCharacterVehicleView.as_view(),
        name="xhr_character_vehicle",
    ),
    path(
        "xhr_vehicle_name/<int:pk>/<int:vehicle_pk>",
        views.XhrVehicleNameView.as_view(),
        name="xhr_vehicle_name",
    ),
    path(
        "xhr_vehicle_slot/<int:pk>/<int:vehicle_pk>/<int:mount_pk>",
        views.XhrVehicleSlotView.as_view(),
        name="xhr_vehicle_slot",
    ),
    # items
    path(
        "xhr_modify_item/<int:pk>/<int:item_pk>/<mode>",
        views.XhrModifyItemView.as_view(),
        name="xhr_modify_item",
    ),
    path(
        "xhr_update_item_sort_order/<int:pk>",
        views.XhrUpdateItemSortOrderView.as_view(),
        name="xhr_update_item_sort_order",
    ),
    path(
        "modify_currency/<int:pk>",
        views.XhrModifyCurrencyView.as_view(),
        name="xhr_modify_currency",
    ),
    path(
        "xhr_put_into/<int:pk>/<int:item_pk>/<int:container_pk>",
        views.XhrPutIntoView.as_view(),
        name="xhr_put_into",
    ),
    path(
        "xhr_put_into/<int:pk>/<int:item_pk>",
        views.XhrPutIntoView.as_view(),
        name="xhr_put_into",
    ),
    # weapon modifications
    path(
        "xhr_add_weapon_modification/<int:pk>",
        views.XhrAddWeaponModificationView.as_view(),
        name="xhr_add_weapon_modification",
    ),
    # Notes
    path(
        "xhr_create_note/<int:pk>",
        views.XhrCreateNoteView.as_view(),
        name="xhr_create_note",
    ),
    path(
        "xhr_update_note/<int:pk>/<int:note_pk>",
        views.XhrUpdateNoteView.as_view(),
        name="xhr_update_note",
    ),
    path(
        "xhr_delete_note/<int:pk>/<int:note_pk>",
        views.XhrDeleteNoteView.as_view(),
        name="xhr_delete_note",
    ),
]
