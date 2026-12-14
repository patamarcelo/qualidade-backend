from django.urls import path
from .views import ClaimJobsView,  KMLUnionView, MeView, UsageView, CreateCheckoutSessionView, StripeWebhookView, CreateBillingPortalSessionView, KMLHistoryDownloadView, KMLHistoryView, CreatePrepaidCheckoutSessionView, KMLDownloadView, ProfileOnboardingView, UnlockFreeCreditView
from .views import SendTestReactivationEmailView, KMLJobStatusView,  KMLAccountSummaryView, KMLAccountJobsView, KMLAccountJobDetailView
from .views_feedback import MergeFeedbackView
from .views_auth import RequestEmailMagicLinkView, VerifyEmailMagicLinkView
from .views import PublicKMLStatsView, CheckoutSessionView

urlpatterns = [
    path("kml-union/", KMLUnionView.as_view(), name="kml-union"),
    path("me/", MeView.as_view(), name="me"),
    path("usage/", UsageView.as_view(), name="usage"),
]


urlpatterns += [
    path("billing/checkout/", CreateCheckoutSessionView.as_view(), name="billing-checkout"),
    path("billing/checkout-session/", CheckoutSessionView.as_view(), name="billing-checkout-session"),
    path("billing/portal/", CreateBillingPortalSessionView.as_view(), name="billing-portal"),  # NEW
    path("billing/checkout-prepaid/", CreatePrepaidCheckoutSessionView.as_view(), name="billing-checkout-prepaid"),
    path("kml-download/<uuid:job_id>/", KMLDownloadView.as_view()),
    path("feedback/", MergeFeedbackView.as_view(), name="kmltools-feedback"),
    path("profile/onboarding/", ProfileOnboardingView.as_view(), name="profile-onboarding"),

    path("jobs/claim/", ClaimJobsView.as_view()),
    

    path("email/test-reactivation/", SendTestReactivationEmailView.as_view(), name="email_test_reactivation"),



    
    # Histórico
    path("kml/history/", KMLHistoryView.as_view(), name="kml-history"),
    path("kml/history/<uuid:job_id>/download/", KMLHistoryDownloadView.as_view(), name="kml-history-download"),
    
    path("kml/job-status/<uuid:job_id>/", KMLJobStatusView.as_view(), name="kml-job-status"),
]

urlpatterns += [
    path("billing/unlock-free-credit/", UnlockFreeCreditView.as_view(), name="unlock-free-credit"),
]


urlpatterns += [
    path("billing/webhook/stripe/", StripeWebhookView.as_view(), name="stripe-webhook"),
]

urlpatterns += [
    path("auth/email-link/request/", RequestEmailMagicLinkView.as_view(), name="auth-email-link-request"),
    path("auth/email-link/verify/", VerifyEmailMagicLinkView.as_view(), name="auth-email-link-verify"),
]

urlpatterns += [
    path("account/summary/", KMLAccountSummaryView.as_view(), name="kml-account-summary"),
    path("account/jobs/", KMLAccountJobsView.as_view(), name="kml-account-jobs"),
    path("account/jobs/<uuid:job_id>/", KMLAccountJobDetailView.as_view(), name="kml-account-job-detail"),
    path("public-stats/", PublicKMLStatsView.as_view(), name="public-kml-stats"),
]


# Guest purchases and first-party conversion metrics, scoped to kmltools.
from .guest_checkout import ConversionEventView, GuestCheckoutView, GuestPaymentView, GuestFileView

urlpatterns += [
    path("billing/guest-checkout/<uuid:job_id>/", GuestCheckoutView.as_view(), name="kml-guest-checkout"),
    path("billing/guest-payment/<uuid:job_id>/", GuestPaymentView.as_view(), name="kml-guest-payment"),
    path("billing/guest-file/<str:token>/", GuestFileView.as_view(), name="kml-guest-file"),
    path("conversion/<uuid:job_id>/", ConversionEventView.as_view(), name="kml-conversion"),
]
