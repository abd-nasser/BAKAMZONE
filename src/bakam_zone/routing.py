# URLPattern décrit le type des routes ; path associe le chemin au consumer Channels.
from django.urls import URLPattern, path

# Consumers qui vérifient les droits et gèrent les WebSockets temps réel.
from clients_app.consumers import (
    AssistantSupportInboxConsumer,
    SupportConversationConsumer,
)
from demande_livraison_app.consumers import SuiviLivraisonConsumer


# Routes consommées par le URLRouter de l'application ASGI.
websocket_urlpatterns: list[URLPattern] = [
    path(
        # L'identifiant de la demande est extrait du chemin puis transmis au consumer.
        "ws/livraisons/<int:demande_id>/suivi/",
        SuiviLivraisonConsumer.as_asgi(),
        name="suivi_livraison",
    ),
    path(
        "ws/support/conversations/<int:conversation_id>/",
        SupportConversationConsumer.as_asgi(),
        name="support_conversation",
    ),
    path(
        "ws/support/blocs/<int:bloc_id>/inbox/",
        AssistantSupportInboxConsumer.as_asgi(),
        name="support_assistant_inbox",
    ),
]
