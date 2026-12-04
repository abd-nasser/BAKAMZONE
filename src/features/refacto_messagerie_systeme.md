# Refonte de la Messagerie Support sur WebSockets — BAKAMZONE

Ce document explique de A à Z le fonctionnement du nouveau système de messagerie en temps réel entre **Clients** et **Assistants de Bloc** sur la branche `feature/refacto_messagerie_systeme_on_websocket`.

Il est rédigé pour trois publics :
1. **Un enfant de 10 ans** (pour comprendre l'idée générale sans jargon technique) ;
2. **Toi (le porteur du projet)** (pour maîtriser l'architecture et les choix métier) ;
3. **Les agents IA (Copilot, Gemini, Agy, etc.)** (pour savoir exactement quel fichier parle à quel fichier, ce que fait chaque fonction, et quelles règles de sécurité ne jamais casser).

---

## 1. L'explication pour un enfant de 10 ans 🧒💬

### Avant (le système du « Tu as du courrier ? »)
Imagine que tu attends une réponse de ton ami dans sa cabane.
Avec l'ancien système (le *polling*), toutes les **5 secondes**, tu devais crier depuis ta fenêtre :
> *« Hé ! Tu as écrit un nouveau message ?! »*

Et ton ami criait : *« Non ! »*. Cinq secondes plus tard, tu recriais la même question, encore et encore, même quand personne n'écrivait rien. Ça fatiguait tout le monde pour rien !

### Maintenant (le talkie-walkie magique / WebSocket)
Avec le nouveau système (**WebSocket**) :
1. Quand le client et l'assistant entrent dans la page de discussion, le serveur vérifie d'abord leurs badges secrets (pour être sûr qu'aucun inconnu n'écoute aux portes).
2. Ensuite, il ouvre un **tuyau direct ouvert en permanence** (un *WebSocket*) entre leur écran et le serveur BAKAMZONE.
3. Quand le client envoie un message :
   - Il dépose d'abord sa lettre dans la boîte officielle (une requête HTTP sécurisée) pour qu'elle soit **enregistrée pour toujours dans le grand cahier** (la base de données).
   - Une fois que c'est bien écrit dans le cahier, le facteur **Redis** sonne immédiatement dans le tuyau :
     - sur l'écran de la discussion (pour le client et l'assistant) ;
     - **et** sur le tableau de bord des messages de l'assistant du quartier, qui remonte la conversation tout en haut !
4. Plus besoin de demander *« Y a du nouveau ? »* toutes les 5 secondes : le message arrive tout seul dès qu'il existe !
5. Et si jamais le tuyau magique coupe parce que le réseau du téléphone passe dans un tunnel :
   - Un petit voyant prévient : *« Temps réel interrompu — reconnexion… »* ;
   - Le téléphone réessaie de rebrancher le tuyau tout seul (de moins en moins vite pour ne pas épuiser la batterie) ;
   - En attendant que le tuyau revienne, il reprend temporairement l'ancienne méthode de vérification pour ne rien rater, puis la coupe dès que le tuyau est réparé !

---

## 2. Vue d'ensemble du Workflow (Architecture Hybride HTTP + WebSocket)

BAKAMZONE utilise une architecture **hybride volontaire** :
- **Écriture (envoi d'un message)** $\rightarrow$ toujours en **HTTP `POST` (HTMX / formulaire Django)** pour garder :
  - la validation `SupportMessageForm` (longueur max 2 000 caractères, non vide),
  - la protection **CSRF** native de Django,
  - le déclenchement des notifications **Web Push (`pywebpush` / Celery)**.
- **Lecture / Réception en direct** $\rightarrow$ par **WebSocket (Django Channels + Redis)**, uniquement après la validation définitive de la transaction SQL (`transaction.on_commit`).

```mermaid
sequenceDiagram
    autonumber
    participant C as Navigateur Client (support_chat.html)
    participant A as Navigateur Assistant (support_chat.html & inbox)
    participant HTTP as Django HTTP (SupportChatView)
    participant DB as Base de données (SQL)
    participant RT as support_realtime.py (on_commit)
    participant R as Redis Channel Layer (/2)
    participant WS as Consumers Channels (ASGI)

    Note over C,WS: 1. Ouverture des pages et connexion WebSocket
    C->>WS: WS /ws/support/conversations/<conv_id>/
    WS->>DB: Vérifie session + client propriétaire + bloc actif
    WS-->>C: Connexion acceptée (sinon 4401 / 4403)

    A->>WS: WS /ws/support/blocs/<bloc_id>/inbox/
    WS->>DB: Vérifie session + AdminBloc(assistant, actif) + bloc actif
    WS-->>A: Connexion acceptée (sinon 4401 / 4403)

    Note over C,WS: 2. Envoi d'un message (HTTP POST + Diffusion post-commit)
    C->>HTTP: POST /clients/support/conversations/<conv_id>/ (CSRF + content)
    HTTP->>DB: transaction.atomic() -> SupportMessage.save() + updated_at
    HTTP->>RT: schedule_support_message_broadcast(message)
    DB-->>HTTP: COMMIT réussi
    RT->>R: group_send("support_conversation_<id>", support_message)
    RT->>R: group_send("support_inbox_bloc_<bloc_id>", inbox_update)
    HTTP-->>C: Partial HTMX (ou redirect 302) + tâche Web Push Celery

    Note over R,A: 3. Réception temps réel et déduplication
    R-->>WS: Événement support.message & support.inbox_update
    WS->>DB: Revalide les droits actuels de l'utilisateur connecté
    WS-->>C: JSON support_message (ignoré si déjà affiché via HTMX via data-message-id)
    WS-->>A: JSON support_message + JSON inbox_update (carte remontée en haut)
```

---

## 3. Inventaire des Fichiers Créés et Modifiés

### Fichiers créés
| Fichier | Rôle principal |
| :--- | :--- |
| [`src/clients_app/support_realtime.py`](../clients_app/support_realtime.py) | Cerveau de la couche temps réel : règles d'autorisation partagées, noms de groupes Channels, sérialisation JSON minimale, diffusion tolérante aux pannes Redis et programmation `transaction.on_commit`. |
| [`src/clients_app/consumers.py`](../clients_app/consumers.py) | Les deux consumers ASGI async (`SupportConversationConsumer` et `AssistantSupportInboxConsumer`) qui gèrent le cycle de vie des sockets (`connect`, `disconnect`, `receive_json` et livraison). |
| [`src/static/js/support-chat.js`](../static/js/support-chat.js) | Client JavaScript côté navigateur : reconnexion exponentielle, mise à jour du DOM sans XSS (`textContent`), déduplication par ID, tri temps réel de la boîte assistant et repli HTMX en cas de coupure. |
| [`src/features/refacto_messagerie_systeme.md`](./refacto_messagerie_systeme.md) | Ce document de référence complet. |

### Fichiers modifiés
| Fichier | Modification apportée |
| :--- | :--- |
| [`src/bakam_zone/routing.py`](../bakam_zone/routing.py) | Enregistrement des deux nouvelles routes WebSocket dans `websocket_urlpatterns`. |
| [`src/clients_app/views.py`](../clients_app/views.py) | Ajout de `support_chat_config` au contexte de `SupportChatView`, diffusion post-commit dans `SupportChatView.post()` et dans `StartBlocSupportChatView.post()` (à la création d'une conversation). |
| [`src/admins_app/views.py`](../admins_app/views.py) | Ajout de `support_inbox_config` au contexte de `AssistantSupportInboxView`. |
| [`src/templates/clients_templates/support_chat.html`](../templates/clients_templates/support_chat.html) | Ajout du badge `#support-chat-ws-status`, de l'ID `#support-chat-form`, du bloc `json_script` (`support-chat-config`) et du script `support-chat.js`. |
| [`src/templates/partials/clients/support_chat_messages.html`](../templates/partials/clients/support_chat_messages.html) | Suppression de `hx-trigger="every 5s"`, ajout de `data-message-id="{{ message.pk }}"` sur chaque message et `data-empty-state` sur le texte vide. |
| [`src/templates/admins_templates/assistant_support_inbox.html`](../templates/admins_templates/assistant_support_inbox.html) | Ajout du badge `#support-inbox-ws-status`, du bloc `json_script` (`support-inbox-config`) et du script `support-chat.js`. |
| [`src/templates/partials/admins/assistant_support_conversations.html`](../templates/partials/admins/assistant_support_conversations.html) | Suppression de `hx-trigger="every 15s"`, ajout de `data-conversation-id="{{ conversation.pk }}"`, des classes `.conversation-updated-at` / `.conversation-preview` et de `data-empty-state`. |
| [`src/clients_app/tests.py`](../clients_app/tests.py) | Ajout de la classe `SupportWebSocketRealtimeTests` (9 tests couvrant permissions, révocation, post-commit, rejets invalides, templates et panne Redis). |

---

## 4. Qui est relié à quoi ? (Cartographie des connexions)

```text
[Template HTML]
  ├── support_chat.html ──(json_script #support-chat-config)──► support-chat.js (initSupportChat)
  │     └── <form id="support-chat-form" hx-post="..."> ──► POST SupportChatView (clients_app/views.py)
  │
  └── assistant_support_inbox.html ──(json_script #support-inbox-config)──► support-chat.js (initAssistantInbox)

[Client JS : support-chat.js]
  ├── connectRealtimeSocket("/ws/support/conversations/<id>/")
  │     └── ASGI (bakam_zone/asgi.py) ─► OriginValidator ─► AuthMiddlewareStack ─► routing.py ─► SupportConversationConsumer
  │
  └── connectRealtimeSocket("/ws/support/blocs/<bloc_id>/inbox/")
        └── ASGI (bakam_zone/asgi.py) ─► OriginValidator ─► AuthMiddlewareStack ─► routing.py ─► AssistantSupportInboxConsumer

[Backend Python]
  ├── StartBlocSupportChatView.post() ──► schedule_support_inbox_broadcast() ──► on_commit ──► Redis group "support_inbox_bloc_<bloc_id>"
  └── SupportChatView.post()
        ├── 1. Sauvegarde SupportMessage + updated_at (transaction.atomic)
        ├── 2. schedule_support_message_broadcast() ──► on_commit ──► Redis :
        │        ├── group "support_conversation_<id>" ──► SupportConversationConsumer.support_message()
        │        └── group "support_inbox_bloc_<bloc_id>" ──► AssistantSupportInboxConsumer.support_inbox_update()
        └── 3. notifier_nouveau_message_support_task.delay() ──► Celery Web Push (pywebpush)
```

---

## 5. Détail technique : Quelle fonction fait quoi ?

### A. [`src/clients_app/support_realtime.py`](../clients_app/support_realtime.py)

1. **`support_conversation_group_name(conversation_id: int) -> str`**
   - Génère le nom unique du canal de groupe Channels : `f"support_conversation_{conversation_id}"`.
2. **`assistant_inbox_group_name(bloc_id: int) -> str`**
   - Génère le nom unique du canal de groupe de la boîte de réception du bloc : `f"support_inbox_bloc_{bloc_id}"`.
3. **`is_user_authorized_for_conversation(conversation_id: int, user_id: int) -> str | None`**
   - **Source de vérité unique des droits sur une conversation.**
   - Vérifie en base que `user` est actif (`is_active=True`), que la conversation existe et que `bloc.actif=True`.
   - Retourne `"client"` si `user_role == "client"` et que c'est bien le propriétaire de `conversation.client`.
   - Retourne `"assistant"` si `user_role == "bloc_admin"` et qu'il existe un profil `AdminBloc(user_id=user_id, bloc_id=conversation.bloc_id, poste="assistant", actif=True)`.
   - Sinon retourne `None`.
4. **`is_user_authorized_for_assistant_inbox(bloc_id: int, user_id: int) -> bool`**
   - Vérifie que `user` est actif avec `role="bloc_admin"` et possède un `AdminBloc` actif avec `poste="assistant"`, `bloc_id=bloc_id` et `bloc__actif=True`.
5. **`serialize_support_message(message: SupportMessage) -> dict`**
   - Prépare le payload JSON minimal d'un message (`type="support_message"`, `id`, `conversation_id`, `sender_id`, `sender_name`, `content`, `created_at`, `created_at_display`).
6. **`serialize_inbox_conversation(conversation: SupportConversation, last_message: SupportMessage | None = None) -> dict`**
   - Prépare le payload JSON minimal pour la boîte de réception assistant (`type="inbox_update"`, `conversation_id`, `client_name`, `updated_at`, `updated_at_display`, `last_message_id`, `last_message_preview` tronqué à 120 caractères via `Truncator`, `chat_url`).
7. **`_group_send_safe(group_name: str, payload: dict, context_label: str) -> None`**
   - Récupère `get_channel_layer()` et appelle `async_to_sync(channel_layer.group_send)(...)` dans un bloc `try/except Exception`.
   - **Pourquoi ?** Si Redis est coupé ou mal configuré lors d'un `POST`, l'erreur est journalisée (`logger.warning`), mais le message reste enregistré en base et l'utilisateur ne reçoit pas une erreur `500`.
8. **`broadcast_support_message(message: SupportMessage) -> None`**
   - Envoie l'événement `type="support.message"` au groupe de la conversation **et** l'événement `type="support.inbox_update"` au groupe inbox du bloc.
9. **`broadcast_support_inbox_conversation(conversation: SupportConversation) -> None`**
   - Envoie `type="support.inbox_update"` (avec aperçu vide) lorsqu'une nouvelle conversation vient d'être créée.
10. **`schedule_support_message_broadcast(message: SupportMessage) -> None` & `schedule_support_inbox_broadcast(conversation: SupportConversation) -> None`**
    - Enregistrent les diffusions dans `transaction.on_commit(...)` pour garantir qu'aucun événement WebSocket n'est émis si la transaction SQL est annulée (*rollback*).

---

### B. [`src/clients_app/consumers.py`](../clients_app/consumers.py)

1. **`SupportConversationConsumer(AsyncJsonWebsocketConsumer)`**
   - `connect()` : extrait `conversation_id` depuis `self.scope["url_route"]["kwargs"]`. Ferme avec `4401` si l'utilisateur n'est pas authentifié ou est inactif ; ferme avec `4403` si `_get_access_role()` retourne `None`. Sinon rejoint `support_conversation_<id>` et accepte la connexion.
   - `disconnect(close_code)` : quitte le groupe proprement (`group_discard`).
   - `receive_json(content, **kwargs)` : répond `{"type": "pong"}` à `{"type": "ping"}`, et ferme avec `4403` pour toute autre donnée (les clients ne peuvent pas injecter de messages directement par WebSocket).
   - `support_message(event)` : appelée par Channels lors d'un `group_send` avec `"type": "support.message"`. **Revérifie `_get_access_role()`** avant d'appeler `send_json(event["data"])` : si l'assistant a été désactivé en cours de route, le socket se ferme (`4403`) sans rien livrer.
   - `_get_access_role(conversation_id, user_id)` : décoré avec `@database_sync_to_async`, délègue à `is_user_authorized_for_conversation`.

2. **`AssistantSupportInboxConsumer(AsyncJsonWebsocketConsumer)`**
   - `connect()` : extrait `bloc_id`. Ferme avec `4401` si non authentifié/inactif, `4403` si `_is_authorized_assistant()` retourne `False`. Sinon rejoint `support_inbox_bloc_<bloc_id>` et accepte.
   - `disconnect(close_code)` : quitte le groupe (`group_discard`).
   - `receive_json(content, **kwargs)` : gère `ping` $\rightarrow$ `pong`, ferme avec `4403` sur tout autre message.
   - `support_inbox_update(event)` : appelée sur `"type": "support.inbox_update"`. Revérifie `_is_authorized_assistant()` puis appelle `send_json(event["data"])`.
   - `_is_authorized_assistant(bloc_id, user_id)` : `@database_sync_to_async`, délègue à `is_user_authorized_for_assistant_inbox`.

---

### C. Vues Django modifiées

1. **`StartBlocSupportChatView.post()`** ([`src/clients_app/views.py`](../clients_app/views.py))
   - Encapsule `SupportConversation.objects.get_or_create(client=client, bloc=bloc)` dans `transaction.atomic()`.
   - Si `created` est `True`, appelle `schedule_support_inbox_broadcast(conversation)` pour que l'assistant voie la nouvelle conversation apparaître sans recharger sa boîte de réception.
2. **`SupportChatView`** ([`src/clients_app/views.py`](../clients_app/views.py))
   - `get_context_data()` : ajoute `support_chat_config` (`ws_path`, `current_user_id`, `conversation_id`, `refresh_url`).
   - `post()` : sauvegarde `SupportMessage` et met à jour `conversation.updated_at` dans `transaction.atomic()`, puis appelle `schedule_support_message_broadcast(message)`. Déclenche ensuite `notifier_nouveau_message_support_task.delay(message.pk)` (protégé contre `CeleryOperationalError`).
3. **`AssistantSupportInboxView.get_context_data()`** ([`src/admins_app/views.py`](../admins_app/views.py))
   - Ajoute `support_inbox_config` (`ws_path`, `bloc_id`, `refresh_url`).

---

### D. [`src/static/js/support-chat.js`](../static/js/support-chat.js)

1. **`connectRealtimeSocket(options)`** *(helper partagé)*
   - Construit l'URL `ws://` ou `wss://` selon `window.location.protocol`.
   - Reconnexion automatique avec délai croissant (**2 s $\rightarrow$ 4 s $\rightarrow$ 8 s $\rightarrow$ ... plafonné à 30 s**).
   - Arrêt définitif des tentatives si le serveur ferme avec `4401` ou `4403` (évite les boucles infinies quand l'accès est révoqué).
   - **Repli intelligent** : démarre un timer HTMX (`onFallbackPoll`) *uniquement* quand la connexion WebSocket tombe, l'arrête dès que `open` revient, et effectue une resynchronisation unique après reconnexion pour récupérer d'éventuels messages manqués pendant la coupure.
2. **`updateStatusBadge(element, status, label)`**
   - Met à jour le texte et l'attribut `data-ws-status` (`connecting`, `connected`, `reconnecting`, `forbidden`) des badges `#support-chat-ws-status` et `#support-inbox-ws-status`.
3. **`isSafeLocalPath(url)`**
   - Vérifie qu'une URL commence par `/` et non par `//` avant de l'utiliser dans `htmx.ajax` ou `href`.
4. **`initSupportChat()`**
   - Lit `#support-chat-config` (`json_script`).
   - `appendMessage(data)` : vérifie `conversation_id` et `id`, ignore si `[data-message-id="<id>"]` existe déjà (**déduplication HTMX + WebSocket**), supprime `[data-empty-state]`, construit le DOM avec `document.createElement` + `.textContent` (**protection XSS**), puis scrolle en bas.
   - Vide automatiquement le `<textarea name="content">` après un envoi HTMX réussi (`htmx:afterRequest`).
   - Scrolle automatiquement en bas après tout swap HTMX (`htmx:afterSwap`).
5. **`initAssistantInbox()`**
   - Lit `#support-inbox-config` (`json_script`).
   - `handleInboxUpdate(data)` : supprime `[data-empty-state]`, met à jour `.conversation-updated-at` et `.conversation-preview` si l'article `[data-conversation-id="<id>"]` existe déjà, ou en crée un nouveau avec `createConversationArticle(data)`, puis le place en tête de liste (`container.prepend(article)`).

---

## 6. Guide & Règles d'Or pour les Agents IA (Copilot, Gemini, Agy) 🤖

Si tu dois modifier ou étendre ce système :

1. **Ne déplace jamais la création des messages dans le consumer WebSocket sans raison impérative** :
   - Garder `POST SupportChatView` comme point d'écriture garantit la protection CSRF, la validation `SupportMessageForm`, la mise à jour de `updated_at`, le déclenchement Celery Web Push et l'atomicité SQL.
2. **Ne jamais utiliser `innerHTML` dans `support-chat.js`** :
   - Les messages (`content`), noms (`sender_name`, `client_name`) et aperçus (`last_message_preview`) viennent d'utilisateurs : utilise toujours `.textContent`.
3. **Conserver `transaction.on_commit()`** :
   - Ne jamais appeler `broadcast_support_message` directement avant la sortie de `transaction.atomic()`.
   - *Astuce pour les tests* : dans un `TestCase` classique (qui encapsule le test dans une transaction non commitée), les callbacks `on_commit` ne s'exécutent qu'avec `self.captureOnCommitCallbacks(execute=True)` ou en utilisant `TransactionTestCase` (comme dans `SupportWebSocketRealtimeTests`).
4. **Ne jamais retirer la revalidation des droits à la livraison** :
   - `SupportConversationConsumer.support_message` et `AssistantSupportInboxConsumer.support_inbox_update` doivent toujours re-vérifier la base avant `send_json`, car un profil `AdminBloc` peut être désactivé (`actif=False`) pendant qu'un onglet reste ouvert.
5. **Déduplication obligatoire** :
   - Chaque `<article>` rendu côté serveur dans `support_chat_messages.html` doit conserver `data-message-id="{{ message.pk }}"`, et chaque carte dans `assistant_support_conversations.html` doit conserver `data-conversation-id="{{ conversation.pk }}"`.
6. **Dépendances d'exécution en réel (hors tests unitaires)** :
   - Les tests unitaires utilisent `InMemoryChannelLayer`. En exécution réelle, démarrer **Redis / Memurai** (base `/2` configurée par `CHANNEL_REDIS_URL`) et servir Django via **Daphne** (ASGI), pas `WSGI` seul.
   - Si le site tourne derrière Nginx en production, configurer `proxy_set_header Upgrade` / `Connection "upgrade"`, `WSS`, et ajouter le domaine réel dans `WEBSOCKET_ALLOWED_ORIGINS` (`src/bakam_zone/settings.py`).

### Commandes de vérification rapide
```powershell
# Vérification syntaxique JS
node --check src/static/js/support-chat.js

# Vérifications Django
.\bakam_env_std\Scripts\python.exe src\manage.py check
.\bakam_env_std\Scripts\python.exe src\manage.py makemigrations --check --dry-run --noinput

# Tests messagerie, WebSockets et ASGI
.\bakam_env_std\Scripts\python.exe src\manage.py test clients_app.tests.ClientBlocDetailAndSupportChatTests clients_app.tests.SupportWebSocketRealtimeTests admins_app.tests.AssistantOperationnelDashboardTests home_app.tests.HomeBlockLinksTests bakam_zone.tests
```