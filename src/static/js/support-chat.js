(() => {
    /**
     * Gère une connexion WebSocket avec reconnexion exponentielle et repli HTMX
     * uniquement lorsque le canal temps réel est indisponible.
     */
    function connectRealtimeSocket({
        wsPath,
        onOpen,
        onMessage,
        onStatusChange,
        onFallbackPoll,
        fallbackIntervalMs,
    }) {
        const state = {
            socket: null,
            retryDelayMs: 2000,
            retryTimer: null,
            fallbackTimer: null,
            hasConnectedOnce: false,
            stoppedByAuth: false,
        };

        function stopFallbackPolling() {
            if (state.fallbackTimer !== null) {
                window.clearInterval(state.fallbackTimer);
                state.fallbackTimer = null;
            }
        }

        function startFallbackPolling() {
            if (
                state.fallbackTimer !== null
                || typeof onFallbackPoll !== "function"
                || !fallbackIntervalMs
            ) {
                return;
            }
            state.fallbackTimer = window.setInterval(() => {
                if (document.documentElement.isConnected && !state.stoppedByAuth) {
                    onFallbackPoll();
                }
            }, fallbackIntervalMs);
        }

        function scheduleReconnect() {
            if (
                state.retryTimer !== null
                || state.stoppedByAuth
                || !document.documentElement.isConnected
            ) {
                return;
            }
            const delay = state.retryDelayMs;
            state.retryDelayMs = Math.min(state.retryDelayMs * 2, 30000);
            state.retryTimer = window.setTimeout(() => {
                state.retryTimer = null;
                openSocket();
            }, delay);
        }

        function openSocket() {
            if (state.stoppedByAuth) {
                return;
            }
            onStatusChange("connecting", "Connexion temps réel…");

            const url = new URL(wsPath, window.location.href);
            url.protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
            const socket = new WebSocket(url);
            state.socket = socket;

            socket.addEventListener("open", () => {
                const wasReconnect = state.hasConnectedOnce;
                state.hasConnectedOnce = true;
                state.retryDelayMs = 2000;
                stopFallbackPolling();
                onStatusChange("connected", "Temps réel connecté");
                if (wasReconnect && typeof onFallbackPoll === "function") {
                    // Resynchronise une fois après coupure pour récupérer les messages manqués.
                    onFallbackPoll();
                }
                if (typeof onOpen === "function") {
                    onOpen(socket);
                }
            });

            socket.addEventListener("message", (event) => {
                try {
                    const data = JSON.parse(event.data);
                    onMessage(data);
                } catch (error) {
                    console.warn("Événement WebSocket support illisible.", error);
                }
            });

            socket.addEventListener("close", (event) => {
                if (event.code === 4401 || event.code === 4403) {
                    state.stoppedByAuth = true;
                    stopFallbackPolling();
                    onStatusChange("forbidden", "Accès temps réel fermé");
                    return;
                }
                onStatusChange("reconnecting", "Temps réel interrompu — reconnexion…");
                startFallbackPolling();
                scheduleReconnect();
            });

            socket.addEventListener("error", () => {
                socket.close();
            });
        }

        openSocket();
        return state;
    }

    function updateStatusBadge(element, status, label) {
        if (!element) {
            return;
        }
        element.textContent = label;
        element.dataset.wsStatus = status;
    }

    function isSafeLocalPath(url) {
        return typeof url === "string" && url.startsWith("/") && !url.startsWith("//");
    }

    function initSupportChat() {
        const configElement = document.getElementById("support-chat-config");
        if (!configElement) {
            return;
        }

        const config = JSON.parse(configElement.textContent);
        const statusElement = document.getElementById("support-chat-ws-status");
        const form = document.getElementById("support-chat-form");

        function getMessagesContainer() {
            return document.getElementById("support-chat-messages");
        }

        function scrollToBottom() {
            const container = getMessagesContainer();
            if (container) {
                container.scrollTop = container.scrollHeight;
            }
        }

        function appendMessage(data) {
            if (
                !data
                || data.type !== "support_message"
                || Number(data.conversation_id) !== Number(config.conversation_id)
                || !Number.isFinite(Number(data.id))
                || typeof data.content !== "string"
            ) {
                return;
            }

            const container = getMessagesContainer();
            if (!container) {
                return;
            }

            const messageId = String(Number(data.id));
            if (container.querySelector(`[data-message-id="${messageId}"]`)) {
                return;
            }

            const emptyState = container.querySelector("[data-empty-state]");
            if (emptyState) {
                emptyState.remove();
            }

            const isOwn = Number(data.sender_id) === Number(config.current_user_id);

            const article = document.createElement("article");
            article.className = `flex ${isOwn ? "justify-end" : "justify-start"}`;
            article.dataset.messageId = messageId;

            const bubble = document.createElement("div");
            bubble.className = `max-w-[85%] rounded-2xl px-4 py-3 ${
                isOwn ? "bg-[#059669] text-white" : "bg-base-200 text-base-content"
            }`;

            const meta = document.createElement("p");
            meta.className = "mb-1 text-xs font-semibold opacity-75";
            const author = isOwn ? "Vous" : (data.sender_name || "Support");
            meta.textContent = data.created_at_display
                ? `${author} · ${data.created_at_display}`
                : author;

            const body = document.createElement("p");
            body.className = "whitespace-pre-wrap break-words";
            body.textContent = data.content;

            bubble.appendChild(meta);
            bubble.appendChild(body);
            article.appendChild(bubble);
            container.appendChild(article);
            scrollToBottom();
        }

        function refreshMessagesViaHtmx() {
            if (window.htmx && isSafeLocalPath(config.refresh_url) && getMessagesContainer()) {
                window.htmx.ajax("GET", config.refresh_url, {
                    target: "#support-chat-messages",
                    swap: "outerHTML",
                });
            }
        }

        if (form) {
            form.addEventListener("htmx:afterRequest", (event) => {
                if (event.detail && event.detail.successful) {
                    const textarea = form.querySelector("textarea[name='content']");
                    if (textarea) {
                        textarea.value = "";
                        textarea.focus();
                    }
                }
            });
        }

        document.body.addEventListener("htmx:afterSwap", (event) => {
            if (event.target && event.target.id === "support-chat-messages") {
                scrollToBottom();
            }
        });

        scrollToBottom();

        connectRealtimeSocket({
            wsPath: config.ws_path,
            onMessage: appendMessage,
            onStatusChange: (status, label) => updateStatusBadge(statusElement, status, label),
            onFallbackPoll: refreshMessagesViaHtmx,
            fallbackIntervalMs: 10000,
        });
    }

    function initAssistantInbox() {
        const configElement = document.getElementById("support-inbox-config");
        if (!configElement) {
            return;
        }

        const config = JSON.parse(configElement.textContent);
        const statusElement = document.getElementById("support-inbox-ws-status");

        function getInboxContainer() {
            return document.getElementById("assistant-support-conversations");
        }

        function createConversationArticle(data) {
            const article = document.createElement("article");
            article.className = (
                "flex flex-col gap-4 rounded-2xl border border-base-300 bg-base-100 "
                + "p-5 shadow-sm sm:flex-row sm:items-center sm:justify-between"
            );
            article.dataset.conversationId = String(Number(data.conversation_id));

            const info = document.createElement("div");

            const title = document.createElement("h2");
            title.className = "font-bold";
            title.textContent = data.client_name || "Client";

            const updatedAt = document.createElement("p");
            updatedAt.className = "conversation-updated-at text-sm text-base-content/60";
            updatedAt.textContent = `Dernière activité : ${data.updated_at_display || ""}`;

            info.appendChild(title);
            info.appendChild(updatedAt);

            if (data.last_message_preview) {
                const preview = document.createElement("p");
                preview.className = "conversation-preview mt-2 text-sm text-base-content/70";
                preview.textContent = data.last_message_preview;
                info.appendChild(preview);
            }

            const link = document.createElement("a");
            link.href = isSafeLocalPath(data.chat_url) ? data.chat_url : "#";
            link.className = "btn rounded-xl bg-[#059669] text-white hover:bg-[#047857]";
            link.textContent = "Ouvrir la conversation";

            article.appendChild(info);
            article.appendChild(link);
            return article;
        }

        function handleInboxUpdate(data) {
            if (
                !data
                || data.type !== "inbox_update"
                || !Number.isFinite(Number(data.conversation_id))
            ) {
                return;
            }

            const container = getInboxContainer();
            if (!container) {
                return;
            }

            const emptyState = container.querySelector("[data-empty-state]");
            if (emptyState) {
                emptyState.remove();
            }

            const convId = String(Number(data.conversation_id));
            let article = container.querySelector(`[data-conversation-id="${convId}"]`);
            if (!article) {
                article = createConversationArticle(data);
                container.prepend(article);
                return;
            }

            const updatedAt = article.querySelector(".conversation-updated-at");
            if (updatedAt) {
                updatedAt.textContent = `Dernière activité : ${data.updated_at_display || ""}`;
            }

            if (data.last_message_preview) {
                let preview = article.querySelector(".conversation-preview");
                if (!preview) {
                    preview = document.createElement("p");
                    preview.className = "conversation-preview mt-2 text-sm text-base-content/70";
                    const infoContainer = updatedAt ? updatedAt.parentElement : article.firstElementChild;
                    if (infoContainer) {
                        infoContainer.appendChild(preview);
                    }
                }
                preview.textContent = data.last_message_preview;
            }

            container.prepend(article);
        }

        function refreshInboxViaHtmx() {
            if (window.htmx && isSafeLocalPath(config.refresh_url) && getInboxContainer()) {
                window.htmx.ajax("GET", config.refresh_url, {
                    target: "#assistant-support-conversations",
                    swap: "outerHTML",
                });
            }
        }

        connectRealtimeSocket({
            wsPath: config.ws_path,
            onMessage: handleInboxUpdate,
            onStatusChange: (status, label) => updateStatusBadge(statusElement, status, label),
            onFallbackPoll: refreshInboxViaHtmx,
            fallbackIntervalMs: 15000,
        });
    }

    initSupportChat();
    initAssistantInbox();
})();
