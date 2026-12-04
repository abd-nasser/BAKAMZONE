from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from clients_app.support_realtime import (
    assistant_inbox_group_name,
    is_user_authorized_for_assistant_inbox,
    is_user_authorized_for_conversation,
    support_conversation_group_name,
)


class SupportConversationConsumer(AsyncJsonWebsocketConsumer):
    """Diffuse en temps réel les messages d'une conversation client-assistant autorisée."""

    async def connect(self):
        """Authentifie l'utilisateur et contrôle son droit d'accès avant l'abonnement au groupe."""
        self.conversation_id = self.scope["url_route"]["kwargs"]["conversation_id"]
        user = self.scope.get("user")

        if user is None or not user.is_authenticated or not user.is_active:
            await self.close(code=4401)
            return

        if await self._get_access_role(self.conversation_id, user.pk) is None:
            await self.close(code=4403)
            return

        self.group_name = support_conversation_group_name(self.conversation_id)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        """Désabonne le socket du groupe de conversation à la fermeture."""
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(
                self.group_name,
                self.channel_name,
            )

    async def receive_json(self, content, **kwargs):
        """Garde les envois via POST HTTP/CSRF ; n'accepte que le keepalive ping sur le socket."""
        if isinstance(content, dict) and content == {"type": "ping"}:
            await self.send_json({"type": "pong"})
            return
        await self.close(code=4403)

    async def support_message(self, event):
        """Transmet un nouveau message après revalidation des droits actuels de l'utilisateur."""
        user = self.scope["user"]
        if await self._get_access_role(self.conversation_id, user.pk) is None:
            await self.close(code=4403)
            return

        await self.send_json(event["data"])

    @database_sync_to_async
    def _get_access_role(self, conversation_id, user_id):
        return is_user_authorized_for_conversation(conversation_id, user_id)


class AssistantSupportInboxConsumer(AsyncJsonWebsocketConsumer):
    """Diffuse les mises à jour de la boîte de réception vers l'assistant actif du bloc."""

    async def connect(self):
        """Vérifie que l'utilisateur est un assistant actif du bloc ciblé."""
        self.bloc_id = self.scope["url_route"]["kwargs"]["bloc_id"]
        user = self.scope.get("user")

        if user is None or not user.is_authenticated or not user.is_active:
            await self.close(code=4401)
            return

        if not await self._is_authorized_assistant(self.bloc_id, user.pk):
            await self.close(code=4403)
            return

        self.group_name = assistant_inbox_group_name(self.bloc_id)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        """Retire le socket du groupe d'inbox à la déconnexion."""
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(
                self.group_name,
                self.channel_name,
            )

    async def receive_json(self, content, **kwargs):
        """N'autorise que les pings de maintien ; refuse toute mutation via WebSocket."""
        if isinstance(content, dict) and content == {"type": "ping"}:
            await self.send_json({"type": "pong"})
            return
        await self.close(code=4403)

    async def support_inbox_update(self, event):
        """Transmet l'aperçu mis à jour après avoir revérifié le statut d'assistant actif."""
        user = self.scope["user"]
        if not await self._is_authorized_assistant(self.bloc_id, user.pk):
            await self.close(code=4403)
            return

        await self.send_json(event["data"])

    @database_sync_to_async
    def _is_authorized_assistant(self, bloc_id, user_id):
        return is_user_authorized_for_assistant_inbox(bloc_id, user_id)
