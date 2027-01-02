from django.urls import path
from django.views.generic import TemplateView
from django.contrib.auth import views as auth_views
from . import views
from . import billing_views
from . import profile_connections
from . import professional_import_views


urlpatterns = [
    path("connections/", profile_connections.index, name="profile_connections"),
    path("connections/import-professional/", professional_import_views.import_professional, name="professional_import"),
    path("connections/toggle/<str:provider>/", profile_connections.toggle_source, name="profile_connection_toggle"),
    path("connections/setup/github/", profile_connections.github_setup, name="profile_connection_github_setup"),
    path("connections/setup/linkedin/", profile_connections.linkedin_setup, name="profile_connection_linkedin_setup"),
    path("connections/review-all/", profile_connections.review_all, name="profile_connections_review_all"),
    path("connections/library/", profile_connections.review_all, name="profile_library"),
    path("connections/connect/<str:provider>/", profile_connections.start, name="profile_connection_start"),
    path("connections/callback/<str:provider>/", profile_connections.callback, name="profile_connection_callback"),
    path("connections/review/<str:provider>/", profile_connections.review, name="profile_connection_review"),
    path("connections/disconnect/<str:provider>/", profile_connections.disconnect, name="profile_connection_disconnect"),
    path("upwork-proposal-generator/", TemplateView.as_view(template_name="upwork_proposal_generator.html"), name="upwork_proposal_generator"),
    path("terms/", views.public_legal_page, {"page": "terms"}, name="terms"),
    path("privacy/", views.public_legal_page, {"page": "privacy"}, name="privacy"),
    path("cookies/", views.public_legal_page, {"page": "cookies"}, name="cookies"),
    path("subscriptions/", views.public_legal_page, {"page": "subscriptions"}, name="subscriptions"),
    path("ai-transparency/", views.public_legal_page, {"page": "ai_transparency"}, name="ai_transparency"),
    path("data-security/", views.public_legal_page, {"page": "data_security"}, name="data_security"),
    path("demo/", views.public_demo, name="public_demo"),

    path("pricing/", billing_views.pricing, name="pricing"),
    path("billing/checkout/", billing_views.checkout, name="billing_checkout"),
    path("billing/portal/", billing_views.portal, name="billing_portal"),
    path("billing/return/", billing_views.checkout_return, name="billing_return"),
    path("billing/webhook/", billing_views.webhook, name="stripe_webhook"),
    path("", views.public_home, name="public_home"),

    path("register/", views.register_user, name="register"),
    path("settings/", views.account_settings, name="account_settings"),

    path("login/", views.login_user, name="login"),

    path("logout/", views.logout_user, name="logout"),

    path(
        "change-password/",
        auth_views.PasswordChangeView.as_view(template_name="password_change.html"),
        name="password_change",
    ),
    path(
        "change-password/done/",
        auth_views.PasswordChangeDoneView.as_view(template_name="password_change_done.html"),
        name="password_change_done",
    ),

    path(
        "dashboard/",
        views.generate_proposal,
        name="dashboard"
    ),

    path(
        "create-profile/",
        views.create_freelancer_profile,
        name="create_freelancer_profile"
    ),

    path(
        "generate-profile-summary/",
        views.generate_profile_summary,
        name="generate_profile_summary"
    ),

    path(
        "add-experience/",
        views.add_work_experience,
        name="add_work_experience"
    ),

    path(
        "my-experiences/",
        views.my_experiences,
        name="my_experiences"
    ),

    path(
        "edit-experience/<int:experience_id>/",
        views.edit_work_experience,
        name="edit_work_experience"
    ),

    path(
        "use-proposal/<int:proposal_id>/",
        views.confirm_use_proposal,
        name="confirm_use_proposal"
    ),

    path(
        "extract-job/",
        views.extract_job_features,
        name="extract_job_features"
    ),

    path(
        "confirm-job/<int:job_post_id>/",
        views.confirm_job_features,
        name="confirm_job_features"
    ),

    path(
        "update-outcome/<int:proposal_id>/",
        views.update_outcome,
        name="update_outcome"
    ),
]
