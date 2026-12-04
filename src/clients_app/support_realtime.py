import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.text import Truncator

from admins_app.models import AdminBloc
from clients_app.models import SupportConversation, SupportMessage


logger = logging.getLogger(__name__)


def support_conversation_group_name(conversation_id: int) -> str:
    """Retourne le nom du groupe Channels privé pour une conversation de support."""
    return f"support_conversation_{conversation_id}"


def assistant_inbox_group_name(bloc_id: int) -> str:
    """Retourne le nom du groupe Channels privé pour la boîte de réception d'un bloc."""
    return f"support_inbox_bloc_{bloc_id}"


def is_user_authorized_for_conversation(conversation_id: int, user_id: int) -> str | None:
    """Retourne le rôle autorisé ('client' ou 'assistant') sur la conversation, sinon None."""
    user_role = (
        get_user_model()
        .objects.filter(pk=user_id, is_active=True)
        .values_list("role", flat=True)
        .first()
    )
    if user_role is None:
        return None

    conversation = (
        SupportConversation.objects.select_related("client")
        .filter(pk=conversation_id, bloc__actif=True)
        .first()
    )
    if conversation is None:
        return None

    if user_role == "client" and conversation.client.user_id == user_id:
        return "client"

    if user_role == "bloc_admin" and AdminBloc.objects.filter(
        user_id=user_id,
        bloc_id=conversation.bloc_id,
        poste="assistant",
        actif=True,
    ).exists():
        return "assistant"

    return None


def is_user_authorized_for_assistant_inbox(bloc_id: int, user_id: int) -> bool:
    """Vérifie que l'utilisateur est un assistant opérationnel actif rattaché à ce bloc."""
    user_is_bloc_admin = (
        get_user_model()
        .objects.filter(pk=user_id, is_active=True, role="bloc_admin")
        .exists()
    )
    if not user_is_bloc_admin:
        return False

    return AdminBloc.objects.filter(
        user_id=user_id,
        bloc_id=bloc_id,
        poste="assistant",
        actif=True,
        bloc__actif=True,
    ).exists()


def serialize_support_message(message: SupportMessage) -> dict:
    """Sérialise les champs minimaux d'un message de support pour diffusion WebSocket."""
    sender_name = message.sender.get_full_name() or message.sender.telephone
    return {
        "type": "support_message",
        "id": message.pk,
        "conversation_id": message.conversation_id,
        "sender_id": message.sender_id,
        "sender_name": sender_name,
        "content": message.content,
        "created_at": message.created_at.isoformat(),
        "created_at_display": timezone.localtime(message.created_at).strftime("%d/%m/%Y %H:%M"),
    }


def serialize_inbox_conversation(
    conversation: SupportConversation,
    last_message: SupportMessage | None = None,
) -> dict:
    """Sérialise les données minimales nécessaires à la mise à jour de la boîte de réception."""
    client_user = conversation.client.user
    client_name = client_user.get_full_name() or client_user.telephone
    return {
        "type": "inbox_update",
        "conversation_id": conversation.pk,
        "client_name": client_name,
        "updated_at": conversation.updated_at.isoformat(),
        "updated_at_display": timezone.localtime(conversation.updated_at).strftime("%d/%m/%Y %H:%M"),
        "last_message_id": last_message.pk if last_message is not None else None,
        "last_message_preview": (
            Truncator(last_message.content).chars(120)
            if last_message is not None
            else ""
        ),
        "chat_url": reverse("clients_app:chat-assistant", args=[conversation.pk]),
    }


def _group_send_safe(group_name: str, payload: dict, context_label: str) -> None:
    """Diffuse un événement sur le channel layer sans faire échouer la requête HTTP si Redis tombe."""
    try:
        channel_layer = get_channel_layer()
        if channel_layer is None:
            return
        async_to_sync(channel_layer.group_send)(group_name, payload)
    except Exception:
        logger.warning(
            "Impossible de diffuser %s sur le groupe WebSocket %s.",
            context_label,
            group_name,
            exc_info=True,
        )


def broadcast_support_message(message: SupportMessage) -> None:
    """Diffuse un nouveau message vers le fil de conversation et la boîte assistant du bloc."""
    _group_send_safe(
        support_conversation_group_name(message.conversation_id),
        {
            "type": "support.message",
            "data": serialize_support_message(message),
        },
        f"le message support #{message.pk}",
    )
    _group_send_safe(
        assistant_inbox_group_name(message.conversation.bloc_id),
        {
            "type": "support.inbox_update",
            "data": serialize_inbox_conversation(message.conversation, last_message=message),
        },
        f"la mise à jour inbox pour la conversation #{message.conversation_id}",
    )


def broadcast_support_inbox_conversation(conversation: SupportConversation) -> None:
    """Notifie la boîte de réception du bloc lorsqu'une nouvelle conversation est créée."""
    _group_send_safe(
        assistant_inbox_group_name(conversation.bloc_id),
        {
            "type": "support.inbox_update",
            "data": serialize_inbox_conversation(conversation, last_message=None),
        },
        f"la création de la conversation #{conversation.pk}",
    )


def schedule_support_message_broadcast(message: SupportMessage) -> None:
    """Programme la diffusion WebSocket uniquement après validation de la transaction SQL."""
    transaction.on_commit(lambda: broadcast_support_message(message))


def schedule_support_inbox_broadcast(conversation: SupportConversation) -> None:
    """Programme la notification d'inbox assistant uniquement après commit SQL."""
    transaction.on_commit(lambda: broadcast_support_inbox_conversation(conversation))
