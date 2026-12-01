# Architecture et Workflow AWS S3 — Branche `features/configuration_AWS`

Ce document décrit l'architecture de stockage cloud mise en place pour **BAKAMZONE**, la séparation entre les médias publics et les documents sensibles, ainsi que le flux de sécurisation via Django et AWS.

---

## 1. Vue d'ensemble de l'architecture

Pour garantir à la fois la performance d'affichage des médias publics et la confidentialité stricte des données personnelles (PII) des livreurs, le stockage est divisé en deux buckets Amazon S3 distincts dans la région **`eu-north-1`** (Europe - Stockholm) :

1. **`bakam-s3-static-1` (Stockage Public)** : Héberge les fichiers statiques (`static/`) et les médias publics (`media/` : photos d'articles, logos d'entreprises, avatars publics).
2. **`bakam-s3-private-1` (Stockage Privé)** : Héberge exclusivement les documents sensibles des livreurs (photos CNI recto/verso et selfies de vérification).

---

## 2. Configuration des Buckets AWS S3 & IAM

### Bucket Public (`bakam-s3-static-1`)
* **Accès public :** Autorisé en lecture seule (`s3:GetObject`) via une *Bucket Policy* pour permettre le chargement direct des ressources front-end et médias publics.
* **Utilisation :** Assets statiques collectés (`collectstatic`) et images publiques du catalogue.

### Bucket Privé (`bakam-s3-private-1`)
* **Accès public :** **Totalement bloqué** (*Block all public access* activé sur les 4 paramètres). Aucune *Bucket Policy* publique n'est appliquée.
* **Chiffrement :** Chiffrement côté serveur par défaut (SSE-S3).
* **Permissions IAM :** L'utilisateur ou rôle IAM utilisé par l'application Django dispose uniquement des droits nécessaires (`s3:ListBucket`, `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject`) restreints aux ARN de `bakam-s3-static-1` et `bakam-s3-private-1`.

---

## 3. Configuration Django (`settings.py`)

Dans `settings.py`, le dictionnaire `STORAGES` orchestre les différents backends de stockage via `django-storages` (`S3Boto3Storage`) :

* **`default` / `staticfiles`** : Pointent vers `bakam-s3-static-1` sans signature d'URL (`querystring_auth: False`) pour des liens publics propres et cachables.
* **`private`** : Pointe vers `AWS_PRIVATE_STORAGE_BUCKET_NAME` (`bakam-s3-private-1`) avec les paramètres de sécurité suivants :
  * `querystring_auth: True` : Génère des URLs signées cryptographiquement.
  * `default_acl: None` : Respecte la désactivation des ACLs sur le bucket S3 moderne.
  * `file_overwrite: False` : Évite l'écrasement accidentel de fichiers portant le même nom.

---

## 4. Workflow des Documents Sensibles (`Livreur`)

### Modèle de données (`livreurs_app/models.py`)
Les champs sensibles du modèle `Livreur` (`photo_cni_recto`, `photo_cni_verso`, `selfie`) utilisent une fonction callable définie au niveau du module (`get_private_storage()`) qui retourne `storages["private"]`.
* Cela assure la compatibilité avec le système de migrations Django (`makemigrations` / `migrate`).
* Les fichiers téléversés sont enregistrés directement dans `bakam-s3-private-1` sous `livreurs/cni/%Y/%m/` et `livreurs/selfies/%Y/%m/`.

### Flux d'accès sécurisé (Vue protégée & URL pré-signée)
Aucun lien S3 direct n'est exposé dans les templates HTML pour les documents d'identité. Le workflow de consultation suit les étapes suivantes :

1. **Requête utilisateur :** L'utilisateur clique sur un lien interne Django (`/livreurs/<id>/documents/<doc_type>/`).
2. **Authentification :** Le décorateur `@login_required` vérifie que l'utilisateur est connecté.
3. **Contrôle d'autorisation :** La vue `livreur_document_view` vérifie que `request.user` est soit le **propriétaire du profil livreur**, soit un **administrateur (`is_staff`)**. Dans le cas contraire, une erreur `403 Forbidden` (`PermissionDenied`) est levée.
4. **Génération d'URL temporaire :** Si l'accès est autorisé, `boto3` génère une URL pré-signée (`generate_presigned_url`) avec une durée de validité très courte (**`ExpiresIn=60` secondes**).
5. **Redirection :** Django renvoie une `HttpResponseRedirect` vers cette URL éphémère, permettant au navigateur d'afficher le document directement depuis S3 sans jamais exposer le bucket publiquement.

---

## 5. Évolutions prévues : CDN et WAF (Phase de mise en production)

Une fois l'application déployée sur un nom de domaine en HTTPS, l'architecture est prête pour l'ajout de deux couches supplémentaires :

* **CDN (Amazon CloudFront ou Cloudflare) :**
  * À placer **uniquement devant `bakam-s3-static-1`** (et les routes publiques) pour mettre en cache les CSS, JS et images de produits sur des nœuds Edge proches des utilisateurs.
  * **Exclusion stricte :** Le bucket `bakam-s3-private-1` et les URLs pré-signées ne doivent jamais être mis en cache sur un CDN public.
* **WAF (Web Application Firewall) :**
  * À activer en amont du point d'entrée public (CDN / Reverse Proxy) lors de la mise en ligne pour filtrer les attaques courantes (OWASP : injections SQL, XSS), bloquer les bots abusifs et appliquer du *rate limiting* sur les pages sensibles (connexion, inscription, administration).