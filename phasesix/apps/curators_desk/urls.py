from django.contrib.admin.views.decorators import staff_member_required
from django.urls import path

from apps.curators_desk import views

app_name = "curators_desk"

urlpatterns = [
    path("", staff_member_required(views.DashboardView.as_view()), name="dashboard"),
    path(
        "master_plots/",
        staff_member_required(views.MasterPlotsView.as_view()),
        name="master_plots",
    ),
    path(
        "master_plots/create/",
        staff_member_required(views.CreateMasterPlotView.as_view()),
        name="create_master_plot",
    ),
    path(
        "plots/<int:pk>/",
        staff_member_required(views.MasterPlotView.as_view()),
        name="master_plot",
    ),
    path(
        "plots/<int:pk>/delete/",
        staff_member_required(views.DeleteMasterPlotView.as_view()),
        name="delete_master_plot",
    ),
    path(
        "roll_statistics/",
        staff_member_required(views.RollStatisticsView.as_view()),
        name="roll_statistics",
    ),
    path(
        "template_statistics/",
        staff_member_required(views.TemplateStatisticsView.as_view()),
        name="template_statistics",
    ),
    path(
        "templates_by_id/",
        staff_member_required(views.TemplatesByIdView.as_view()),
        name="templates_by_id",
    ),
    path(
        "extension_grid/<type>/",
        staff_member_required(views.ExtensionGrid.as_view()),
        name="extension_grid",
    ),
    path(
        "translation_status/",
        staff_member_required(views.TranslationStatusView.as_view()),
        name="translation_status",
    ),
    path(
        "review_homebrew/",
        staff_member_required(views.ReviewHomebrewView.as_view()),
        name="review_homebrew",
    ),
    path(
        "keep_homebrew/",
        staff_member_required(views.KeepHomebrewView.as_view()),
        name="keep_homebrew",
    ),
    path(
        "accept_homebrew/",
        staff_member_required(views.AcceptHomebrewView.as_view()),
        name="accept_homebrew",
    ),
    path(
        "update_homebrew/",
        staff_member_required(views.UpdateHomebrewView.as_view()),
        name="update_homebrew",
    ),
    path(
        "translate_homebrew/",
        staff_member_required(views.TranslateHomebrewView.as_view()),
        name="translate_homebrew",
    ),
    path(
        "generate_homebrew_image/",
        staff_member_required(views.GenerateHomebrewImageView.as_view()),
        name="generate_homebrew_image",
    ),
]
