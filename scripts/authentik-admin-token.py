import json
import os
from datetime import timedelta

from authentik.core.models import Token, TokenIntents, User, default_token_key
from django.utils.timezone import now

action = os.environ["AUTHENTIK_TOKEN_ACTION"]

if action == "revoke":
    tokens = Token.objects.including_expired().filter(
        identifier="bootstrap-homelab-iac-authentik-config-manager"
    )
    deleted, _ = tokens.delete()
    print(f"AUTHENTIK_ADMIN_TOKEN={json.dumps({'revoked': deleted == 1})}")
elif action == "create":
    tokens = Token.objects.including_expired().filter(
        identifier="bootstrap-homelab-iac-authentik-config-manager"
    )
    tokens.delete()
    token = Token.objects.create(
        identifier="bootstrap-homelab-iac-authentik-config-manager",
        intent=TokenIntents.INTENT_API,
        user=User.objects.get(username="akadmin"),
        description="Temporary Authentik config-manager bootstrap token",
        expiring=True,
        expires=now() + timedelta(minutes=15),
    )
    print(f"AUTHENTIK_ADMIN_TOKEN={json.dumps({'token': token.key})}")
elif action == "rotate-iac":
    from django.db import transaction

    with transaction.atomic():
        service_account = User.objects.select_for_update().get(
            username="svc-homelab-iac-authentik-config-manager"
        )
        if service_account.type not in ("service_account", "internal_service_account"):
            raise ValueError("Authentik config manager is not a service account")
        if service_account.is_superuser or not service_account.is_active:
            raise ValueError("Authentik config manager must be active and nonprivileged")
        # Keep the current key valid even if encrypted delivery fails. Including
        # expired rows prevents accidentally reusing an unreconciled slot.
        primary = "svc-homelab-iac-authentik-config-manager-api-token"
        slots = (primary, primary + "-b")
        tokens = Token.objects.including_expired()
        occupied = [tokens.filter(identifier=name).first() for name in slots]
        if occupied.count(None) != 1:
            raise ValueError("Expected one managed token. Reconcile before retrying.")
        current = next(token for token in occupied if token is not None)
        if current.user != service_account or current.intent != TokenIntents.INTENT_API:
            raise ValueError("Existing token does not belong to the config manager")
        if not current.expiring or current.expires <= now() + timedelta(days=1):
            raise ValueError("No verified day of overlap. Use supervised recovery.")
        token = Token.objects.create(
            identifier=slots[occupied.index(None)],
            intent=TokenIntents.INTENT_API,
            user=service_account,
            description="Dedicated Authentik config-manager provider token",
            expiring=True,
            expires=now() + timedelta(days=90),
            key=default_token_key(),
        )
    print(f"AUTHENTIK_IAC_TOKEN={json.dumps({'token': token.key})}")
else:
    raise ValueError("AUTHENTIK_TOKEN_ACTION must be create, revoke, or rotate-iac")
