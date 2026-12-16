# Projets clients : front, back et services annexes

**Pour :** les devs (backend, CLI, deploy-agent, interface).
**Statut :** proposition du 16/12/2026, à valider ensemble. Rien n'est codé.

Cette page remplace la version du 12/12. Le format YAML et les commandes
ci-dessous sont des propositions.

## En bref

- **Front et back** gardent le deploy-agent, pour les previews rapides. Chacun a
  son pod.
- **Les services annexes** (BDD, auth, recherche…) sont des **images choisies par
  l'utilisateur**, un pod chacun, sans agent. Devver ne préconfigure rien, mais
  la doc fournit des [templates à copier](#templates-à-copier).
- **Les env et les liens** sont définis une fois et suivent toutes les versions du
  code. Les secrets vivent dans Vault.
- **Le réseau est fermé par défaut.** Un lien ou `public` ouvre un flux.

```
p-<id>   [quota S / M / L, réseau fermé par défaut]
├─ deploy-agent   pod git : reçoit les push
├─ agent-web      front, une preview par déploiement
├─ agent-api      back, une preview par déploiement
├─ db             image de l'utilisateur
└─ auth, …        image de l'utilisateur
```

## Les choix

| Sujet | Choix | Pourquoi |
|---|---|---|
| Front / back | deploy-agent, un pod chacun | pas d'image à construire ni à télécharger à chaque changement |
| Services annexes | image fournie par l'utilisateur | un seul mécanisme, aucune recette à maintenir, moins de risque de licence |
| Découpage des pods | **git, front et back séparés** (à valider) | un pod qui tombe n'entraîne pas les autres |
| Port | YAML, sinon port unique de l'image, sinon refus | une image ne déclare pas toujours ses ports |
| Stockage | `volume` dans le YAML | une image ne dit pas toujours qu'elle stocke des données |
| Secrets | Vault, au niveau du projet | jamais dans le git, saisis une seule fois |
| Réseau | déduit de `links` et `public` | l'utilisateur n'écrit aucune règle |
| Images annexes | partagées par toutes les branches | une copie par branche coûterait trop de RAM |

### À valider avec vous

1. **Le découpage des pods**, voir les deux options ci-dessous.
2. **Le format YAML** ci-dessous.
3. **Le catalogue BDD actuel** (Mongo, Postgres, Valkey) : on propose de le
   remplacer par `images` une fois celui-ci en place, pour ne pas maintenir deux
   systèmes.

### Pods : les deux options

| | 1. Git, front et back séparés (préférence infra) | 2. Tout dans le même pod, comme aujourd'hui |
|---|---|---|
| Push | un seul, vers le pod git ; chaque agent y fait un `git fetch` | un seul, vers l'agent |
| Vitesse | un `git fetch` interne en plus, à mesurer | identique à aujourd'hui |
| Un build sature la RAM | les autres pods continuent | front, back et git peuvent tomber |
| Réseau | la BDD peut être ouverte au back seulement | front et back indissociables |
| RAM | environ +115 à +185 Mi par projet (estimation) | rien de plus |
| Travail | modes git et service, adresses des agents, URL de preview | presque rien |

Les images annexes, les env par projet et le quota marchent avec les deux options :
on peut commencer par là. La suite de cette page décrit l'option 1.

## Ce qui change

| Sujet | Aujourd'hui | Demain |
|---|---|---|
| Front / back | un seul pod agent | `agent-web` et `agent-api` |
| Git | dans l'agent | pod git dédié, même nom `deploy-agent` |
| Services | `web`, `api` et 3 types de BDD | noms libres pour les images |
| Env et liens BDD | envoyés à chaque déploiement | rattachés au projet |
| Réseau | BDD ouvertes à tout le namespace | fermé, sauf lien |
| Ressources | aucun plafond par projet | quota S / M / L |

### Deploy-agent
- [ ] Mode **git** : reçoit les push, sans build ni PM2
- [ ] Mode **service** : `git fetch` depuis le pod git, puis build et lancement d'un seul service
- [ ] Retrait des routes `/databases`

### Backend
- [ ] Appeler `agent-web` ou `agent-api` selon le service
- [ ] Ajouter le service dans l'URL de déploiement (voir [URL de preview](#url-de-preview))
- [ ] Gérer des images à nom libre (création, modification, suppression)
- [ ] Lire les ports et volumes déclarés par une image dans son registry
- [ ] Stocker les env et les liens par projet, résoudre `${…}` à chaque déploiement
- [ ] Écrire un `services/<nom>/values.yaml` par image (mécanisme existant)
- [ ] Vérifier le quota avant de déployer
- [ ] Fournir logs et statut des pods sans agent

### CLI
- [ ] Accepter `web` et `api` ensemble : un push, un déploiement par service
- [ ] Section `images`, commandes `images apply` et `secret set`
- [ ] Reprendre le contrat actuel du backend : la CLI envoie `repo` et un objet
      `dbLinks`, le backend attend `rootCommit` et une liste (constaté dans le code)

### Interface
- [ ] Saisie des secrets, liste des images et de leur état
- [ ] Messages d'erreur clairs (voir [Erreurs à gérer](#erreurs-à-gérer))

### Infra (pris en charge, rien à faire de votre côté)
- [ ] Charts : pod git, agents, images avec ou sans volume, routes publiques, registry privé
- [ ] Quota et ressources par défaut du namespace
- [ ] Règles réseau, sortie filtrée, conteneurs privilégiés interdits
- [ ] Droits des volumes pour les images qui ne tournent pas en root

Le git-gateway ne change pas.

## Configurer un projet

### Front et back

```yaml
project: <id>

services:
  web:
    root: apps/web
    build: npm run build
    start: npm start
    env:
      VITE_API_URL: ${api.url}     # back de la même branche, sinon celui de main
  api:
    root: apps/api
    build: npm run build
    start: node dist/main.js
    links: [db]                    # ouvre le flux api → db
    env:
      DATABASE_URL: postgresql://app:${secret.DB_PASSWORD}@db:5432/app
```

Un projet peut n'avoir que `web` ou que `api`. Leur port est automatique : l'app
doit écouter sur `process.env.PORT`. Les deux sont publics par défaut.

### Images annexes

```yaml
images:
  <nom>:                           # aussi l'adresse du service dans le projet
    image: <registry/image:version>
    size: s                        # facultatif : s (défaut), m ou l
    port: 8000                     # facultatif si l'image déclare un seul port
    volume: { path: /data, size: 5Gi }   # seulement si le service garde des données
    public: true                   # false par défaut
    links: [db]
    env: {}
    command: []                    # remplace l'ENTRYPOINT de l'image
    args: []                       # remplace son CMD
```

Avec plusieurs ports : `ports: { http: 3001, admin: 3002 }` et
`public: [http, admin]`.

| Réponse de l'utilisateur | Objet Kubernetes |
|---|---|
| `volume` présent | StatefulSet et volume |
| pas de `volume` | Deployment |

### Valeurs dynamiques

| Écriture | Résultat |
|---|---|
| `${secret.NOM}` | secret du projet, lu dans Vault |
| `${api.url}` | URL publique du service |
| `${auth.url.admin}` | URL publique d'un port nommé |
| `db:5432` | adresse interne, stable d'une version à l'autre |

### Au quotidien

```sh
devver secret set DB_PASSWORD   # une fois
devver images apply             # quand une image annexe change
devver deploy                   # à chaque changement de code
```

`devver deploy` ne touche jamais aux images : sinon une branche de test pourrait
changer la BDD de tout le monde. Retirer une image du YAML ne supprime pas ses
données, il faut une suppression explicite.

## Secrets

Vault est la seule référence. Sous `kubernetes-cluster/<org>/<env>/clients/p-<id>/` :

| Chemin | Contenu | Statut |
|---|---|---|
| `app` | token de l'agent | existe |
| `deployments/<id>` | env figées d'un déploiement | existe |
| `secrets` | secrets du projet (`${secret.…}`) | à créer |
| `services/<nom>` | env résolues d'une image annexe | à créer |

- **Front et back** : le backend lit Vault à chaque déploiement et transmet les env
  à l'agent.
- **Images annexes** : External Secrets copie les env dans un `Secret` Kubernetes.
- **Mongo du backend** : noms des variables et liens seulement, aucune valeur secrète.
- **Git** : le chemin Vault, jamais la valeur.

À savoir :
- Une variable `VITE_*` est visible dans le navigateur : jamais de secret dedans.
- Qui peut déployer un service peut lire ses secrets. Utiliser des clés de test.
- Changer un secret demande de redéployer les services qui l'utilisent.

## Réseau

| Vers ↓ / Depuis → | Internet | front | back | backend Devver |
|---|---|---|---|---|
| front | ✅ | – | ❌ | ✅ |
| back | ✅ | si lien | – | ✅ |
| image annexe | si `public` | si lien | si lien | accès du dev (tunnel) |
| pod git | ❌ | ✅ | ✅ | ✅ |

Un lien n'ouvre que les ports du service visé. En sortie, Internet et le DNS sont
autorisés, pas le réseau interne ni les autres projets.

## URL de preview

| URL | Aujourd'hui | Option 1 |
|---|---|---|
| Branche (suit le dernier déploiement) | `main--web--<projet>` | inchangée |
| Déploiement (fixe) | `<uuid>--<projet>` | `<uuid sans tirets>--web--<projet>` |
| Image annexe publique | – | `auth--<projet>` |
| Image annexe, port nommé | – | `auth-admin--<projet>` |

Toutes sont suivies de `.preview.<domaine>` et couvertes par le certificat actuel.

Avec deux pods, Traefik doit savoir vers lequel envoyer la visite, et il n'a que
l'adresse pour décider. L'URL de déploiement doit donc contenir `web` ou `api`. Les
tirets de l'UUID sont retirés pour tenir dans la limite DNS de 63 caractères
(32 + 2 + 3 + 2 + 24 = 63). L'identifiant du déploiement, lui, ne change pas.

À vérifier : qu'aucun code (CLI, interface, widget) ne relit l'identifiant dans l'URL.

## Tailles et quota

L'utilisateur choisit **une taille S, M ou L pour tout le projet**. La taille par
image est facultative, `s` par défaut : on n'y touche que si un service manque de RAM.

Valeurs de départ, à ajuster après mesure.

| Taille d'image | RAM max |
|---|---|
| s | 512 Mi |
| m | 1 Gi |
| l | 2 Gi |

| Quota du projet | RAM max | CPU réservé | Stockage |
|---|---|---|---|
| S | 4 Gi | 1 | 10 Gi |
| M | 8 Gi | 2 | 40 Gi |
| L | 16 Gi | 4 | 100 Gi |

Le quota comprend les agents, comptés ici à 1 Gi maximum chacun.

## Erreurs à gérer

| Cas | Message attendu |
|---|---|
| Aucun port ou plusieurs ports déclarés | « Ajoute `port:` » |
| Le service ne répond pas sur son port | « Rien n'écoute sur 3000, ports ouverts : 3002 » |
| L'image déclare un volume absent du YAML | « Les données seront perdues au redémarrage » |
| Mémoire insuffisante | « Passe en taille `m` » |
| Quota dépassé | refus avant déploiement, avec le détail |
| Secret absent ou vide | refus, avec le nom du secret |

## Templates à copier

Images, commandes et env testées en local avec Docker le 15/12/2026 : démarrage
dans la limite de RAM indiquée, connexion, et données conservées après recréation
pour les services avec volume. **Reste à tester sur devver-dev** (stockage NFS).

Créer d'abord les secrets cités, avec des lettres et des chiffres seulement, car
ils sont placés dans des URL. Pour une BDD, le mot de passe n'est lu qu'au **premier
démarrage** : changer le secret ensuite ne change pas celui de la base.

### PostgreSQL

```yaml
images:
  db:
    image: postgres:17-alpine
    size: s
    volume: { path: /var/lib/postgresql/data, size: 5Gi }
    env:
      POSTGRES_USER: app
      POSTGRES_DB: app
      POSTGRES_PASSWORD: ${secret.DB_PASSWORD}
      PGDATA: /var/lib/postgresql/data/pgdata
```
Connexion : `postgresql://app:${secret.DB_PASSWORD}@db:5432/app`

À partir de Postgres 18, le volume se monte sur `/var/lib/postgresql`.

### MariaDB

```yaml
images:
  db:
    image: mariadb:11.8
    size: s
    volume: { path: /var/lib/mysql, size: 5Gi }
    env:
      MARIADB_DATABASE: app
      MARIADB_USER: app
      MARIADB_PASSWORD: ${secret.DB_PASSWORD}
      MARIADB_ROOT_PASSWORD: ${secret.DB_ROOT_PASSWORD}
```
Connexion : `mysql://app:${secret.DB_PASSWORD}@db:3306/app`

### MongoDB

```yaml
images:
  db:
    image: mongo:8.0
    size: m
    args: ["mongod", "--bind_ip_all", "--wiredTigerCacheSizeGB", "0.25"]
    volume: { path: /data/db, size: 5Gi }
    env:
      MONGO_INITDB_ROOT_USERNAME: app
      MONGO_INITDB_ROOT_PASSWORD: ${secret.DB_PASSWORD}
```
Connexion : `mongodb://app:${secret.DB_PASSWORD}@db:27017/app?authSource=admin`

Sans replica set : pas de transactions ni de change streams.

### Valkey (compatible Redis)

```yaml
images:
  cache:
    image: valkey/valkey:9.0-alpine
    size: s
    command:
      - sh
      - -c
      - exec docker-entrypoint.sh valkey-server --appendonly yes --maxmemory 384mb --requirepass "$VALKEY_PASSWORD"
    volume: { path: /data, size: 2Gi }
    env:
      VALKEY_PASSWORD: ${secret.CACHE_PASSWORD}
```
Connexion : `redis://default:${secret.CACHE_PASSWORD}@cache:6379`

### Logto (auth)

Demande le template PostgreSQL, sous le nom `db`.

```yaml
images:
  auth:
    image: svhd/logto:1.47.0
    size: m
    ports: { http: 3001, admin: 3002 }
    public: [http, admin]
    links: [db]
    command:
      - sh
      - -c
      - npm run cli db seed -- --swe && npm run cli db alteration deploy latest && npm start
    env:
      TRUST_PROXY_HEADER: "1"
      DB_URL: postgresql://app:${secret.DB_PASSWORD}@db:5432/logto
      ENDPOINT: ${auth.url}
      ADMIN_ENDPOINT: ${auth.url.admin}
```
Ensuite, une seule fois : ouvrir `${auth.url.admin}`, créer le compte admin **tout de
suite** (la page est publique), créer l'application, puis enregistrer son ID et sa
clé dans les secrets du projet. Comme URL de retour, utiliser l'URL stable de la
branche, pas celle d'un déploiement.

### Keycloak (auth)

Keycloak ne crée pas sa base : on lui en donne une dédiée.

```yaml
images:
  auth-db:
    image: postgres:17-alpine
    size: s
    volume: { path: /var/lib/postgresql/data, size: 5Gi }
    env:
      POSTGRES_USER: app
      POSTGRES_DB: app
      POSTGRES_PASSWORD: ${secret.AUTH_DB_PASSWORD}
      PGDATA: /var/lib/postgresql/data/pgdata
  auth:
    image: quay.io/keycloak/keycloak:26.4
    size: m
    port: 8080
    public: true
    links: [auth-db]
    args: ["start"]
    env:
      KC_DB: postgres
      KC_DB_URL: jdbc:postgresql://auth-db:5432/app
      KC_DB_USERNAME: app
      KC_DB_PASSWORD: ${secret.AUTH_DB_PASSWORD}
      KC_HOSTNAME: ${auth.url}
      KC_HTTP_ENABLED: "true"
      KC_PROXY_HEADERS: xforwarded
      KC_BOOTSTRAP_ADMIN_USERNAME: admin
      KC_BOOTSTRAP_ADMIN_PASSWORD: ${secret.AUTH_ADMIN_PASSWORD}
```

### Meilisearch (recherche)

```yaml
images:
  search:
    image: getmeili/meilisearch:v1.10
    size: s
    volume: { path: /meili_data, size: 5Gi }
    env:
      MEILI_ENV: production
      MEILI_NO_ANALYTICS: "true"
      MEILI_MASTER_KEY: ${secret.SEARCH_KEY}   # 16 caractères minimum
```
Connexion : `http://search:7700`

### RabbitMQ (file de messages)

```yaml
images:
  queue:
    image: rabbitmq:4-management
    size: s
    ports: { amqp: 5672, admin: 15672 }
    volume: { path: /var/lib/rabbitmq, size: 2Gi }
    env:
      RABBITMQ_NODENAME: rabbit@localhost      # garde les données si le pod change de nom
      RABBITMQ_DEFAULT_USER: app
      RABBITMQ_DEFAULT_PASS: ${secret.QUEUE_PASSWORD}
```
Connexion : `amqp://app:${secret.QUEUE_PASSWORD}@queue:5672`

### Mailpit (capture des emails de test)

```yaml
images:
  mail:
    image: axllent/mailpit:v1.35.1
    size: s
    ports: { smtp: 1025, http: 8025 }
```
SMTP : `mail:1025`. L'interface n'a pas de mot de passe : ne pas la rendre publique
telle quelle.

### Image maison

```yaml
images:
  worker:
    image: ghcr.io/<org>/worker:1.4
    size: s
    port: 8000
```
Une image privée demande un accès au registry, saisi une fois par projet.

## Licences

Chaque image est choisie par l'utilisateur, qui en accepte la licence. MongoDB est
le seul cas sensible ici : sa licence SSPL vise ceux qui le proposent « as a
service ». Devver ne doit donc pas le vendre ni le gérer comme un produit. Point à
faire vérifier par un juriste avant toute commercialisation.

## Limites connues

- Une BDD est partagée par toutes les branches : une migration lancée sur une
  branche touche tout le monde.
- La taille d'un volume est figée à sa création.

## Ordre proposé

1. Valider cette page ensemble.
2. Infra : chart des images, testé avec un `values.yaml` écrit à la main.
3. Backend et CLI : env et liens au niveau du projet, puis `images`.
4. Agent, backend et infra : découpage des pods, si l'option 1 est retenue.
5. Quota, puis retrait du catalogue BDD.
