"""Schema revisions at which ownership is enforced. New additive migrations are appended here
so readiness checks keep accepting newer, compatible schemas."""
OWNERSHIP_ENFORCED = ('0006_require_ownership', '0007_developer_quotas', '0008_account_integrations')
# Email verification, notifications-on-registration and GitHub connections need these tables.
ACCOUNT_FEATURES = ('0008_account_integrations',)
