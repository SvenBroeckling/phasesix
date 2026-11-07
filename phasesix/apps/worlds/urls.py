from django.urls import path

from apps.worlds import views

app_name = "worlds"

urlpatterns = [
    path("", views.WorldListView.as_view(), name="list"),
    path("new/", views.CreateWorldView.as_view(), name="create"),
    path("<slug:slug>/kickoff/", views.WorldKickoffView.as_view(), name="kickoff"),
    path("<slug:slug>/join/<str:token>/", views.WorldJoinView.as_view(), name="join"),
    path(
        "<slug:slug>/members/remove/",
        views.XhrRemoveWorldMemberView.as_view(),
        name="xhr_remove_member",
    ),
    path(
        "<slug:slug>/invite/renew/",
        views.XhrRenewWorldInviteView.as_view(),
        name="xhr_renew_invite",
    ),
    path(
        "<slug:slug>/master/promote/",
        views.XhrPromoteMasterWorldView.as_view(),
        name="xhr_promote_master_world",
    ),
    path(
        "<slug:slug>/showcase/toggle/",
        views.XhrToggleShowcaseWorldView.as_view(),
        name="xhr_toggle_showcase",
    ),
    path("<slug:slug>", views.WorldDetailView.as_view(), name="detail"),
    path(
        "<slug:world_slug>/chronicles/<int:pk>",
        views.ChronicleDetailView.as_view(),
        name="chronicle",
    ),
    path(
        "<slug:world_slug>/<str:slug>",
        views.WikiPageDetailView.as_view(),
        name="wiki_page",
    ),
    path(
        "<slug:world_slug>/<str:slug>/edit",
        views.WikiPageEditTextView.as_view(),
        name="edit_text",
    ),
    path(
        "xhr_create/page/<int:world_pk>",
        views.XhrCreateWikiPageView.as_view(),
        name="xhr_create_wiki_page",
    ),
    path(
        "xhr_create/page/<int:world_pk>/<int:parent_pk>",
        views.XhrCreateWikiPageView.as_view(),
        name="xhr_create_wiki_page",
    ),
    # Sidebars
    path(
        r"sidebar/<str:slug>/<str:sidebar_template>/",
        views.XhrSidebarView.as_view(),
        name="xhr_sidebar",
    ),
    path(
        r"world_sidebar/<str:slug>/<str:sidebar_template>",
        views.XhrWorldSortSubPagesSidebarView.as_view(),
        name="xhr_world_sort_sidebar",
    ),
    path(
        r"wikipage_sidebar/<str:slug>/<str:sidebar_template>",
        views.XhrWikiPageSortSubPagesSidebarView.as_view(),
        name="xhr_wiki_page_sort_sidebar",
    ),
    path(
        "xhr_update_wiki_page_sort_order/<int:pk>/<str:model>",
        views.XhrUpdateItemSortOrderView.as_view(),
        name="xhr_update_wiki_page_sort_order",
    ),
    path(
        r"search_links/<str:world_slug>/",
        views.XhrSearchLinksView.as_view(),
        name="xhr_search_links",
    ),
    path(
        "world_settings/<slug:slug>/",
        views.XhrWorldSettingsView.as_view(),
        name="xhr_world_settings",
    ),
    path(
        "wiki_link_suggestions/<str:world_slug>/",
        views.XhrWikiLinkSuggestionsView.as_view(),
        name="xhr_wiki_link_suggestions",
    ),
    path(
        r"upload_image/<str:slug>/<str:kind>",
        views.XhrUploadImageView.as_view(),
        name="xhr_upload_image",
    ),
    path(
        r"additional_images/<str:slug>/",
        views.XhrAdditionalImagesView.as_view(),
        name="xhr_additional_images",
    ),
    path(
        r"xhr_auto_tag/<int:pk>/", views.XhrAutoTagView.as_view(), name="xhr_auto_tag"
    ),
]
